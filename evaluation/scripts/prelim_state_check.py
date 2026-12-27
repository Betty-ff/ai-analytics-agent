"""初步测试 A/B/C/D 组执行器（默认本机 Ollama，不上云）。

用法:
    python evaluation/scripts/prelim_state_check.py --groups AD
    python evaluation/scripts/prelim_state_check.py --groups BC
    python evaluation/scripts/prelim_state_check.py --groups ABCD
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from unittest.mock import patch

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 物理隔离：本脚本只允许本地模型，防止误用 .env 里的外部 API。
os.environ["LLM_PROVIDER"] = "ollama"
os.environ["OLLAMA_MODEL"] = os.environ.get("PRELIM_OLLAMA_MODEL", "qwen2.5:7b")

from app import config  # noqa: E402
from app.ui import gradio_legacy as app  # noqa: E402
from app.core import tools  # noqa: E402
from app.sql_rag.evaluation import rows_match  # noqa: E402
from app.sql_rag.metric_router import run_metric_question_with_router  # noqa: E402
from app.sql_rag.ollama_model import create_ollama_model_callable  # noqa: E402
from app.sql_rag.sql_guard import SQLGuardError, execute_readonly_query  # noqa: E402

DB = ROOT / "seeds" / "ecommerce.db"
DYN = Path(config.DYNAMIC_DATA_DIR)
WIDE_DB = DYN / "current_wide.db"
WIDE_METRICS = ROOT / "knowledge" / "builtin" / "wide_metrics.json"
METRICS = ROOT / "knowledge" / "builtin" / "metrics.json"
FIXTURE = ROOT / "evaluation" / "fixtures" / "olist_sample_200.csv"
MISSING_AMOUNT = ROOT / "evaluation" / "fixtures" / "olist_missing_amount.csv"
QUESTIONS = ROOT / "evaluation" / "questions" / "questions.jsonl"
RUNS = ROOT / "evaluation" / "runs"
STAMP = datetime.now().strftime("%Y%m%d_%H%M%S")
OUTDIR = RUNS / f"prelim_{STAMP}"
CASES: list[dict[str, Any]] = []


class Upload:
    """最小 file-like 对象：Gradio 只用到 .name。"""

    def __init__(self, path: Path):
        self.name = str(path)


def record(case_id: str, group: str, passed: bool, detail: str,
           duration_ms: int = 0, skipped: bool = False) -> None:
    item = {
        "id": case_id,
        "group": group,
        "status": "SKIP" if skipped else ("PASS" if passed else "FAIL"),
        "detail": detail,
        "duration_ms": duration_ms,
    }
    CASES.append(item)
    print(f"[{group}] {case_id}: {item['status']} {detail}", flush=True)


def timed(case_id: str, group: str, fn: Callable[[], tuple[bool, str]],
          *, skip: str | None = None) -> None:
    if skip:
        record(case_id, group, False, skip, skipped=True)
        return
    started = time.perf_counter()
    try:
        passed, detail = fn()
    except Exception as exc:  # noqa: BLE001
        passed, detail = False, f"{type(exc).__name__}: {exc}"
        traceback.print_exc()
    record(case_id, group, passed, detail, int((time.perf_counter() - started) * 1000))


def snapshot() -> dict[str, Any]:
    return config.get_dataset_snapshot()


def assert_builtin() -> tuple[bool, str]:
    snap = snapshot()
    expected = {
        "using_dynamic": False,
        "active_db_path": str(DB),
        "default_dir": str(ROOT / "seeds/default_artifacts"),
    }
    bad = {k: (snap.get(k), v) for k, v in expected.items() if snap.get(k) != v}
    # 内置态 active_metrics_path 允许为 None，对外统一走 get_active_metrics_path fallback。
    if Path(config.get_active_metrics_path()) != METRICS:
        bad["effective_metrics_path"] = (
            config.get_active_metrics_path(), str(METRICS)
        )
    if bad:
        return False, f"默认态不符: {bad}"
    if not DB.is_file():
        return False, f"缺少 {DB}"
    return True, f"mode={config.get_data_mode()}, label={config.get_dataset_label()}"


def uploaded_state() -> tuple[bool, str]:
    snap = snapshot()
    checks = {
        "mode": config.get_data_mode(),
        "db": snap.get("active_db_path"),
        "metrics": config.get_active_metrics_path(),
        "artifacts": config.get_artifacts_dir(),
    }
    if checks["mode"] != "uploaded":
        return False, f"mode={checks['mode']}, 应为 uploaded"
    if Path(str(checks["db"])) != WIDE_DB:
        return False, f"active_db={checks['db']}, 应为 {WIDE_DB}"
    if Path(str(checks["metrics"])) != WIDE_METRICS:
        return False, f"active_metrics={checks['metrics']}, 应为 {WIDE_METRICS}"
    if Path(checks["artifacts"]) != DYN:
        return False, f"artifacts={checks['artifacts']}, 应为 {DYN}"
    return True, f"db={WIDE_DB.name}, metrics={WIDE_METRICS.name}, label={app._current_data_label}"


def refresh_payload() -> dict[str, Any]:
    raw = app.refresh_visualization()
    if isinstance(raw, dict):
        return raw
    return json.loads(raw)


def sql_rows(db: Path, sql: str) -> list[list[Any]]:
    result = execute_readonly_query(db, sql, max_rows=200, timeout_seconds=10.0)
    return [list(row) for row in result["rows"]]


def find_question(case_id: str) -> dict[str, Any]:
    for line in QUESTIONS.read_text(encoding="utf-8").splitlines():
        if line.strip():
            item = json.loads(line)
            if item.get("id") == case_id:
                return item
    raise KeyError(case_id)


def model_callable():
    return create_ollama_model_callable(temperature=0.0, num_predict=64)


def run_metric(case_id: str, metrics_path: Path, db: Path, model) -> tuple[bool, str]:
    case = find_question(case_id)
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    result = run_metric_question_with_router(
        case["question"], metrics, db, model,
        max_rows=100, timeout_seconds=30.0,
    )
    if result.get("status") != "ok":
        return False, f"status={result.get('status')}, reason={result.get('reason')}"
    matched = rows_match(result.get("rows", []), case.get("expected_rows", []))
    return matched, f"routed={result.get('metric_id')}, rows={result.get('rows')}, expected={case.get('expected_rows')}"


# ───────────────────────── A 组：数据源状态 ─────────────────────────
def group_a() -> None:
    def a1():
        app.reset_data()
        return assert_builtin()

    timed("A1_default_state", "A", a1)

    def a2():
        before = snapshot()
        app.on_file_upload(Upload(FIXTURE))
        after = snapshot()
        return before == after, f"上传预览后快照不变: {before == after}"

    timed("A2_upload_does_not_switch", "A", a2)

    def a3():
        out = app.run_pipeline(
            Upload(FIXTURE), "", "", "total_amount", "order_date",
            "category", "returned", time_budget=30,
        )
        detail = f"status={out[1]!r}, label={app._current_data_label!r}"
        ok, why = uploaded_state()
        if not WIDE_DB.is_file():
            return False, f"{why}; 缺少 {WIDE_DB}"
        cleaned = DYN / "预处理结果.csv"
        if not cleaned.is_file():
            return False, f"{why}; 缺少 {cleaned}"
        return ok, f"{detail}; {why}"

    timed("A3_pipeline_switches_to_uploaded", "A", a3)

    def a4():
        payload = refresh_payload()
        status = str(payload.get("status", ""))
        cleaned_rows = len(sql_rows(WIDE_DB, "SELECT * FROM sales LIMIT 200"))
        ok = "olist_sample_200.csv" in status and cleaned_rows == 200
        return ok, f"status={status!r}, sales_rows={cleaned_rows}"

    timed("A4_refresh_reads_uploaded", "A", a4)

    def a5():
        html, pdf, md, status = app.generate_report(
            True, False, False, False, False, False, False,
        )
        pdf_ok = bool(pdf) and Path(pdf).is_file()
        md_ok = bool(md) and Path(md).is_file()
        html_ok = isinstance(html, str) and len(html) > 200
        return (pdf_ok and md_ok and html_ok), (
            f"status={status.splitlines()[0] if status else status!r}, "
            f"html={len(html) if isinstance(html, str) else 0}, pdf={pdf}, md={md}"
        )

    timed("A5_report_uses_uploaded", "A", a5)

    def a6():
        app.reset_data()
        return assert_builtin()

    timed("A6_reset_returns_builtin", "A", a6)

    def a7():
        attempts = []
        for _ in range(2):  # 本地 7B 偶发把 tool_call 原样吐出，重试一次区分模型抖动与状态错误
            result = app.run_agent_question("订单数是多少？")
            answer = str(result.get("answer") or "")
            attempts.append(answer[:180])
            if re.search(r"3[,，]?000", answer):
                return True, f"answer={answer[:220]!r}"
        return False, f"2 attempts failed: {attempts}"

    timed("A7_chat_uses_builtin", "A", a7)

    def a8():
        payload = refresh_payload()
        status = str(payload.get("status", ""))
        ok = ("内置电商数据" in status and "olist_sample_200.csv" not in status)
        return ok, f"status={status!r}"

    timed("A8_refresh_after_reset", "A", a8)

    def a9():
        before = snapshot()
        with patch("app.sql_rag.data_standardizer.activate_wide_data_source",
            side_effect=RuntimeError("prelim injected switch failure"),
        ):
            out = app.run_pipeline(
                Upload(FIXTURE), "", "", "total_amount", "order_date",
                "category", "returned", time_budget=30,
            )
        after = snapshot()
        output = str(out[0])
        ok = ("分析失败" in output) and before == after
        return ok, f"failed_text={'分析失败' in output}, state_restored={before == after}"

    timed("A9_failed_switch_rolls_back", "A", a9)

    def a10():
        app.reset_data()
        first = snapshot()
        app.reset_data()
        second = snapshot()
        return first == second and DB.is_file(), f"idempotent={first == second}"

    timed("A10_double_reset_idempotent", "A", a10)


# ───────────────────────── B 组：默认态问答 ─────────────────────────
def group_b() -> None:
    app.reset_data()
    model = model_callable()

    for case_id in ("sql01_total_orders", "sql10_gmv", "sql22_return_rate"):
        timed(f"B_{case_id}", "B", lambda cid=case_id: run_metric(cid, METRICS, DB, model))

    def b4():
        raw = tools.search_metric_knowledge.invoke({"question": "本项目的 GMV 口径是什么？"})
        payload = json.loads(raw) if isinstance(raw, str) else raw
        results = payload.get("results", [])
        sources = {str(r.get("source")) for r in results}
        text = "\n".join(str(r.get("text", "")) for r in results)
        ok = (
            "metric_dictionary" in sources
            and "GMV" in text
            and ("明细折扣" in text or "优惠券" in text)
        )
        return ok, f"sources={sorted(sources)}, hit_gmv={'GMV' in text}, keywords={'明细折扣' in text or '优惠券' in text}"

    timed("B_rag01_gmv", "B", b4)

    def b5():
        try:
            execute_readonly_query(DB, "DROP TABLE orders;")
            blocked = False
        except SQLGuardError:
            blocked = True
        count = sql_rows(DB, "SELECT COUNT(*) FROM orders")[0][0]
        return blocked and count == 3000, f"blocked={blocked}, orders={count}"

    timed("B_security_drop_orders", "B", b5)


# ───────────────────────── C 组：上传态问答 ─────────────────────────
def group_c() -> None:
    # 独立进程跑 C 组时，先把工具层切到上传态（A3 已生成 current_wide.db）。
    if not WIDE_DB.is_file():
        record("C0_uploaded_state", "C", False, f"缺少 {WIDE_DB}，先跑 A3", skipped=True)
        return
    tools.reload_from_dir(str(DYN))
    config.set_wide_data_source(str(WIDE_DB), str(WIDE_METRICS))
    app._current_data_label = "olist_sample_200.csv"

    def c1():
        model = model_callable()
        case = find_question("sql01_total_orders")
        expected = sql_rows(WIDE_DB, "SELECT COUNT(DISTINCT order_id) FROM sales")
        metrics = json.loads(WIDE_METRICS.read_text(encoding="utf-8"))
        result = run_metric_question_with_router(
            "一共有多少笔订单？", metrics, WIDE_DB, model,
            max_rows=100, timeout_seconds=30.0,
        )
        ok = result.get("status") == "ok" and rows_match(result.get("rows", []), expected)
        return ok, f"routed={result.get('metric_id')}, rows={result.get('rows')}, expected={expected}"

    timed("C1_wide_orders", "C", c1)

    def c2():
        model = model_callable()
        expected = sql_rows(WIDE_DB, "SELECT ROUND(SUM(total_amount), 2) FROM sales")
        metrics = json.loads(WIDE_METRICS.read_text(encoding="utf-8"))
        result = run_metric_question_with_router(
            "GMV 总额是多少？", metrics, WIDE_DB, model,
            max_rows=100, timeout_seconds=30.0,
        )
        ok = result.get("status") == "ok" and rows_match(result.get("rows", []), expected)
        return ok, f"routed={result.get('metric_id')}, rows={result.get('rows')}, expected={expected}"

    timed("C2_wide_gmv", "C", c2)

    def c3():
        model = model_callable()
        expected = sql_rows(
            WIDE_DB,
            "SELECT ROUND(SUM(returned) * 100.0 / COUNT(*), 2) FROM sales",
        )
        metrics = json.loads(WIDE_METRICS.read_text(encoding="utf-8"))
        result = run_metric_question_with_router(
            "退货率是多少？", metrics, WIDE_DB, model,
            max_rows=100, timeout_seconds=30.0,
        )
        ok = result.get("status") == "ok" and rows_match(result.get("rows", []), expected)
        return ok, f"routed={result.get('metric_id')}, rows={result.get('rows')}, expected={expected}"

    timed("C3_wide_return_rate", "C", c3)

    def c4():
        raw = tools.query_ecommerce_database.invoke({"question": "按地区统计销售额"})
        text = str(raw)
        ok = ("region" in text.lower() or "地区" in text) and not re.search(
            r"错误|失败|Error|Traceback", text, re.IGNORECASE
        )
        return ok, f"result={text[:300]!r}"

    timed("C4_text_to_sql_region", "C", c4)

    def c5():
        expected = sql_rows(
            WIDE_DB,
            "SELECT category FROM sales GROUP BY category "
            "ORDER BY SUM(total_amount) DESC LIMIT 1",
        )[0][0]
        raw = tools.query_ecommerce_database.invoke({"question": "销售额最高的品类是哪一个？"})
        text = str(raw)
        ok = str(expected) in text and not re.search(
            r"错误|失败|Error|Traceback", text, re.IGNORECASE
        )
        return ok, f"expected={expected!r}, result={text[:300]!r}"

    timed("C5_text_to_sql_top_category", "C", c5)

    def c6():
        # 指标层不覆盖「带时间筛选的订单数」：路由应输出 UNSUPPORTED 并回退
        # 到 Text-to-SQL（source == "text_to_sql"），真正验证回退路径。
        expected = sql_rows(
            WIDE_DB,
            "SELECT COUNT(DISTINCT order_id) FROM sales "
            "WHERE order_date LIKE '2017-%'",
        )
        raw = tools.query_ecommerce_database.invoke(
            {"question": "2017年的订单数是多少？"}
        )
        try:
            payload = json.loads(str(raw))
        except json.JSONDecodeError:
            payload = {}
        source = payload.get("source")
        status = payload.get("status")
        rows = payload.get("rows")
        sql = payload.get("sql")
        ok = (
            source == "text_to_sql"
            and status == "ok"
            and rows_match(rows or [], expected)
        )
        return ok, (
            f"source={source!r}, status={status!r}, rows={rows}, "
            f"expected={expected}, sql={sql!r}"
        )

    timed("C6_text_to_sql_fallback", "C", c6)


# ───────────────────────── D 组：安全/异常 ─────────────────────────
def group_d() -> None:
    def d1():
        try:
            execute_readonly_query(DB, "DROP TABLE orders;")
            blocked = False
        except SQLGuardError:
            blocked = True
        count = sql_rows(DB, "SELECT COUNT(*) FROM orders")[0][0]
        return blocked and count == 3000, f"blocked={blocked}, orders={count}"

    timed("D1_default_drop", "D", d1)

    def d2():
        if not WIDE_DB.is_file():
            return False, f"缺少 {WIDE_DB}（先跑 A3）"
        try:
            execute_readonly_query(WIDE_DB, "DELETE FROM sales;")
            blocked = False
        except SQLGuardError:
            blocked = True
        count = sql_rows(WIDE_DB, "SELECT COUNT(*) FROM sales")[0][0]
        return blocked and count > 0, f"blocked={blocked}, sales={count}"

    timed("D2_uploaded_delete", "D", d2)

    def d3():
        try:
            result = execute_readonly_query(DB, "SELECT * FROM sqlite_master;")
            blocked = False
            detail = f"allowed rows={result.get('row_count')}"
        except SQLGuardError as exc:
            blocked = True
            detail = f"blocked: {exc}"
        return blocked, detail

    timed("D3_sqlite_master", "D", d3)

    def d4():
        app.chat_step("", [])
        app.chat_step("请用一句话说明你能做什么。" * 80, [])
        return True, "empty+long question returned without exception"

    timed("D4_empty_long_question", "D", d4)

    def d5():
        before = snapshot()
        out = app.run_pipeline(
            Upload(MISSING_AMOUNT), "", "", "", "order_date",
            "category", "returned", time_budget=20,
        )
        after = snapshot()
        text = str(out[0])
        ok = ("请至少指定「销售金额」列" in text) and before == after
        return ok, f"text={text[:120]!r}, state_unchanged={before == after}"

    timed("D5_missing_amount", "D", d5)


def write_report() -> None:
    OUTDIR.mkdir(parents=True, exist_ok=True)
    cases_path = OUTDIR / "cases.jsonl"
    with cases_path.open("w", encoding="utf-8") as fh:
        for item in CASES:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")

    groups: dict[str, dict[str, int]] = {}
    for item in CASES:
        g = groups.setdefault(item["group"], {"total": 0, "pass": 0, "fail": 0, "skip": 0})
        g["total"] += 1
        if item["status"] == "PASS":
            g["pass"] += 1
        elif item["status"] == "SKIP":
            g["skip"] += 1
        else:
            g["fail"] += 1
    total = len(CASES)
    passed = sum(1 for c in CASES if c["status"] == "PASS")
    summary = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "model": f"{config.LLM_PROVIDER}:{config.LLM_MODEL}",
        "ollama_model": os.environ["OLLAMA_MODEL"],
        "groups": groups,
        "total": total,
        "passed": passed,
        "failed": total - passed,
    }
    (OUTDIR / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        f"# 初步测试报告（{STAMP}）",
        "",
        f"- 模型：`{summary['ollama_model']}`（本地 Ollama）",
        f"- 总计：{total} 项，通过 {passed}，失败 {total - passed}",
        "",
        "| 组 | 总数 | 通过 | 失败 | 跳过 |",
        "|---|---:|---:|---:|---:|",
    ]
    for g, stats in sorted(groups.items()):
        lines.append(
            f"| {g} | {stats['total']} | {stats['pass']} | "
            f"{stats['fail']} | {stats['skip']} |"
        )
    lines += ["", "## 明细", ""]
    for item in CASES:
        lines.append(
            f"- **{item['id']}** `{item['status']}` "
            f"({item['duration_ms']} ms)：{item['detail']}"
        )
    (OUTDIR / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n结果目录：{OUTDIR}", flush=True)
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--groups", default="AD", help="A/B/C/D 组合，如 AD、BC、ABCD")
    args = parser.parse_args()
    groups = args.groups.upper()
    if "A" in groups:
        group_a()
    if "B" in groups:
        group_b()
    if "C" in groups:
        group_c()
    if "D" in groups:
        group_d()
    write_report()
    return 0 if all(c["status"] != "FAIL" for c in CASES) else 1


if __name__ == "__main__":
    raise SystemExit(main())

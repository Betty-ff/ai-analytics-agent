"""Summarize v2 results into a compact markdown report."""
from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
V2 = ROOT / "evaluation" / "v2"


def wilson(passed: int, total: int, z: float = 1.96) -> list[float]:
    if total == 0:
        return [0.0, 0.0]
    p = passed / total
    denom = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denom
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return [round(max(0.0, center - margin), 4), round(min(1.0, center + margin), 4)]


def pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def fmt_ci(ci: list[float]) -> str:
    return f"{pct(ci[0])}–{pct(ci[1])}"


def load(split: str) -> dict[str, Any]:
    path = V2 / f"results_{split}.json"
    if not path.exists():
        raise SystemExit(f"missing {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def table_row(cap: str, e: dict[str, Any]) -> str:
    return f"| {cap} | {e['passed']}/{e['total']} | {pct(e['rate'])} | {fmt_ci(e['wilson95'])} |"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--splits", default="dev,val")
    parser.add_argument("--out", default="error_analysis.md")
    args = parser.parse_args()
    splits = [s.strip() for s in args.splits.split(",") if s.strip()]
    payloads = {s: load(s) for s in splits}

    lines = ["# v2 评测结果与错误分析", ""]
    for split, payload in payloads.items():
        lines += [
            f"## {split}",
            "",
            f"- 运行时间：{payload.get('run_at')}",
            f"- 模型：{payload.get('model')}",
            "",
            "| 能力 | 通过 | 通过率 | Wilson 95% |",
            "|---|---:|---:|---:|",
        ]
        for cap, e in payload["summary"]["capabilities"].items():
            lines.append(table_row(cap, e))
        lines.append("")
        controlled = payload["summary"]["capabilities"].get("controlled_sql")
        if controlled:
            lines.append(
                f"- 受控 SQL 拆分：路由 {controlled.get('routed_passed')}/{controlled.get('routed_total')}，"
                f"固定过滤指标直执行 {controlled.get('metric_execute_passed')}/{controlled.get('metric_execute_total')}。"
            )
        free = payload["summary"]["capabilities"].get("free_sql")
        if free:
            lines.append(f"- 自由 SQL 可执行：{free.get('executable')}/{free.get('total')}。")
        lines.append("")

        failures = [r for r in payload["results"] if not r.get("passed")]
        lines.append(f"### 失败样本（{len(failures)}）")
        lines.append("")
        if not failures:
            lines.append("无。")
        else:
            for r in failures:
                lines.append(f"- `{r['id']}` [{r['capability']}] {r['question']}")
                lines.append(
                    f"  - 类别：{r.get('failure_category')}；状态：{r.get('status')}；"
                    f"期望指标：{r.get('expected_metric_id')}；实际路由：{r.get('routed_metric_id')}"
                )
                if r.get("got_rows") is not None:
                    lines.append(f"  - 实际 rows：`{json.dumps(r.get('got_rows'), ensure_ascii=False)[:500]}`")
                    lines.append(f"  - 期望 rows：`{json.dumps(r.get('expected_rows'), ensure_ascii=False)[:500]}`")
                if r.get("sql"):
                    lines.append(f"  - SQL：`{str(r.get('sql'))[:500]}`")
                if r.get("retrieved"):
                    tops = [
                        f"{x.get('source')} / {x.get('section')} ({x.get('score')})"
                        for x in r.get("retrieved", [])[:3]
                    ]
                    lines.append(f"  - Top3：{'; '.join(tops)}")
                lines.append("")
        lines.append("")

    # combined view
    all_results = [r for p in payloads.values() for r in p["results"]]
    lines += ["## 合并视图", "", "| 能力 | 通过 | 通过率 | Wilson 95% |", "|---|---:|---:|---:|"]
    for cap in ["controlled_sql", "free_sql", "rag", "security"]:
        rows = [r for r in all_results if r["capability"] == cap]
        if not rows:
            continue
        passed = sum(1 for r in rows if r["passed"])
        lines.append(
            f"| {cap} | {passed}/{len(rows)} | {pct(passed / len(rows))} | {fmt_ci(wilson(passed, len(rows)))} |"
        )
    lines += [
        "",
        "## 解读边界",
        "",
        "- dev 含 30 条 v1 回归题，分数偏高；val 是未参与调参的验证集，但仍经过 3 轮迭代。",
        "- holdout 只在题库冻结后跑一次，不参与调参；报告里单独列出。",
        "- 受控 SQL 的 24 条固定过滤题走 `metric_execute`，验证的是指标 SQL 与过滤逻辑，不是路由；路由只在 36 条无具体取值题上统计。",
        "- 自由 SQL 是同一模型单次生成、单次执行，没有重试；失败包含语法、选表、聚合口径和结果不一致。",
        "- 这是自建验收集，不是 benchmark；报告 Wilson 区间是为了说明样本量，不做行业领先结论。",
        "",
    ]
    (V2 / args.out).write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {V2 / args.out}")
    for split in splits:
        print(split, payloads[split]["summary"]["capabilities"])


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""浏览器级四功能链路冒烟测试(通过 gradio_client 驱动真实运行的 Gradio 服务)。

链路:上传 CSV → 生成分析结果(流水线) → 刷新图表 → 聊天提问 → 生成报告。
配合 Chrome headless 截图,共同构成"真实浏览器"验收。
"""
import json
import os
import sys
import time
import datetime

from gradio_client import Client, handle_file

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(BASE, "evaluation", "fixtures", "olist_sample_200.csv")
URL = "http://127.0.0.1:7862/"

RUN_TS = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
RUN_DIR = os.path.join(BASE, "evaluation", "runs", f"browser_smoke_{RUN_TS}")
os.makedirs(RUN_DIR, exist_ok=True)

results = []


def record(name, ok, detail=""):
    results.append({"step": name, "ok": bool(ok), "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}  {detail[:300]}")


def main():
    if not os.path.exists(FIXTURE):
        print("FIXTURE NOT FOUND:", FIXTURE)
        return 1

    client = Client(URL, verbose=False)
    print("connected:", URL)

    # 1. 初始态
    try:
        r = client.predict(api_name="/_initial_dataset_state")
        df = r[0]
        n_rows = len(df.get("data", [])) if isinstance(df, dict) else 0
        label = ""
        for part in r[1:]:
            if isinstance(part, str) and "订单" in part:
                label = part[:120]
        record("initial_state", True, f"preview_rows={n_rows} label={label}")
    except Exception as e:
        record("initial_state", False, f"{type(e).__name__}: {e}")

    # 2. 上传 CSV
    try:
        r = client.predict(handle_file(FIXTURE), api_name="/on_file_upload")
        mapping = r[0]
        detail = ""
        if isinstance(mapping, dict):
            detail = f"mapping_headers={mapping.get('headers')} rows={len(mapping.get('data', []))}"
        record("upload", True, detail)
    except Exception as e:
        record("upload", False, f"{type(e).__name__}: {e}")
        mapping = None

    # 3. 应用映射(用上传返回的映射表)
    try:
        r = client.predict(handle_file(FIXTURE), mapping, api_name="/apply_mapping")
        mapping = r[0]
        record("apply_mapping", True, f"summary={str(r[1])[:120]}")
    except Exception as e:
        record("apply_mapping", False, f"{type(e).__name__}: {e}")

    # 4. 生成分析结果(流水线; 200 行且退货正样本 1 条, 应提示部分模型异常)
    try:
        r = client.predict(handle_file(FIXTURE), mapping, api_name="/run_from_table")
        pipe_out, pipe_status, header = r[0], r[1], r[2]
        status_ok = "分析完成" in str(pipe_status)
        warn_ok = "部分模型异常" in str(pipe_status)
        record(
            "run_pipeline",
            status_ok,
            f"status={str(pipe_status)[:150]} partial_warn={warn_ok}",
        )
    except Exception as e:
        record("run_pipeline", False, f"{type(e).__name__}: {e}")

    # 5. 刷新图表
    try:
        r = client.predict(api_name="/refresh_visualization")
        html = str(r) if not isinstance(r, str) else r
        record("refresh_visualization", len(html) > 500, f"html_len={len(html)}")
    except Exception as e:
        record("refresh_visualization", False, f"{type(e).__name__}: {e}")

    # 6. 聊天(上传态, 200 行 → 订单数应为 200)
    try:
        r = client.predict("订单数是多少？", api_name="/chat_step")
        chat_html = str(r[0]) if not isinstance(r[0], str) else r[0]
        record("chat", "200" in chat_html or "200" in chat_html, f"chat_len={len(chat_html)}")
    except Exception as e:
        record("chat", False, f"{type(e).__name__}: {e}")

    # 7. 生成报告
    try:
        r = client.predict(True, True, True, True, True, True, True, api_name="/generate_report")
        preview, pdf, md, status = r[0], r[1], r[2], r[3]
        pdf_ok = bool(pdf) if not isinstance(pdf, str) else os.path.exists(pdf)
        record("report", pdf_ok, f"pdf={pdf} md={md} status={str(status)[:100]}")
    except Exception as e:
        record("report", False, f"{type(e).__name__}: {e}")

    # 8. 重置回默认态
    try:
        r = client.predict(api_name="/reset_all")
        record("reset", True, "reset ok")
    except Exception as e:
        record("reset", False, f"{type(e).__name__}: {e}")

    summary_path = os.path.join(RUN_DIR, "summary.json")
    passed = sum(1 for x in results if x["ok"])
    total = len(results)
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(
            {"total": total, "passed": passed, "failed": total - passed, "steps": results},
            f, ensure_ascii=False, indent=2,
        )
    print(f"\n=== {passed}/{total} passed ===")
    print("summary:", summary_path)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())

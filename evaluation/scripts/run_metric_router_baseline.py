"""重跑 questions.json 全 10 题，走当前第 1 层 metric_router（含关键词兜底）。

产出新基线，替换 evaluation/baseline_results.json 对应的过时结论。
model 用 urllib 直连 Ollama qwen2.5:7b（与 baseline 时代一致，不依赖 LangChain）。
"""
import sys
import json
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.sql_rag.evaluation import run_evaluation
from app.sql_rag.metric_router import run_metric_question_with_router

DB = ROOT / "seeds" / "ecommerce.db"
QUESTIONS = ROOT / "evaluation" / "questions" / "questions.json"
METRICS = ROOT / "knowledge" / "builtin" / "metrics.json"
OUTPUT = ROOT / "evaluation" / "results" / "metric_router_baseline_results.json"


def ollama_chat(prompt: str, model: str = "qwen2.5:7b", temperature: float = 0.0) -> str:
    payload = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {"temperature": temperature, "num_predict": 64},
    }).encode("utf-8")
    req = urllib.request.Request(
        "http://localhost:11434/api/chat", data=payload,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8")).get("message", {}).get("content", "")


def main():
    cases = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    metrics = json.loads(METRICS.read_text(encoding="utf-8"))

    def query_runner(question, _schema_card, db_path, _model_callable):
        return run_metric_question_with_router(
            question, metrics, db_path, ollama_chat,
            max_rows=100, timeout_seconds=30.0,
        )

    result = run_evaluation(
        cases, "", str(DB), ollama_chat,
        max_rows=100, timeout_seconds=30.0,
        query_runner=query_runner,
    )

    output = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "model": "qwen2.5:7b (via Ollama HTTP)",
        "mode": "metric_router_with_keyword_fallback",
        "database": str(DB),
        "schema_file": str(METRICS),
        **result,
    }
    OUTPUT.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "total": output["total"],
        "passed": output["passed"],
        "failed": output["failed"],
        "pass_rate": output["pass_rate"],
        "output": str(OUTPUT),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

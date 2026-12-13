import importlib
import time

mods = [
    "gradio",
    "numpy",
    "pandas",
    "sklearn",
    "flaml",
    "lightgbm",
    "xgboost",
    "plotly",
    "kaleido",
    "PIL",
    "fpdf",
    "langchain",
    "langchain_ollama",
    "langchain_openai",
    "ollama",
    "dotenv",
    "joblib",
]

for m in mods:
    t = time.time()
    try:
        importlib.import_module(m)
        print(f"OK   {m:20s} {time.time()-t:5.1f}s", flush=True)
    except Exception as e:
        print(f"FAIL {m:20s} {type(e).__name__}: {e}", flush=True)

print("ALL DONE")

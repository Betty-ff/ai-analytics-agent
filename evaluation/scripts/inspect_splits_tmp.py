import json, os
for f in ["validation_questions.json","holdout_questions.json","holdout_questions_v2.json","questions.jsonl"]:
    p=os.path.join("evaluation","questions",f)
    try:
        if f.endswith(".jsonl"):
            rows=[json.loads(l) for l in open(p,encoding="utf-8") if l.strip()]
        else:
            d=json.load(open(p,encoding="utf-8"))
            rows=d if isinstance(d,list) else d.get("questions",d)
        print(f, type(rows).__name__, len(rows))
        if isinstance(rows,list) and rows:
            print(" sample keys:", list(rows[0].keys()))
            print(" sample:", str(rows[0])[:220])
    except Exception as e: print(f,"ERR",e)

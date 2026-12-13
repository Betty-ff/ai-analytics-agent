import json
for f in ["validation_questions.json","holdout_questions.json","holdout_questions_v2.json"]:
    d=json.load(open("evaluation/questions/"+f,encoding="utf-8"))
    print("\n==",f,len(d))
    for q in d:
        print(q.get("id"), q.get("question"), q.get("expected_rows"))

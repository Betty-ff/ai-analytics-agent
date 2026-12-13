import sqlite3, sys
sys.path.insert(0,'.')
from evaluation.v2.free_sql_specs import FREE_SQL_CASES
conn=sqlite3.connect('data/ecommerce.db')
for cid,_,_,sql in FREE_SQL_CASES:
    try:
        rows=conn.execute(sql).fetchall()
        print(cid, len(rows), rows[:2])
    except Exception as e:
        print('ERR',cid,e)

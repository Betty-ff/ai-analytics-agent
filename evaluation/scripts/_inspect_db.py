import sqlite3, json
conn=sqlite3.connect('seeds/ecommerce.db')
for (name, sql) in conn.execute("select name, sql from sqlite_master where type='table' order by name"):
    print('###', name); print(sql); print()
for t in ['orders','customers','products','returns','order_items']:
    print('##',t,'count',conn.execute(f'select count(*) from {t}').fetchone()[0])
print('status',conn.execute('select status,count(*) from orders group by status').fetchall())
print('channels orders',conn.execute('select channel,count(*) from orders group by channel').fetchall())
print('customer channels',conn.execute('select channel,count(*) from customers group by channel').fetchall())
print('categories',conn.execute('select category,count(*) from products group by category').fetchall())
print('cities',conn.execute('select city,count(*) from customers group by city order by 2 desc').fetchall())
print('reasons',conn.execute('select reason,count(*) from returns group by reason').fetchall())
print('date range',conn.execute('select min(order_date),max(order_date) from orders').fetchone())

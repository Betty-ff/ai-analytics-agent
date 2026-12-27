import json
m={x['id']:x for x in json.load(open('knowledge/builtin/metrics.json',encoding='utf-8'))}
for k in ['category_sales','order_channel_counts','customer_channel_counts','city_gmv','status_counts','category_gross_profit','category_return_rate','gross_profit','top_customer_city','top_category_by_buyers']:
    print('###',k); print(m[k]['sql'])

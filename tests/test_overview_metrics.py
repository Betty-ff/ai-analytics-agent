"""看板口径层回归测试：经营总览必须与「智能问数」同源同口径。

用户反馈：经营总览显示总销售额 1,143.1 万 / 客户数 1,553 / 退货率 6.5%，
智能问数却答 994.3 万 / 2,000 / 7.40%。根因是看板自己按订单级 CSV 聚合，
而 CSV 缺少订单状态，只能算全量口径。这里的测试锁定修复后的契约：
两个入口查同一个指标、走同一条 SQL、得到同一个数。
"""

import json
import unittest
from pathlib import Path

from app import config
from app.ui import overview_dashboard
from app.analytics import overview_metrics
from app.sql_rag.metrics import execute_metric, select_metric

# 槽位 → 看板卡片标签 → 用户会怎么问智能问数
KPI_CASES = {
    "orders": ("总订单", "总订单是多少", "total_order_count"),
    "sales": ("总销售额", "总销售额是多少", "gmv_valid"),
    "customers": ("客户数", "客户数是多少", "customer_count"),
    "return_rate": ("退货率", "退货率是多少", "return_rate"),
    "profit": ("总利润", "总利润是多少", "gross_profit"),
}


class GovernedKpiTests(unittest.TestCase):
    def setUp(self):
        config.reset_builtin_data_source()
        self.metrics = overview_metrics.load_metrics()
        self.db = config.get_active_db_path()

    def test_every_kpi_reads_the_metric_layer(self):
        kpis = overview_metrics.governed_kpis()
        for slot, (_, _, metric_id) in KPI_CASES.items():
            self.assertIn(slot, kpis)
            self.assertEqual(kpis[slot]["metric_id"], metric_id)
            self.assertTrue(kpis[slot]["note"])

    def test_kpi_value_equals_the_metric_sql_result(self):
        kpis = overview_metrics.governed_kpis()
        for slot, (_, _, metric_id) in KPI_CASES.items():
            metric = next(m for m in self.metrics if m["id"] == metric_id)
            raw = execute_metric(metric, self.db)["rows"][0][0]
            self.assertAlmostEqual(kpis[slot]["value"], float(raw), places=6, msg=slot)

    def test_dashboard_number_equals_question_answering_number(self):
        """同一个问题在智能问数里命中的指标，和看板卡片必须给出同一个数。"""
        kpis = overview_metrics.governed_kpis()
        for slot, (_, question, metric_id) in KPI_CASES.items():
            metric = select_metric(question, self.metrics)
            self.assertIsNotNone(metric, f"{question} 未命中任何指标")
            self.assertEqual(metric["id"], metric_id, question)
            answer = execute_metric(metric, self.db)["rows"][0][0]
            self.assertAlmostEqual(kpis[slot]["value"], float(answer), places=6, msg=question)

    def test_customer_count_is_the_registry_customer_count(self):
        """客户数统一为 customers 表客户总数，不是「有订单客户数」。"""
        kpis = overview_metrics.governed_kpis()
        self.assertEqual(kpis["customers"]["metric_id"], "customer_count")
        with_orders = select_metric("有订单客户数是多少", self.metrics)
        self.assertEqual(with_orders["id"], "customers_with_orders")
        self.assertNotEqual(
            kpis["customers"]["value"],
            float(execute_metric(with_orders, self.db)["rows"][0][0]),
        )

    def test_return_rate_is_the_valid_order_ratio(self):
        kpis = overview_metrics.governed_kpis()
        self.assertGreater(kpis["return_rate"]["value"], 0.0)
        self.assertLess(kpis["return_rate"]["value"], 100.0)
        self.assertEqual(kpis["return_rate"]["kind"], "pct")


class GovernedChartTests(unittest.TestCase):
    def setUp(self):
        config.reset_builtin_data_source()
        self.kpis = overview_metrics.governed_kpis()
        self.charts = overview_metrics.governed_charts()

    def test_all_governed_charts_are_present(self):
        self.assertEqual(
            set(self.charts),
            {"sales_trend", "category_pie", "region_bar", "return_rate", "profit"},
        )

    def test_monthly_and_category_sales_add_up_to_gmv(self):
        gmv = self.kpis["sales"]["value"]
        self.assertAlmostEqual(sum(self.charts["sales_trend"].data[0].y), gmv, places=2)
        self.assertAlmostEqual(sum(self.charts["category_pie"].data[0].values), gmv, places=2)

    def test_category_profit_adds_up_to_total_profit(self):
        self.assertAlmostEqual(
            sum(self.charts["profit"].data[0].x), self.kpis["profit"]["value"], places=2
        )

    def test_category_return_rates_are_percentages(self):
        rates = list(self.charts["return_rate"].data[0].x)
        self.assertEqual(len(rates), 6)
        for rate in rates:
            self.assertGreater(rate, 0.0)
            self.assertLess(rate, 100.0)


class GovernedPayloadTests(unittest.TestCase):
    """端到端：口径层数据进入前端 payload 后，卡片文案与图形都要正确。"""

    def _payload(self, **kwargs):
        charts = overview_metrics.governed_charts()
        return json.loads(
            overview_dashboard.build_payload(
                charts, None, None, "更新于 10:19:50",
                governed_kpis=overview_metrics.governed_kpis(), **kwargs
            )
        )

    def test_kpi_cards_show_governed_numbers(self):
        payload = self._payload(footnote="口径：有效订单", subtitle="副标题")
        cards = {card["label"]: card for card in payload["kpis"]}
        self.assertEqual(len(cards), 6)
        self.assertEqual(cards["总订单"]["value"], "3,000")
        self.assertEqual(cards["客户数"]["value"], "2,000")
        self.assertEqual(cards["退货率"]["value"], "7.40%")
        self.assertTrue(cards["总销售额"]["value"].startswith("¥994.3"))
        self.assertTrue(cards["总利润"]["value"].startswith("¥384.8"))
        self.assertEqual(cards["退货率"]["note"], "退货订单 ÷ 有效订单")
        self.assertEqual(cards["客户数"]["note"], "注册客户总数（含未下单）")

    def test_footnote_and_subtitle_reach_the_frontend(self):
        payload = self._payload(footnote="口径：有效订单", subtitle="副标题")
        self.assertEqual(payload["footnote"], "口径：有效订单")
        self.assertEqual(payload["subtitle"], "副标题")

    def test_governed_figures_render_as_real_charts(self):
        charts = self._payload()["charts"]
        self.assertEqual(charts["pie"]["series"][0]["type"], "pie")
        self.assertEqual(len(charts["pie"]["series"][0]["data"]), 6)
        self.assertEqual(charts["region"]["yAxis"]["data"][-1], "Shenzhen")
        self.assertEqual(len(charts["return"]["series"][0]["data"]), 6)
        self.assertTrue(charts["profit"]["series"][0]["data"])
        # 不再是「暂无数据 / 无利润字段」的空状态
        for name in ("trend", "pie", "region", "return", "profit"):
            self.assertFalse(charts[name].get("graphic"), name)

    def test_falls_back_to_csv_kpis_without_governed_layer(self):
        payload = json.loads(
            overview_dashboard.build_payload({}, None, None, "status")
        )
        self.assertEqual(payload["kpis"], [])
        self.assertEqual(payload["footnote"], "")


class WideDataSourceTests(unittest.TestCase):
    """动态（宽表）数据源：口径层切到 wide_metrics.json，不跨库借指标。"""

    def setUp(self):
        config.reset_builtin_data_source()
        if not Path(config.WIDE_DB_PATH).exists():
            self.skipTest("缺少宽表样本库")

    def tearDown(self):
        config.reset_builtin_data_source()

    def test_wide_source_uses_wide_metrics_and_skips_profit(self):
        config.set_wide_data_source(config.WIDE_DB_PATH, config.WIDE_METRICS_PATH)
        kpis = overview_metrics.governed_kpis()
        self.assertEqual(kpis["orders"]["metric_id"], "wide_orders")
        self.assertEqual(kpis["sales"]["metric_id"], "wide_gmv")
        self.assertEqual(kpis["customers"]["metric_id"], "wide_customer_count")
        self.assertEqual(kpis["return_rate"]["metric_id"], "wide_return_rate")
        self.assertNotIn("profit", kpis)  # 宽表无成本字段
        self.assertEqual(overview_metrics.basis_label().startswith("宽表"), True)


if __name__ == "__main__":
    unittest.main()

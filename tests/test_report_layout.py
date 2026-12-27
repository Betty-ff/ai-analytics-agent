"""测试报告图文协同编排逻辑（按论点就近插图、前引导后解读、无文末堆图）。"""
import os
import tempfile
import unittest

from app import config
from app.analytics.report_module import (
    _weave_charts_into_narrative,
    generate_full_report,
    generate_html_report,
    generate_markdown_report,
)


class TestReportInlineChartWeaving(unittest.TestCase):
    def test_full_report_weaves_charts_inline_and_removes_end_dump(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = generate_full_report(
                data_dir=config.get_artifacts_dir(),
                output_dir=tmp,
                use_llm=False,
            )
            html = res["html"]
            md = res["markdown"]

            # 不再存在文末孤立的「可视化图表」章节
            self.assertNotIn("rpt-sec-charts", html)
            self.assertNotIn(">可视化图表<", html)
            self.assertTrue(res["pdf_path"] and os.path.exists(res["pdf_path"]))
            self.assertGreater(os.path.getsize(res["pdf_path"]), 10000)

            # 7 张核心图表均已按论点嵌入正文，且都在「综合业务建议」之前
            body = html.split('<div class="rpt-section">', 1)[1]
            pos_insights = body.index("综合业务建议")
            expected_order = [
                "sales_trend",
                "rfm_scatter",
                "category_pie",
                "region_bar",
                "return_rate",
                "profit",
                "feature_importance",
            ]
            positions = []
            for key in expected_order:
                token = f'data-chart-key="{key}"'
                self.assertIn(token, body, f"缺少行内图表: {key}")
                pos = body.index(token)
                self.assertLess(pos, pos_insights, f"图表 {key} 不应排在综合业务建议之后")
                positions.append(pos)

            # 确认图表按叙事章节顺序递增出现（概览 → 客户 → 销售各小节 → 模型与特征）
            self.assertEqual(positions, sorted(positions))

            # 每张图具备明确的问题说明、结论支撑、编排依据与图后解读
            self.assertIn("说明问题：", html)
            self.assertIn("支撑结论：", html)
            self.assertIn("编排依据：", html)
            self.assertIn("图表解读", html)
            self.assertIn("![图 1：", md)
            self.assertIn("说明问题：", md)

    def test_auto_weaving_when_llm_omits_markers(self):
        llm_raw = (
            "## 一、数据概览\n\n### 1.2 核心经营指标\n\n"
            "| 指标 | 值 |\n|---|---|\n| 总销售额 | ¥100万 |\n\n概览段落。\n\n"
            "## 二、客户分析\n\n### 2.1 RFM 客户分群\n\n"
            "| 客群 | 人数 |\n|---|---|\n| 高价值 | 100 |\n\n"
            "## 三、销售分析\n\n### 3.1 品类结构分析\n\n品类分析段落。\n\n"
            "### 3.2 区域市场分析\n\n区域分析段落。\n\n"
            "### 3.3 退货与风险分析\n\n退货分析段落。\n\n"
            "### 3.4 利润效率分析\n\n利润分析段落。\n\n"
            "## 四、综合业务建议\n\n建议段落。\n"
        )
        summary = {
            "total_rows": 3000,
            "valid_rows": 2623,
            "total_sales": 9943390,
            "total_profit": 3848180,
            "overall_return_rate_pct": 7.4,
            "rfm_segments": {"高价值客户": 129, "流失风险客户": 493},
            "category_analysis": {
                "Home": {"total_sales": 2000000, "sales_pct": 20.1, "total_profit": 700000},
                "Sports": {"total_sales": 1800000, "sales_pct": 18.1, "total_profit": 650000},
            },
            "region_analysis": {
                "Shenzhen": {"total_sales": 3000000, "sales_pct": 30.2},
                "Hangzhou": {"total_sales": 600000, "sales_pct": 6.0},
            },
            "highest_return_category": {"name": "Home", "rate": 7.7},
            "lowest_return_category": {"name": "Pet", "rate": 6.8},
            "model_info": {"sales_model_type": "LightGBM", "top_features": [("quantity", 0.99)]},
        }
        available = {
            "sales_trend",
            "rfm_scatter",
            "category_pie",
            "region_bar",
            "return_rate",
            "profit",
            "feature_importance",
        }
        woven, _, figs = _weave_charts_into_narrative(
            llm_raw,
            available,
            summary,
            selected_sections=["overview", "customer", "sales", "models", "features", "insights"],
        )
        self.assertEqual(len(figs), 7)
        self.assertLess(woven.index("[[CHART:sales_trend]]"), woven.index("## 二、客户分析"))
        self.assertLess(woven.index("[[CHART:rfm_scatter]]"), woven.index("## 三、销售分析"))
        self.assertLess(woven.index("[[CHART:category_pie]]"), woven.index("### 3.2 区域市场分析"))
        self.assertLess(woven.index("[[CHART:region_bar]]"), woven.index("### 3.3 退货与风险分析"))
        self.assertLess(woven.index("[[CHART:return_rate]]"), woven.index("### 3.4 利润效率分析"))
        self.assertLess(woven.index("[[CHART:profit]]"), woven.index("## 模型与特征洞察"))
        self.assertLess(woven.index("[[CHART:feature_importance]]"), woven.index("## 四、综合业务建议"))

    def test_missing_profit_omits_profit_chart_cleanly(self):
        summary = {"total_rows": 200, "total_sales": 33921.39, "total_profit": None}
        html = generate_html_report(
            "## 一、数据概览\n\n[[CHART:sales_trend]]\n\n## 三、销售分析\n\n### 3.4 利润效率分析\n\n[[CHART:profit]]\n",
            png_paths={},
            data_summary=summary,
        )
        self.assertNotIn("[[CHART:", html)
        self.assertNotIn('data-chart-key="profit"', html)
        md = generate_markdown_report(
            "## 三、销售分析\n\n[[CHART:profit]]\n",
            data_summary=summary,
            png_paths={},
        )
        self.assertNotIn("[[CHART:", md)


if __name__ == "__main__":
    unittest.main()

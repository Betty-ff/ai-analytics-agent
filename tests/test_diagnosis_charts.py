import unittest
from pathlib import Path
from unittest.mock import patch

from app.core.agent import _append_diagnosis_charts, _diagnosis_kind
from app.sql_rag.diagnosis import run_gmv_diagnosis, run_returns_diagnosis
from app.sql_rag.diagnosis_charts import (
    charts_as_markdown,
    render_chart,
    render_diagnosis_charts,
    strip_chart_images,
)

DB = Path(__file__).resolve().parents[1] / "seeds" / "ecommerce.db"


class _FakeMsg:
    def __init__(self, name):
        self.name = name


class ReturnsDiagnosisChartTests(unittest.TestCase):
    def _run(self):
        return run_returns_diagnosis(DB, advice_callable=lambda p: "x")

    def test_charts_follow_step_order(self):
        kinds = [c["kind"] for c in self._run()["charts"]]
        # 对比(barh) → 趋势(line) → 归因(bar)
        self.assertEqual(kinds, ["barh", "line", "bar"])

    def test_compare_chart_holds_percent_values(self):
        chart = self._run()["charts"][0]
        self.assertEqual(chart["kind"], "barh")
        self.assertEqual(len(chart["labels"]), len(chart["values"]))
        # 退货率已换算成百分比数值，值域 0~100
        self.assertTrue(all(0 <= v <= 100 for v in chart["values"]))

    def test_trend_chart_values_sum_to_total_returns(self):
        """趋势图数值与概览的退货订单数同源，总和应为 194。"""
        chart = self._run()["charts"][1]
        self.assertEqual(chart["kind"], "line")
        self.assertAlmostEqual(sum(chart["values"]), 194, places=6)

    def test_attribution_chart_uses_chinese_labels(self):
        chart = self._run()["charts"][2]
        self.assertEqual(chart["kind"], "bar")
        self.assertIn("物流延迟", chart["labels"])


class GmvDiagnosisChartTests(unittest.TestCase):
    def _run(self):
        return run_gmv_diagnosis(DB, advice_callable=lambda p: "x")

    def test_charts_follow_step_order(self):
        kinds = [c["kind"] for c in self._run()["charts"]]
        # 对比(bar) → 趋势(line) → 归因(bar)
        self.assertEqual(kinds, ["bar", "line", "bar"])

    def test_trend_chart_values_sum_to_total_gmv(self):
        chart = self._run()["charts"][1]
        self.assertAlmostEqual(sum(chart["values"]), 9943389.71, places=2)

    def test_trend_chart_contains_last_month(self):
        chart = self._run()["charts"][1]
        self.assertIn("2026-10", chart["labels"])


class ChartRendererTests(unittest.TestCase):
    def test_render_returns_three_figures(self):
        result = run_returns_diagnosis(DB, advice_callable=lambda p: "x")
        figs = render_diagnosis_charts(result)
        self.assertEqual(len(figs), 3)
        for fig in figs:
            self.assertGreaterEqual(len(fig.data), 1)

    def test_render_missing_charts_field_returns_empty(self):
        self.assertEqual(render_diagnosis_charts({"status": "ok", "steps": []}), [])

    def test_render_empty_spec_degrades_to_annotated_figure(self):
        """空数据降级为空图：无 trace、有提示标注，不抛异常。"""
        fig = render_chart({"kind": "line", "title": "x", "labels": [], "values": []})
        self.assertEqual(len(fig.data), 0)
        self.assertTrue(fig.layout.annotations)

    def test_error_status_has_empty_charts(self):
        result = run_returns_diagnosis("/nonexistent.db", advice_callable=lambda p: "x")
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["charts"], [])


class ChartsAsMarkdownTests(unittest.TestCase):
    def test_embeds_three_images(self):
        result = run_returns_diagnosis(DB, advice_callable=lambda p: "x")
        # 图片字节由 Kaleido/Chrome 导出，属于外部运行时依赖；单测只验证
        # markdown 组装逻辑，避免测试机 Chrome 不可用时误报。
        with patch("app.sql_rag.diagnosis_charts._figure_to_base64_png", return_value="AAAA"):
            md = charts_as_markdown(result)
        self.assertEqual(md.count("data:image/png;base64,"), 3)
        self.assertTrue(md.startswith("!["))

    def test_empty_result_returns_empty(self):
        self.assertEqual(charts_as_markdown({"status": "ok", "steps": []}), "")


class AgentChartInjectionTests(unittest.TestCase):
    def test_diagnosis_kind_detects_returns(self):
        self.assertEqual(_diagnosis_kind([_FakeMsg("diagnose_returns")]), "returns")

    def test_diagnosis_kind_detects_gmv(self):
        msgs = [_FakeMsg("query_ecommerce_database"), _FakeMsg("diagnose_gmv")]
        self.assertEqual(_diagnosis_kind(msgs), "gmv")

    def test_diagnosis_kind_returns_none_without_diagnosis(self):
        self.assertIsNone(_diagnosis_kind([_FakeMsg("query_ecommerce_database")]))
        self.assertIsNone(_diagnosis_kind([]))

    def test_append_diagnosis_charts_embeds_images(self):
        answer = "退货诊断完成。"
        with patch("app.sql_rag.diagnosis_charts._figure_to_base64_png", return_value="AAAA"):
            out = _append_diagnosis_charts(answer, [_FakeMsg("diagnose_returns")])
        self.assertIn(answer, out)
        self.assertEqual(out.count("data:image/png;base64,"), 3)

    def test_append_diagnosis_charts_noop_without_diagnosis(self):
        answer = "普通回答。"
        out = _append_diagnosis_charts(answer, [_FakeMsg("query_ecommerce_database")])
        self.assertEqual(out, answer)


class StripChartImagesTests(unittest.TestCase):
    def test_strips_data_uri_images(self):
        text = "报告\n\n![图1](data:image/png;base64,AAAA)\n\n![图2](data:image/png;base64,BBBB)\n\n结论"
        out = strip_chart_images(text)
        self.assertIn("报告", out)
        self.assertIn("结论", out)
        self.assertNotIn("data:image", out)
        self.assertNotIn("base64", out)

    def test_plain_text_unchanged(self):
        text = "普通回答，无图。"
        self.assertEqual(strip_chart_images(text), text)

    def test_empty_returns_empty(self):
        self.assertEqual(strip_chart_images(""), "")

    def test_strips_real_chart_markdown(self):
        result = run_returns_diagnosis(DB, advice_callable=lambda p: "x")
        with patch("app.sql_rag.diagnosis_charts._figure_to_base64_png", return_value="AAAA"):
            md = charts_as_markdown(result)
        stripped = strip_chart_images(f"# 退货诊断\n\n正文内容\n\n{md}")
        self.assertNotIn("data:image", stripped)
        self.assertIn("正文内容", stripped)


if __name__ == "__main__":
    unittest.main()

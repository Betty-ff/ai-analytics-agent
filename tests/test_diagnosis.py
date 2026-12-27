import unittest
from pathlib import Path

from app.sql_rag.diagnosis import (
    format_diagnosis_markdown,
    run_gmv_diagnosis,
    run_returns_diagnosis,
)

DB = Path(__file__).resolve().parents[1] / "seeds" / "ecommerce.db"


def _step_detail(result, name):
    for s in result["steps"]:
        if s["name"] == name:
            return s["detail"]
    return ""


class ReturnsDiagnosisTests(unittest.TestCase):
    def _run(self, advice="建议X"):
        return run_returns_diagnosis(DB, advice_callable=lambda p: advice)

    def test_four_steps_produced_in_order(self):
        result = self._run()
        self.assertEqual(result["status"], "ok")
        names = [s["name"] for s in result["steps"]]
        self.assertEqual(names, ["概览", "对比", "趋势", "归因", "建议"])

    def test_overview_has_both_rate_dimensions(self):
        overview = self._run()["steps"][0]["detail"]
        # 订单维度（对照基线 7.4%）
        self.assertIn("194", overview)
        self.assertIn("2623", overview)
        self.assertIn("7.4%", overview)
        # 件数维度（用于品类对比）
        self.assertIn("383", overview)
        self.assertIn("13182", overview)
        self.assertIn("2.9%", overview)
        # 退款额
        self.assertIn("283,413.48", overview)

    def test_compare_reports_no_anomalous_category(self):
        """修复后：各品类件数退货率差异<1pct，应判定无明显异常品类。"""
        compare = self._run()["steps"][1]["detail"]
        self.assertIn("件数维度", compare)
        self.assertIn("Pet", compare)
        self.assertIn("3.2%", compare)  # 最高品类 Pet
        self.assertIn("无明显异常品类", compare)
        # 修复前的错误结论不应再出现
        self.assertNotIn("Electronics 9.6%", compare)
        self.assertNotIn("明显高于整体 7.4%", compare)

    def test_attribution_lists_top_reasons(self):
        reason = _step_detail(self._run(), "归因")
        self.assertIn("物流延迟", reason)
        self.assertIn("发错商品", reason)
        self.assertIn("尺码不合适", reason)

    def test_advice_uses_injected_callable(self):
        advice = _step_detail(self._run("【注入建议】"), "建议")
        self.assertEqual(advice, "【注入建议】")

    def test_advice_falls_back_when_llm_raises(self):
        def boom(prompt):
            raise RuntimeError("LLM 挂了")

        result = run_returns_diagnosis(DB, advice_callable=boom)
        advice = _step_detail(result, "建议")
        self.assertTrue(advice)
        self.assertIn("建议", advice)

    def test_missing_db_returns_error_status(self):
        result = run_returns_diagnosis(
            "/nonexistent/ecommerce.db",
            advice_callable=lambda p: "x",
        )
        self.assertEqual(result["status"], "error")

    def test_summary_mentions_order_dimension_rate(self):
        summary = self._run()["summary"]
        self.assertIn("7.4%", summary)


class GmvDiagnosisTests(unittest.TestCase):
    def _run(self, advice="建议X"):
        return run_gmv_diagnosis(DB, advice_callable=lambda p: advice)

    def test_four_steps_produced_in_order(self):
        result = self._run()
        self.assertEqual(result["status"], "ok")
        names = [s["name"] for s in result["steps"]]
        self.assertEqual(names, ["概览", "对比", "趋势", "归因", "建议"])

    def test_overview_has_correct_gmv_metrics(self):
        overview = self._run()["steps"][0]["detail"]
        self.assertIn("9,943,389.71", overview)  # GMV
        self.assertIn("3,790.85", overview)  # 客单价
        self.assertIn("2,623", overview)  # 有效订单（千分位）
        self.assertIn("1,461", overview)  # 下单客户（千分位）

    def test_compare_identifies_referral_as_weak(self):
        compare = self._run()["steps"][1]["detail"]
        self.assertIn("referral", compare)
        self.assertIn("明显偏弱", compare)
        self.assertIn("31%", compare)  # referral/ organic = 31%

    def test_attribution_identifies_home_as_top(self):
        attribution = _step_detail(self._run(), "归因")
        self.assertIn("Home", attribution)
        self.assertIn("19.7%", attribution)  # Home 占比

    def test_advice_uses_injected_callable(self):
        advice = _step_detail(self._run("【注入GMV建议】"), "建议")
        self.assertEqual(advice, "【注入GMV建议】")

    def test_missing_db_returns_error_status(self):
        result = run_gmv_diagnosis(
            "/nonexistent/ecommerce.db",
            advice_callable=lambda p: "x",
        )
        self.assertEqual(result["status"], "error")

    def test_summary_mentions_gmv(self):
        summary = self._run()["summary"]
        self.assertIn("9,943,390", summary)  # 四舍五入后的 GMV


class MarkdownRenderingTests(unittest.TestCase):
    def test_returns_markdown_has_complete_structure(self):
        result = run_returns_diagnosis(DB, advice_callable=lambda p: "建议")
        md = format_diagnosis_markdown(result, "退货诊断")
        self.assertIn("# 退货诊断", md)
        self.assertIn("## 一、概览", md)
        self.assertIn("## 二、对比", md)
        self.assertIn("## 三、趋势", md)
        self.assertIn("## 四、归因", md)
        self.assertIn("## 五、建议", md)
        self.assertIn("| 品类 | 退货率 |", md)  # 对比表格头
        self.assertIn("| 月份 | 退货数 |", md)  # 趋势表格头
        self.assertIn("| Pet |", md)

    def test_gmv_markdown_has_full_share_column(self):
        """锁定排版确定性：占比列由代码算全，不应再出现「—」占位。"""
        result = run_gmv_diagnosis(DB, advice_callable=lambda p: "建议")
        md = format_diagnosis_markdown(result, "GMV 诊断")
        self.assertIn("| 品类 | GMV | 占比 |", md)  # 归因表格头
        self.assertNotIn("—", md)  # 不应有空占位
        self.assertIn("| Home |", md)
        self.assertIn("| Pet |", md)

    def test_gmv_trend_identifies_truncation(self):
        """趋势步骤应识别末月 2026-10 的数据截断。"""
        result = run_gmv_diagnosis(DB, advice_callable=lambda p: "建议")
        trend = [s for s in result["steps"] if s["name"] == "趋势"][0]["detail"]
        self.assertIn("2026-10", trend)
        self.assertIn("数据截断", trend)
        self.assertIn("峰值", trend)


if __name__ == "__main__":
    unittest.main()

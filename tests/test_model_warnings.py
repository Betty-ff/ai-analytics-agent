"""collect_model_warnings 单元测试：小样本/模型失败要在 UI 明确提示。"""
import unittest

from app.analytics.auto_pipeline import collect_model_warnings


def _ok_models() -> dict:
    return {
        "regression": {"best_model": "xgboost", "r2": 0.8},
        "classification": {"best_model": "lgbm", "accuracy": 0.9, "auc": 0.8},
    }


class TestCollectModelWarnings(unittest.TestCase):
    def test_no_problems_when_models_ok(self):
        self.assertEqual(collect_model_warnings({"models": _ok_models()}), [])

    def test_empty_results(self):
        self.assertEqual(collect_model_warnings({}), [])

    def test_missing_models_key(self):
        # models 不存在 -> 视为无异常（分类被跳过的情况另由 classification 键缺失处理）
        self.assertEqual(collect_model_warnings({"models": {}}), [])

    def test_regression_error(self):
        results = {
            "models": {
                "regression": {"error": "缺少销售金额列"},
                "classification": _ok_models()["classification"],
            }
        }
        problems = collect_model_warnings(results)
        self.assertEqual(len(problems), 1)
        self.assertIn("销售预测模型未生成", problems[0])
        self.assertIn("缺少销售金额列", problems[0])

    def test_classification_error(self):
        results = {
            "models": {
                "regression": _ok_models()["regression"],
                "classification": {"error": "退货正样本只有 1 条"},
            }
        }
        problems = collect_model_warnings(results)
        self.assertEqual(len(problems), 1)
        self.assertIn("退货预测模型未生成", problems[0])
        self.assertIn("退货正样本只有 1 条", problems[0])

    def test_classification_weak_model(self):
        results = {
            "models": {
                "regression": _ok_models()["regression"],
                "classification": {"best_model": "lgbm", "weak_model": True},
            }
        }
        problems = collect_model_warnings(results)
        self.assertEqual(len(problems), 1)
        self.assertIn("判别力不足", problems[0])
        self.assertIn("品类退货率", problems[0])

    def test_classification_skipped(self):
        # classification 键缺失 = 退货列缺失或单一取值，模型被跳过
        results = {"models": {"regression": _ok_models()["regression"]}}
        problems = collect_model_warnings(results)
        self.assertEqual(len(problems), 1)
        self.assertIn("退货预测模型未训练", problems[0])
        self.assertIn("退货标识", problems[0])

    def test_both_models_fail(self):
        results = {
            "models": {
                "regression": {"error": "缺少销售金额列"},
                "classification": {"error": "退货正样本只有 1 条"},
            }
        }
        problems = collect_model_warnings(results)
        self.assertEqual(len(problems), 2)


if __name__ == "__main__":
    unittest.main()

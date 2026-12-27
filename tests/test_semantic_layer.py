import unittest

from app.sql_rag.semantic_layer import (
    SemanticLayerError,
    build_decompose_prompt,
    build_sql,
    load_dimensions,
    load_measures,
    parse_semantic_output,
    validate_semantic_intent,
)


class SemanticAllowlistTests(unittest.TestCase):
    """白名单校验：只有注册的度量/维度/聚合、且合法组合才通过。"""

    @classmethod
    def setUpClass(cls):
        cls.measures = load_measures()
        cls.dimensions = load_dimensions()

    def test_decompose_prompt_lists_measures_dimensions_and_forbids_sql(self):
        prompt = build_decompose_prompt(
            "各品类销售额是多少",
            self.measures,
            self.dimensions,
        )

        self.assertIn("gmv", prompt)
        self.assertIn("category", prompt)
        self.assertIn("各品类销售额是多少", prompt)
        self.assertIn("不要生成 SQL", prompt)
        # 派生度量不应出现在可自由组合的目录里
        self.assertNotIn("avg_order_value", prompt)

    # ── 合法组合 ──────────────────────────────────

    def test_valid_grouped_combination(self):
        result = validate_semantic_intent(
            {"measure_id": "gmv", "dimension_id": "category", "aggregation": "full"},
            self.measures,
            self.dimensions,
        )

        self.assertEqual(result["measure"]["id"], "gmv")
        self.assertEqual(result["dimension"]["id"], "category")
        self.assertEqual(result["aggregation"], "full")

    def test_valid_top1_combination(self):
        result = validate_semantic_intent(
            {"measure_id": "units_sold", "dimension_id": "category", "aggregation": "top1"},
            self.measures,
            self.dimensions,
        )

        self.assertEqual(result["aggregation"], "top1")

    def test_valid_single_value_with_null_dimension(self):
        result = validate_semantic_intent(
            {"measure_id": "gmv", "dimension_id": None, "aggregation": None},
            self.measures,
            self.dimensions,
        )

        self.assertIsNone(result["dimension"])
        self.assertIsNone(result["aggregation"])

    def test_valid_status_dimension_only_for_unfiltered_order_count(self):
        result = validate_semantic_intent(
            {"measure_id": "order_count", "dimension_id": "status", "aggregation": "full"},
            self.measures,
            self.dimensions,
        )

        self.assertEqual(result["dimension"]["id"], "status")

    # ── 非法：度量 / 维度 / 聚合 白名单 ─────────────

    def test_rejects_unknown_measure(self):
        with self.assertRaisesRegex(SemanticLayerError, "未知度量"):
            validate_semantic_intent(
                {"measure_id": "hacked_metric", "dimension_id": None, "aggregation": None},
                self.measures,
                self.dimensions,
            )

    def test_rejects_unknown_dimension(self):
        with self.assertRaisesRegex(SemanticLayerError, "未知维度"):
            validate_semantic_intent(
                {"measure_id": "gmv", "dimension_id": "fake_dim", "aggregation": "full"},
                self.measures,
                self.dimensions,
            )

    def test_rejects_invalid_aggregation(self):
        with self.assertRaisesRegex(SemanticLayerError, "非法聚合"):
            validate_semantic_intent(
                {"measure_id": "gmv", "dimension_id": "category", "aggregation": "avg"},
                self.measures,
                self.dimensions,
            )

    def test_rejects_unsupported_sentinel(self):
        with self.assertRaises(SemanticLayerError):
            validate_semantic_intent(None, self.measures, self.dimensions)

    # ── 非法：度量 × 维度 矩阵 ─────────────────────

    def test_rejects_dimension_outside_allowed_matrix(self):
        # GMV 不允许按「退货原因」分组
        with self.assertRaisesRegex(SemanticLayerError, "allowed_dimensions"):
            validate_semantic_intent(
                {"measure_id": "gmv", "dimension_id": "return_reason", "aggregation": "full"},
                self.measures,
                self.dimensions,
            )

    def test_rejects_status_for_valid_order_count(self):
        # 有效订单数已过滤状态，再按状态分组无意义
        with self.assertRaisesRegex(SemanticLayerError, "allowed_dimensions"):
            validate_semantic_intent(
                {"measure_id": "valid_order_count", "dimension_id": "status", "aggregation": "full"},
                self.measures,
                self.dimensions,
            )

    def test_rejects_derived_measure_combination(self):
        # 派生度量（客单价）不参与自由组合
        with self.assertRaisesRegex(SemanticLayerError, "派生度量"):
            validate_semantic_intent(
                {"measure_id": "avg_order_value", "dimension_id": "category", "aggregation": "full"},
                self.measures,
                self.dimensions,
            )


class SemanticSQLBuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.measures = load_measures()
        cls.dimensions = load_dimensions()

    def _sql(self, intent):
        return build_sql(
            validate_semantic_intent(intent, self.measures, self.dimensions)
        )

    def test_grouped_sql_joins_products_and_filters_valid(self):
        sql = self._sql(
            {"measure_id": "gmv", "dimension_id": "category", "aggregation": "full"}
        )

        self.assertIn("JOIN products p ON oi.product_id = p.product_id", sql)
        self.assertIn("WHERE o.status IN ('completed', 'paid')", sql)
        self.assertIn("GROUP BY p.category", sql)
        self.assertIn("ORDER BY p.category", sql)

    def test_top1_sql_orders_by_measure_desc_with_limit(self):
        sql = self._sql(
            {"measure_id": "units_sold", "dimension_id": "category", "aggregation": "top1"}
        )

        self.assertIn("ORDER BY units_sold DESC", sql)
        self.assertIn("LIMIT 1", sql)

    def test_single_value_sql_has_no_group_by(self):
        sql = self._sql({"measure_id": "gmv", "dimension_id": None, "aggregation": None})

        self.assertNotIn("GROUP BY", sql)
        self.assertIn("AS gmv", sql)

    def test_refund_category_joins_returns_path(self):
        # returns 事实表 → products 走 r.product_id，而非 oi.product_id
        sql = self._sql(
            {"measure_id": "refund_total", "dimension_id": "category", "aggregation": "full"}
        )

        self.assertIn("JOIN products p ON r.product_id = p.product_id", sql)
        self.assertNotIn("WHERE o.status", sql)  # 退款不过滤有效订单

    def test_order_count_by_city_joins_customers_path(self):
        sql = self._sql(
            {"measure_id": "order_count", "dimension_id": "city", "aggregation": "full"}
        )

        self.assertIn("JOIN customers c ON o.customer_id = c.customer_id", sql)

    def test_month_dimension_uses_substr_expression(self):
        sql = self._sql(
            {"measure_id": "gmv", "dimension_id": "month", "aggregation": "full"}
        )

        self.assertIn("substr(o.order_date, 1, 7)", sql)


class SemanticParseTests(unittest.TestCase):
    def test_parses_json_intent(self):
        result = parse_semantic_output(
            '{"measure_id": "gmv", "dimension_id": "category", "aggregation": "full"}'
        )

        self.assertEqual(result["measure_id"], "gmv")
        self.assertEqual(result["dimension_id"], "category")
        self.assertEqual(result["aggregation"], "full")

    def test_parses_fenced_json(self):
        result = parse_semantic_output(
            '```json\n{"measure_id": "gmv", "dimension_id": null, "aggregation": null}\n```'
        )

        self.assertIsNone(result["dimension_id"])

    def test_unsupported_returns_none(self):
        self.assertIsNone(parse_semantic_output("UNSUPPORTED"))

    def test_missing_measure_id_raises(self):
        with self.assertRaisesRegex(SemanticLayerError, "measure_id"):
            parse_semantic_output('{"dimension_id": "category"}')


if __name__ == "__main__":
    unittest.main()

import json
import unittest
from types import SimpleNamespace

from app.sql_rag.response_guard import (
    append_rag_sources,
    database_evidence_text,
    ensure_grounded_answer,
    extract_grounding_values,
    format_rag_sources,
    format_grounded_answer,
    ground_agent_messages,
    validate_rag_claim_support,
    validate_final_answer,
)


class ResponseGuardTests(unittest.TestCase):
    def test_ignores_incomplete_sql_function_fragment(self):
        support = validate_rag_claim_support(
            "退款金额可以用 sum_ 汇总。",
            [
                {
                    "status": "ok",
                    "results": [
                        {
                            "source": "metric_dictionary",
                            "section": "退款金额",
                            "text": "退款金额使用 SUM(refund_amount) 汇总。",
                        }
                    ],
                }
            ],
        )

        self.assertTrue(support["supported"])
        self.assertNotIn("sum_", support["unsupported_terms"])

    def setUp(self):
        self.tool_result = {
            "status": "ok",
            "columns": ["channel", "order_count"],
            "rows": [["organic", 999]],
            "source": "metric_layer",
        }

    def test_extracts_string_values_from_result_rows(self):
        values = extract_grounding_values(self.tool_result)

        self.assertEqual(values, ["organic"])

    def test_accepts_answer_that_preserves_original_enum(self):
        self.assertTrue(
            validate_final_answer(
                "订单最多的渠道是 organic，共 999 单。",
                ["organic"],
            )
        )

    def test_rejects_answer_that_replaces_original_enum(self):
        self.assertFalse(
            validate_final_answer(
                "订单最多的渠道是有机搜索，共 999 单。",
                ["organic"],
            )
        )

    def test_keeps_valid_answer_without_calling_repair_model(self):
        answer = "订单最多的渠道是 organic，共 999 单。"

        def repair_model(prompt):
            raise AssertionError("合法回答不应调用修复模型")

        result = ensure_grounded_answer(
            "哪个渠道订单最多？",
            self.tool_result,
            answer,
            repair_model,
        )

        self.assertEqual(result, answer)

    def test_uses_repaired_answer_when_it_preserves_enum(self):
        result = ensure_grounded_answer(
            "哪个渠道订单最多？",
            self.tool_result,
            "订单最多的是有机搜索，共 999 单。",
            lambda prompt: "订单最多的渠道是 organic，共 999 单。",
        )

        self.assertIn("organic", result)
        self.assertIn("999", result)

    def test_falls_back_to_structured_answer_when_repair_still_invalid(self):
        result = ensure_grounded_answer(
            "哪个渠道订单最多？",
            self.tool_result,
            "订单最多的是有机搜索，共 999 单。",
            lambda prompt: "订单最多的是有机搜索，共 999 单。",
        )

        self.assertEqual(result, format_grounded_answer(self.tool_result))
        self.assertIn("organic", result)

    def test_grounds_last_ai_message_from_agent_messages(self):
        messages = [
            SimpleNamespace(type="human", content="哪个渠道订单最多？"),
            SimpleNamespace(
                type="tool",
                content=json.dumps(self.tool_result, ensure_ascii=False),
            ),
            SimpleNamespace(
                type="ai",
                content="订单最多的是有机搜索，共 999 单。",
            ),
        ]

        result = ground_agent_messages(
            messages,
            lambda prompt: "订单最多的渠道是 organic，共 999 单。",
        )

        self.assertIn("organic", result)

    def test_formats_rag_sources_with_display_name_and_source_id(self):
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "1. 收入指标 / GMV",
                    "text": "GMV 扣除明细折扣。",
                },
                {
                    "source": "schema_card",
                    "section": "7. 指标口径 / 7.1 GMV",
                    "text": "GMV 使用 completed 或 paid 订单。",
                },
            ],
        }

        result = format_rag_sources(tool_result)

        self.assertEqual(
            result,
            "来源：\n"
            "- 指标字典（metric_dictionary） / 1. 收入指标 / GMV\n"
            "- Schema 卡片（schema_card） / 7. 指标口径 / 7.1 GMV",
        )

    def test_replaces_model_written_source_block_with_authoritative_sources(self):
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "1. 收入指标 / GMV",
                    "text": "GMV 扣除明细折扣。",
                }
            ],
        }
        draft_answer = (
            "GMV 会扣除明细折扣。\n\n"
            "来源：\n"
            "- data_limitations / 合成数据"
        )

        result = append_rag_sources(draft_answer, [tool_result])

        self.assertTrue(result.startswith("GMV 会扣除明细折扣。"))
        self.assertNotIn("data_limitations / 合成数据", result)
        self.assertIn(
            "- 指标字典（metric_dictionary） / 1. 收入指标 / GMV",
            result,
        )

    def test_replaces_multiple_model_source_sections_and_keeps_body(self):
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "1. 收入指标 / GMV",
                    "text": "GMV 扣除明细折扣。",
                }
            ],
        }
        draft_answer = (
            "数据来源会影响指标口径的理解。\n\n"
            "GMV 会扣除明细折扣。\n\n"
            "以上信息来源于：\n"
            "- `metric_dictionary` 中的 GMV\n"
            "- `schema_card` 中的 GMV\n\n"
            "来源：\n"
            "- 指标定义 / GMV"
        )

        result = append_rag_sources(draft_answer, [tool_result])

        self.assertTrue(
            result.startswith("数据来源会影响指标口径的理解。")
        )
        self.assertNotIn("以上信息来源于", result)
        self.assertNotIn("`metric_dictionary` 中的 GMV", result)
        self.assertEqual(result.count("来源："), 1)
        self.assertIn(
            "- 指标字典（metric_dictionary） / 1. 收入指标 / GMV",
            result,
        )

    def test_replaces_variant_source_header_created_by_model(self):
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "1. 收入指标 / GMV",
                    "text": "GMV 扣除明细折扣。",
                }
            ],
        }
        draft_answer = (
            "GMV 会扣除明细折扣。\n\n"
            "详细信息来源于：\n"
            "- `metric_dictionary` 中的 GMV\n"
            "- `schema_card` 中的 GMV"
        )

        result = append_rag_sources(draft_answer, [tool_result])

        self.assertNotIn("详细信息来源于", result)
        self.assertNotIn("`metric_dictionary` 中的 GMV", result)
        self.assertEqual(result.count("来源："), 1)

    def test_ground_agent_messages_appends_rag_sources_from_tool_message(self):
        tool_result = {
            "status": "ok",
            "query": "本项目 GMV 口径是什么？",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "1. 收入指标 / GMV",
                    "text": "GMV 扣除明细折扣。",
                    "score": 0.4,
                }
            ],
        }
        messages = [
            SimpleNamespace(type="human", content="本项目 GMV 口径是什么？"),
            SimpleNamespace(
                type="tool",
                content=json.dumps(tool_result, ensure_ascii=False),
            ),
            SimpleNamespace(
                type="ai",
                content=(
                    "GMV 会扣除明细折扣。\n\n"
                    "来源：\n"
                    "- 指标定义 / GMV"
                ),
            ),
        ]

        result = ground_agent_messages(messages, lambda prompt: "unused")

        self.assertTrue(result.startswith("GMV 会扣除明细折扣。"))
        self.assertNotIn("- 指标定义 / GMV", result)
        self.assertIn(
            "- 指标字典（metric_dictionary） / 1. 收入指标 / GMV",
            result,
        )

    def test_appends_prefetched_rag_sources_without_tool_message(self):
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "data_limitations",
                    "section": "合成数据",
                    "text": "当前数据库使用合成电商数据。",
                }
            ],
        }
        messages = [
            SimpleNamespace(
                type="human",
                content="这些数据能代表真实企业经营结论吗？",
            ),
            SimpleNamespace(
                type="ai",
                content="这些数据不能代表真实企业经营结论。",
            ),
        ]

        result = ground_agent_messages(
            messages,
            lambda prompt: "unused",
            rag_tool_results=[tool_result],
        )

        self.assertIn("这些数据不能代表真实企业经营结论。", result)
        self.assertIn(
            "- 数据限制说明（data_limitations） / 合成数据",
            result,
        )

    def test_flags_answer_claim_with_identifier_absent_from_evidence(self):
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "GMV",
                    "text": "GMV 扣除明细折扣。",
                }
            ],
        }

        result = validate_rag_claim_support(
            "GMV 的 supplier_rating 字段决定成交金额。",
            [tool_result],
        )

        self.assertFalse(result["supported"])
        self.assertEqual(result["unsupported_terms"], ["supplier_rating"])

    def test_accepts_answer_claim_when_identifier_exists_in_evidence(self):
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "退款金额",
                    "text": "退款金额等于 returns.refund_amount 求和。",
                }
            ],
        }

        result = validate_rag_claim_support(
            "退款金额按 returns.refund_amount 汇总。",
            [tool_result],
        )

        self.assertTrue(result["supported"])
        self.assertEqual(result["unsupported_terms"], [])

    def test_accepts_identifier_suffix_of_fully_qualified_field(self):
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "退款金额",
                    "text": "退款金额等于 returns.refund_amount 求和。",
                }
            ],
        }

        result = validate_rag_claim_support(
            "退款金额按 refund_amount 汇总。",
            [tool_result],
        )

        self.assertTrue(result["supported"])
        self.assertEqual(result["unsupported_terms"], [])

    def test_ignores_rag_source_ids_in_answer_prose(self):
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "GMV",
                    "text": "GMV 扣除明细折扣。",
                }
            ],
        }

        result = validate_rag_claim_support(
            "根据 metric_dictionary 中的说明，GMV 扣除明细折扣。",
            [tool_result],
        )

        self.assertTrue(result["supported"])
        self.assertEqual(result["unsupported_terms"], [])

    def test_ignores_formula_words_that_are_not_business_identifiers(self):
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "客单价 AOV",
                    "text": "客单价 = GMV ÷ 有效订单数。",
                }
            ],
        }

        result = validate_rag_claim_support(
            "Average Order Value 等于 AOV。",
            [tool_result],
        )

        self.assertTrue(result["supported"])
        self.assertEqual(result["unsupported_terms"], [])

    def test_ignores_generic_sku_term_in_answer_prose(self):
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "schema_card",
                    "section": "5.4 order_items / 风险和限制",
                    "text": "order_id 和 product_id 不是唯一业务键。",
                }
            ],
        }

        result = validate_rag_claim_support(
            "同一 SKU 重复出现时，order_id 和 product_id 不唯一。",
            [tool_result],
        )

        self.assertTrue(result["supported"])
        self.assertEqual(result["unsupported_terms"], [])

    def test_ignores_sql_keywords_and_tool_names_in_answer_prose(self):
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "schema_card",
                    "section": "5.4 order_items / 风险和限制",
                    "text": "order_id 和 product_id 不是唯一业务键。",
                }
            ],
        }

        result = validate_rag_claim_support(
            "不要用 SELECT 或 WITH 查询 predict_sales；"
            "order_id 和 product_id 不唯一。",
            [tool_result],
        )

        self.assertTrue(result["supported"])
        self.assertEqual(result["unsupported_terms"], [])

    def test_ignores_short_uppercase_noise_and_domain_fragments(self):
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "schema_card",
                    "section": "5.3 orders / 风险和限制",
                    "text": "直接连接 order_items 后，订单级优惠券会重复。",
                }
            ],
        }

        result = validate_rag_claim_support(
            (
                "订单级优惠券直接连接商品明细后会重复。"
                "BF BA AE AC 95 89 88 example.com"
            ),
            [tool_result],
        )

        self.assertTrue(result["supported"])
        self.assertEqual(result["unsupported_terms"], [])

    def test_ignores_plain_uppercase_business_words(self):
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "订单渠道",
                    "text": "订单渠道使用 orders.channel，不等同于客户获客渠道。",
                }
            ],
        }

        result = validate_rag_claim_support(
            "APP 页面来源和客户注册渠道不是同一个概念。",
            [tool_result],
        )

        self.assertTrue(result["supported"])
        self.assertEqual(result["unsupported_terms"], [])

    def test_still_flags_unsupported_three_digit_claim_value(self):
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "schema_card",
                    "section": "5.3 orders / 风险和限制",
                    "text": "直接连接 order_items 后，订单级优惠券会重复。",
                }
            ],
        }

        result = validate_rag_claim_support(
            "订单级优惠券重复后金额达到 999 元。",
            [tool_result],
        )

        self.assertFalse(result["supported"])
        self.assertEqual(result["unsupported_terms"], ["999"])

    def test_does_not_append_sources_for_insufficient_evidence(self):
        tool_result = {
            "status": "insufficient_knowledge",
            "results": [
                {
                    "source": "schema_card",
                    "section": "2. 数据库位置",
                    "text": "项目数据库位于本地目录。",
                }
            ],
        }

        result = append_rag_sources("当前知识不足。", [tool_result])

        self.assertEqual(result, "当前知识不足。")

    def test_database_evidence_text_extracts_rows_and_identifiers(self):
        tool_result = {
            "status": "ok",
            "columns": ["gmv"],
            "rows": [[9943389.71]],
            "metric_id": "gmv_valid",
            "metric_name": "有效订单 GMV",
            "source": "metric_layer",
        }

        evidence = database_evidence_text(tool_result)

        self.assertIn("9943389.71", evidence)
        self.assertIn("gmv_valid", evidence)
        self.assertIn("metric_layer", evidence)

    def test_database_evidence_text_empty_for_non_database_result(self):
        rag_result = {
            "status": "ok",
            "results": [{"source": "metric_dictionary", "text": "GMV"}],
        }

        self.assertEqual(database_evidence_text(rag_result), "")
        self.assertEqual(database_evidence_text(None), "")

    def test_database_number_not_flagged_with_extra_evidence(self):
        rag = {
            "status": "ok",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "GMV",
                    "text": "GMV 扣除明细折扣。",
                }
            ],
        }

        result = validate_rag_claim_support(
            "GMV 是 9943389.71，来自 gmv_valid 指标。",
            [rag],
            extra_evidence="9943389.71\ngmv_valid",
        )

        self.assertTrue(result["supported"])
        self.assertEqual(result["unsupported_terms"], [])

    def test_wan_unit_conversion_number_is_skipped(self):
        rag = {
            "status": "ok",
            "results": [
                {
                    "source": "baseline_metrics",
                    "section": "三",
                    "text": "GMV 9,943,389.71",
                }
            ],
        }

        result = validate_rag_claim_support(
            "GMV 约 994.34 万元。",
            [rag],
        )

        self.assertTrue(result["supported"])

    def test_fabricated_number_still_flagged(self):
        rag = {
            "status": "ok",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "GMV",
                    "text": "GMV 扣除明细折扣。",
                }
            ],
        }

        result = validate_rag_claim_support(
            "GMV 是 999999.99，来自 supplier_rating 字段。",
            [rag],
        )

        self.assertFalse(result["supported"])
        self.assertIn("999999.99", result["unsupported_terms"])

    def test_ground_agent_messages_trusts_baseline_context_numbers(self):
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "2. 订单与退款指标 / 退货率",
                    "text": "退货率 = 退货订单数 ÷ 有效订单数。",
                }
            ],
        }
        messages = [
            SimpleNamespace(type="human", content="整体退货率正常吗？"),
            SimpleNamespace(
                type="tool",
                content=json.dumps(tool_result, ensure_ascii=False),
            ),
            SimpleNamespace(
                type="ai",
                content="退货率 7.4% 正常，分母是有效订单 2623 单。",
            ),
        ]

        # 无 trusted_context：prompt 内置基线数字被判为无证据幻觉，被拦截
        rejected = ground_agent_messages(messages, lambda prompt: "unused")
        self.assertIn("不足以支持", rejected)

        # 有 trusted_context：基线数字可信，正常返回
        accepted = ground_agent_messages(
            messages,
            lambda prompt: "unused",
            trusted_context="有效订单(completed+paid) 2623；退货率 7.4%",
        )
        self.assertIn("2623", accepted)
        self.assertNotIn("不足以支持", accepted)

    def test_ground_agent_messages_still_flags_fabricated_number_with_context(self):
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "2. 订单与退款指标 / 退货率",
                    "text": "退货率 = 退货订单数 ÷ 有效订单数。",
                }
            ],
        }
        messages = [
            SimpleNamespace(type="human", content="整体退货率正常吗？"),
            SimpleNamespace(
                type="tool",
                content=json.dumps(tool_result, ensure_ascii=False),
            ),
            SimpleNamespace(
                type="ai",
                content="退货率是 23.8%，属于异常偏高。",
            ),
        ]

        # 即使有 trusted_context，编造基线外的数字仍被拦截
        result = ground_agent_messages(
            messages,
            lambda prompt: "unused",
            trusted_context="有效订单(completed+paid) 2623；退货率 7.4%",
        )

        self.assertIn("不足以支持", result)
        self.assertIn("23.8", result)


if __name__ == "__main__":
    unittest.main()

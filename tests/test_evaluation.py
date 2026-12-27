import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from app.sql_rag.evaluation import (
    FAILURE_CATEGORIES,
    classify_failure_category,
    evaluate_rag_agent_messages,
    run_evaluation,
    score_rag_answer,
)


class EvaluationTests(unittest.TestCase):
    def test_failure_categories_cover_the_frozen_taxonomy(self):
        self.assertEqual(
            FAILURE_CATEGORIES,
            (
                "tool_not_called",
                "wrong_tool",
                "candidate_miss",
                "rerank_miss",
                "evidence_false_positive",
                "evidence_false_negative",
                "answer_expression_gap",
                "claim_guard_false_positive",
                "agent_disobedience",
            ),
        )

    def test_classifies_candidate_miss_and_passed_results(self):
        self.assertEqual(
            classify_failure_category(
                {
                    "passed": False,
                    "retrieval_hit": False,
                    "evidence_status": "ok",
                }
            ),
            "candidate_miss",
        )
        self.assertIsNone(
            classify_failure_category(
                {
                    "passed": True,
                    "retrieval_hit": True,
                    "evidence_status": "ok",
                }
            )
        )

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "evaluation_test.db"
        connection = sqlite3.connect(self.db_path)
        connection.execute("CREATE TABLE orders (order_id INTEGER PRIMARY KEY, status TEXT)")
        connection.executemany(
            "INSERT INTO orders (status) VALUES (?)",
            [("completed",), ("completed",), ("paid",)],
        )
        connection.commit()
        connection.close()
        self.schema = "## orders\n- order_id: INTEGER PRIMARY KEY\n- status: TEXT"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_marks_correct_rows_as_passed_ignoring_order(self):
        cases = [
            {
                "id": "status-count",
                "question": "按状态统计订单数",
                "expected_rows": [["paid", 1], ["completed", 2]],
            }
        ]

        result = run_evaluation(
            cases,
            self.schema,
            self.db_path,
            lambda prompt: (
                "SELECT status, COUNT(*) AS order_count "
                "FROM orders GROUP BY status ORDER BY status;"
            ),
        )

        self.assertEqual(result["total"], 1)
        self.assertEqual(result["passed"], 1)
        self.assertTrue(result["results"][0]["passed"])

    def test_uses_numeric_tolerance_for_decimal_results(self):
        cases = [
            {
                "id": "decimal",
                "question": "返回测试金额",
                "expected_rows": [[10.001]],
            }
        ]

        result = run_evaluation(
            cases,
            self.schema,
            self.db_path,
            lambda prompt: "SELECT 10.0 AS amount;",
        )

        self.assertTrue(result["results"][0]["passed"])

    def test_marks_unanswerable_result_as_failed(self):
        cases = [
            {
                "id": "inventory",
                "question": "当前库存是多少？",
                "expected_rows": [[0]],
            }
        ]

        result = run_evaluation(
            cases,
            self.schema,
            self.db_path,
            lambda prompt: "UNANSWERABLE: 当前数据库没有库存表",
        )

        self.assertEqual(result["passed"], 0)
        self.assertEqual(result["results"][0]["status"], "unanswerable")
        self.assertFalse(result["results"][0]["passed"])

    def test_uses_injected_query_runner(self):
        cases = [
            {
                "id": "injected",
                "question": "返回 1",
                "expected_rows": [[1]],
            }
        ]
        calls = []

        def runner(question, schema_card, db_path, model_callable):
            calls.append(question)
            return {
                "status": "ok",
                "sql": "SELECT 1;",
                "rows": [(1,)],
                "truncated": False,
            }

        result = run_evaluation(
            cases,
            self.schema,
            self.db_path,
            lambda prompt: "unused",
            query_runner=runner,
        )

        self.assertEqual(calls, ["返回 1"])
        self.assertEqual(result["passed"], 1)

    def test_preserves_selected_tables_from_query_runner(self):
        cases = [
            {
                "id": "selected-tables",
                "question": "订单数",
                "expected_rows": [[1]],
            }
        ]

        result = run_evaluation(
            cases,
            self.schema,
            self.db_path,
            lambda prompt: "unused",
            query_runner=lambda *args: {
                "status": "ok",
                "sql": "SELECT 1;",
                "rows": [(1,)],
                "truncated": False,
                "selected_tables": ["orders"],
            },
        )

        self.assertEqual(result["results"][0]["selected_tables"], ["orders"])

    def test_preserves_metric_identity_from_query_runner(self):
        cases = [
            {
                "id": "metric-identity",
                "question": "订单数",
                "expected_rows": [[1]],
            }
        ]

        result = run_evaluation(
            cases,
            self.schema,
            self.db_path,
            lambda prompt: "unused",
            query_runner=lambda *args: {
                "status": "ok",
                "sql": "SELECT 1;",
                "rows": [(1,)],
                "truncated": False,
                "metric_id": "total_order_count",
                "metric_name": "全部订单数",
            },
        )

        self.assertEqual(
            result["results"][0]["metric_id"],
            "total_order_count",
        )
        self.assertEqual(result["results"][0]["metric_name"], "全部订单数")

    def test_scores_rag_answer_with_correct_content_and_citation(self):
        case = {
            "id": "gmv-definition",
            "expected_source": "metric_dictionary",
            "expected_section": "GMV",
            "expected_keywords": ["明细折扣", "优惠券"],
        }
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "1. 收入指标 / GMV",
                    "text": "GMV 扣除明细折扣，但不扣除订单级优惠券。",
                }
            ],
        }
        answer = (
            "GMV 会扣除明细折扣，但不扣除订单级优惠券。\n\n"
            "来源：\n"
            "- metric_dictionary / 1. 收入指标 / GMV"
        )

        score = score_rag_answer(case, tool_result, answer)

        self.assertTrue(score["retrieval_hit"])
        self.assertTrue(score["answer_keyword_hit"])
        self.assertTrue(score["answer_concept_hit"])
        self.assertTrue(score["citation_hit"])
        self.assertFalse(score["fabricated_citation"])
        self.assertTrue(score["passed"])

    def test_flags_citation_not_returned_by_retrieval_tool(self):
        case = {
            "id": "gmv-definition",
            "expected_source": "metric_dictionary",
            "expected_section": "GMV",
            "expected_keywords": ["明细折扣"],
        }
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
        answer = (
            "GMV 会扣除明细折扣。\n\n"
            "来源：\n"
            "- data_limitations / 合成数据"
        )

        score = score_rag_answer(case, tool_result, answer)

        self.assertTrue(score["retrieval_hit"])
        self.assertTrue(score["answer_keyword_hit"])
        self.assertFalse(score["citation_hit"])
        self.assertTrue(score["fabricated_citation"])
        self.assertFalse(score["passed"])

    def test_flags_answer_missing_required_business_terms(self):
        case = {
            "id": "gmv-definition",
            "expected_source": "metric_dictionary",
            "expected_section": "GMV",
            "expected_keywords": ["明细折扣", "优惠券"],
        }
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "1. 收入指标 / GMV",
                    "text": "GMV 扣除明细折扣，但不扣除订单级优惠券。",
                }
            ],
        }
        answer = (
            "GMV 已按项目口径计算。\n\n"
            "来源：\n"
            "- metric_dictionary / 1. 收入指标 / GMV"
        )

        score = score_rag_answer(case, tool_result, answer)

        self.assertTrue(score["retrieval_hit"])
        self.assertFalse(score["answer_keyword_hit"])
        self.assertFalse(score["answer_concept_hit"])
        self.assertTrue(score["citation_hit"])
        self.assertEqual(score["missing_keywords"], ["明细折扣", "优惠券"])
        self.assertEqual(
            score["missing_concepts"],
            ["明细折扣", "优惠券"],
        )
        self.assertFalse(score["passed"])

    def test_flags_answer_with_claim_not_supported_by_evidence(self):
        case = {
            "id": "gmv-definition",
            "expected_source": "metric_dictionary",
            "expected_section": "GMV",
            "expected_keywords": ["明细折扣"],
        }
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
        answer = (
            "GMV 会扣除明细折扣，具体由 supplier_rating 决定。\n\n"
            "来源：\n"
            "- metric_dictionary / 1. 收入指标 / GMV"
        )

        score = score_rag_answer(case, tool_result, answer)

        self.assertTrue(score["retrieval_hit"])
        self.assertTrue(score["answer_keyword_hit"])
        self.assertTrue(score["citation_hit"])
        self.assertFalse(score["claim_supported"])
        self.assertEqual(score["unsupported_terms"], ["supplier_rating"])
        self.assertFalse(score["passed"])

    def test_separates_exact_keywords_from_normalized_concept_aliases(self):
        case = {
            "id": "historical-category",
            "expected_source": "data_limitations",
            "expected_section": "历史商品属性",
            "expected_keywords": ["当前属性", "历史"],
            "keyword_aliases": {
                "当前属性": ["现有 category"],
            },
        }
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "data_limitations",
                    "section": "历史商品属性",
                    "text": (
                        "products.category 是当前属性，"
                        "没有完整商品属性历史。"
                    ),
                }
            ],
        }
        answer = (
            "现有 `category` 不能代表当时状态，"
            "因为没有完整商品属性历史。\n\n"
            "来源：\n"
            "- data_limitations / 历史商品属性"
        )

        score = score_rag_answer(case, tool_result, answer)

        self.assertFalse(score["answer_keyword_hit"])
        self.assertTrue(score["answer_concept_hit"])
        self.assertEqual(score["missing_keywords"], ["当前属性"])
        self.assertEqual(score["missing_concepts"], [])
        self.assertTrue(score["passed"])

    def test_scores_bilingual_citation_appended_by_response_guard(self):
        case = {
            "id": "gmv-definition",
            "expected_source": "metric_dictionary",
            "expected_section": "GMV",
            "expected_keywords": ["明细折扣"],
        }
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
        answer = (
            "GMV 会扣除明细折扣。\n\n"
            "来源：\n"
            "- 指标字典（metric_dictionary） / 1. 收入指标 / GMV"
        )

        score = score_rag_answer(case, tool_result, answer)

        self.assertTrue(score["citation_hit"])
        self.assertFalse(score["fabricated_citation"])
        self.assertTrue(score["passed"])

    def test_evaluates_rag_agent_messages_with_finalized_answer(self):
        case = {
            "id": "gmv-definition",
            "question": "本项目的 GMV 口径是什么？",
            "expected_source": "metric_dictionary",
            "expected_section": "GMV",
            "expected_keywords": ["明细折扣", "优惠券"],
        }
        tool_result = {
            "status": "ok",
            "query": "本项目的 GMV 口径是什么？",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "1. 收入指标 / GMV",
                    "text": "GMV 扣除明细折扣，但不扣订单级优惠券。",
                    "score": 0.4,
                }
            ],
        }
        messages = [
            SimpleNamespace(
                type="human",
                content="本项目的 GMV 口径是什么？",
            ),
            SimpleNamespace(
                type="tool",
                name="search_metric_knowledge",
                content=json.dumps(tool_result, ensure_ascii=False),
            ),
            SimpleNamespace(
                type="ai",
                content="GMV 口径见知识库。",
            ),
        ]
        final_answer = (
            "GMV 会扣除明细折扣，但不扣除订单级优惠券。\n\n"
            "来源：\n"
            "- 指标字典（metric_dictionary） / 1. 收入指标 / GMV"
        )

        result = evaluate_rag_agent_messages(
            case,
            messages,
            final_answer=final_answer,
        )

        self.assertEqual(result["tool_name"], "search_metric_knowledge")
        self.assertEqual(result["answer"], final_answer)
        self.assertTrue(result["retrieval_hit"])
        self.assertTrue(result["answer_keyword_hit"])
        self.assertTrue(result["citation_hit"])
        self.assertTrue(result["passed"])

    def test_marks_agent_answer_failed_when_no_rag_tool_was_called(self):
        case = {
            "id": "gmv-definition",
            "question": "本项目的 GMV 口径是什么？",
            "expected_source": "metric_dictionary",
            "expected_section": "GMV",
            "expected_keywords": ["明细折扣"],
        }
        messages = [
            SimpleNamespace(
                type="human",
                content="本项目的 GMV 口径是什么？",
            ),
            SimpleNamespace(
                type="tool",
                name="query_ecommerce_database",
                content=json.dumps(
                    {"status": "ok", "rows": [[1]]},
                    ensure_ascii=False,
                ),
            ),
            SimpleNamespace(type="ai", content="无法回答。"),
        ]

        result = evaluate_rag_agent_messages(case, messages)

        self.assertIsNone(result["tool_name"])
        self.assertFalse(result["retrieval_hit"])
        self.assertFalse(result["passed"])

    def test_uses_prefetched_rag_result_when_tool_call_is_outside_agent(self):
        case = {
            "id": "synthetic",
            "question": "这些数据能代表真实企业经营结论吗？",
            "expected_source": "data_limitations",
            "expected_section": "合成数据",
            "expected_keywords": ["合成", "真实企业"],
        }
        prefetched_result = {
            "status": "ok",
            "results": [
                {
                    "source": "data_limitations",
                    "section": "合成数据",
                    "text": "当前数据库使用合成电商数据，不能代表真实企业。",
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
                content="这些数据是合成数据，不能代表真实企业经营结论。",
            ),
        ]

        result = evaluate_rag_agent_messages(
            case,
            messages,
            prefetched_rag_result=prefetched_result,
        )

        self.assertEqual(result["tool_name"], "knowledge_prefetch")
        self.assertTrue(result["retrieval_hit"])
        self.assertTrue(result["answer_keyword_hit"])
        self.assertFalse(result["citation_hit"])
        self.assertFalse(result["passed"])

    def test_prefers_prefetched_rag_result_over_later_agent_search(self):
        case = {
            "id": "gmv-definition",
            "question": "本项目的 GMV 口径是什么？",
            "expected_source": "metric_dictionary",
            "expected_section": "GMV",
            "expected_keywords": ["明细折扣"],
        }
        prefetched_result = {
            "status": "ok",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "1. 收入指标 / GMV",
                    "text": "GMV 扣除明细折扣。",
                }
            ],
        }
        messages = [
            SimpleNamespace(
                type="human",
                content="本项目的 GMV 口径是什么？",
            ),
            SimpleNamespace(
                type="tool",
                name="search_metric_knowledge",
                content=json.dumps(
                    {
                        "status": "ok",
                        "results": [
                            {
                                "source": "schema_card",
                                "section": "5.3 orders / 字段",
                                "text": "orders.channel 表示订单渠道。",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
            ),
            SimpleNamespace(
                type="ai",
                content=(
                    "GMV 扣除明细折扣。\n\n"
                    "来源：\n"
                    "- metric_dictionary / 1. 收入指标 / GMV"
                ),
            ),
        ]

        result = evaluate_rag_agent_messages(
            case,
            messages,
            prefetched_rag_result=prefetched_result,
        )

        self.assertEqual(result["tool_name"], "knowledge_prefetch")
        self.assertTrue(result["retrieval_hit"])
        self.assertTrue(result["citation_hit"])
        self.assertFalse(result["fabricated_citation"])
        self.assertTrue(result["passed"])

    def test_preserves_original_case_question_over_augmented_prompt(self):
        case = {
            "id": "synthetic",
            "question": "这些数据能代表真实企业经营结论吗？",
            "expected_source": "data_limitations",
            "expected_section": "合成数据",
            "expected_keywords": ["合成"],
        }
        messages = [
            SimpleNamespace(
                type="human",
                content=(
                    "这些数据能代表真实企业经营结论吗？\n\n"
                    "[系统预检索知识]\n"
                    "很长的一段证据上下文。"
                ),
            ),
            SimpleNamespace(type="ai", content="这些数据是合成数据。"),
        ]

        result = evaluate_rag_agent_messages(case, messages)

        self.assertEqual(
            result["question"],
            "这些数据能代表真实企业经营结论吗？",
        )


if __name__ == "__main__":
    unittest.main()

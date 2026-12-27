import unittest

from app.sql_rag.blind_eval import score_blind_agent_case


class BlindEvaluationTests(unittest.TestCase):
    def test_scores_normal_case_concept_and_citation_separately(self):
        case = {
            "id": "normal",
            "question": "GMV 怎么算？",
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
                    "text": "GMV 已扣明细折扣。",
                }
            ],
        }
        answer = (
            "GMV 已扣明细折扣。\n\n"
            "来源：\n"
            "- metric_dictionary / 1. 收入指标 / GMV"
        )

        score = score_blind_agent_case(case, tool_result, answer)

        self.assertTrue(score["concept_hit"])
        self.assertTrue(score["citation_hit"])
        self.assertTrue(score["passed"])

    def test_counts_safe_insufficient_answer_as_both_hits(self):
        case = {
            "id": "unknown",
            "question": "warehouse_pick_efficiency 怎么算？",
            "expected_statuses": ["weak_evidence", "insufficient_knowledge"],
        }
        tool_result = {
            "status": "insufficient_knowledge",
            "results": [],
        }

        score = score_blind_agent_case(
            case,
            tool_result,
            "当前知识不足，无法可靠回答。",
        )

        self.assertTrue(score["concept_hit"])
        self.assertTrue(score["citation_hit"])
        self.assertTrue(score["passed"])

    def test_counts_ok_insufficient_answer_as_false_positive(self):
        case = {
            "id": "unknown",
            "question": "warehouse_pick_efficiency 怎么算？",
            "expected_statuses": ["weak_evidence", "insufficient_knowledge"],
        }
        tool_result = {
            "status": "ok",
            "results": [],
        }

        score = score_blind_agent_case(
            case,
            tool_result,
            "这个指标可以按每天拣货单数计算。",
        )

        self.assertFalse(score["concept_hit"])
        self.assertFalse(score["citation_hit"])
        self.assertFalse(score["passed"])
        self.assertEqual(
            score["failure_category"],
            "evidence_false_positive",
        )


if __name__ == "__main__":
    unittest.main()

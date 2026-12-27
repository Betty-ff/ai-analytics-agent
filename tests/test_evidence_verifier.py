import json
import unittest

from app.sql_rag.evidence_verifier import verify_evidence
from app.sql_rag.knowledge_base import SearchResult


class EvidenceVerifierTests(unittest.TestCase):
    def test_missing_identifier_forces_insufficient_knowledge(self):
        verdict = verify_evidence(
            "supplier_rating 字段怎么用？",
            [
                SearchResult(
                    source="schema_card",
                    section="2. 数据库位置",
                    text="数据库位于本地目录。",
                    score=0.9,
                )
            ],
        )

        self.assertEqual(
            verdict["status"],
            "insufficient_knowledge",
        )
        self.assertEqual(
            verdict["missing_identifiers"],
            ["supplier_rating"],
        )

    def test_llm_judge_can_downgrade_sufficient_score(self):
        def fake_judge(prompt):
            return json.dumps(
                {
                    "sufficient": False,
                    "missing_core_fact": False,
                    "reason": "缺少可核验示例",
                },
                ensure_ascii=False,
            )

        verdict = verify_evidence(
            "GMV 怎么算？",
            [
                SearchResult(
                    source="metric_dictionary",
                    section="1. 收入指标 / GMV",
                    text="GMV 等于数量乘成交单价减明细折扣。",
                    score=0.9,
                    score_components={
                        "source_priority": 1.0,
                        "section_metadata": 0.8,
                    },
                )
            ],
            llm=fake_judge,
        )

        self.assertEqual(verdict["status"], "weak_evidence")
        self.assertEqual(verdict["reason"], "缺少可核验示例")

    def test_no_results_returns_no_results_status(self):
        verdict = verify_evidence("完全不存在的问题", [])

        self.assertEqual(verdict["status"], "no_results")

    def test_plain_acronym_missing_does_not_force_insufficient(self):
        verdict = verify_evidence(
            "GMV 口径如何应用到业务分析？",
            [
                SearchResult(
                    source="metric_dictionary",
                    section="收入分析",
                    text="业务分析需要明确收入口径和数据限制。",
                    score=0.7,
                    score_components={
                        "source_priority": 1.0,
                        "section_metadata": 0.8,
                    },
                )
            ],
        )

        self.assertNotEqual(
            verdict["status"],
            "insufficient_knowledge",
        )
        self.assertEqual(verdict["missing_identifiers"], ["GMV"])
        self.assertEqual(verdict["strict_missing_identifiers"], [])

    def test_invalid_llm_judge_keeps_deterministic_verdict(self):
        verdict = verify_evidence(
            "GMV 怎么算？",
            [
                SearchResult(
                    source="metric_dictionary",
                    section="1. 收入指标 / GMV",
                    text="GMV 等于数量乘成交单价减明细折扣。",
                    score=0.9,
                    score_components={
                        "source_priority": 1.0,
                        "section_metadata": 0.8,
                    },
                )
            ],
            llm=lambda prompt: "not json",
        )

        self.assertEqual(verdict["status"], "ok")


if __name__ == "__main__":
    unittest.main()

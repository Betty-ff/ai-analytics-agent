import json
import unittest

from sql_rag.knowledge_base import build_knowledge_base
from sql_rag.rag_tool import create_knowledge_search_tool


class RAGToolTests(unittest.TestCase):
    def setUp(self):
        document = """# 指标

## GMV

GMV 等于商品数量乘成交单价，再减明细折扣。

## 复购率

复购率等于复购客户数除以已购买客户数。
"""
        self.knowledge_base = build_knowledge_base(
            {"metric_dictionary": document}
        )

    def test_tool_has_expected_name_and_question_argument(self):
        tool = create_knowledge_search_tool(self.knowledge_base)

        self.assertEqual(tool.name, "search_metric_knowledge")
        self.assertEqual(set(tool.args), {"question"})
        self.assertIn("来源", tool.description)

    def test_returns_results_with_source_and_section(self):
        tool = create_knowledge_search_tool(self.knowledge_base)

        payload = json.loads(tool.invoke({"question": "GMV 怎么算"}))

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["results"][0]["source"], "metric_dictionary")
        self.assertIn("GMV", payload["results"][0]["section"])
        self.assertIn("明细折扣", payload["results"][0]["text"])

    def test_returns_no_results_status_for_unmatched_query(self):
        tool = create_knowledge_search_tool(self.knowledge_base)

        payload = json.loads(
            tool.invoke({"question": "完全不存在的业务概念 xyzabc"})
        )

        self.assertEqual(payload["status"], "no_results")
        self.assertEqual(payload["results"], [])


if __name__ == "__main__":
    unittest.main()


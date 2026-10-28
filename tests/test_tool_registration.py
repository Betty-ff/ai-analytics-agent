import unittest


class ToolRegistrationTests(unittest.TestCase):
    def test_query_ecommerce_database_is_registered_for_agent(self):
        from tools import ALL_TOOLS

        tool_names = [tool.name for tool in ALL_TOOLS]

        self.assertIn("query_ecommerce_database", tool_names)
        self.assertIn("search_metric_knowledge", tool_names)
        self.assertEqual(len(tool_names), len(set(tool_names)))


if __name__ == "__main__":
    unittest.main()

import unittest
from types import SimpleNamespace

from app.sql_rag.ollama_model import (
    OllamaModelError,
    create_ollama_model_callable,
)


class FakeLLM:
    def __init__(self, response):
        self.response = response
        self.prompt = None

    def invoke(self, prompt):
        self.prompt = prompt
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class OllamaModelAdapterTests(unittest.TestCase):
    def test_returns_stripped_plain_text_response(self):
        llm = FakeLLM("  SELECT 1 AS ok;  ")
        model = create_ollama_model_callable(llm=llm)

        result = model("Return one SQL statement")

        self.assertEqual(result, "SELECT 1 AS ok;")
        self.assertEqual(llm.prompt, "Return one SQL statement")

    def test_extracts_text_from_message_content(self):
        llm = FakeLLM(SimpleNamespace(content="  SELECT order_id FROM orders; \n"))
        model = create_ollama_model_callable(llm=llm)

        result = model("Return one SQL statement")

        self.assertEqual(result, "SELECT order_id FROM orders;")

    def test_extracts_text_from_structured_content_blocks(self):
        llm = FakeLLM(
            SimpleNamespace(
                content=[
                    {"type": "text", "text": "SELECT status"},
                    {"type": "text", "text": "FROM orders;"},
                ]
            )
        )
        model = create_ollama_model_callable(llm=llm)

        result = model("Return one SQL statement")

        self.assertEqual(result, "SELECT status\nFROM orders;")

    def test_rejects_empty_prompt(self):
        model = create_ollama_model_callable(llm=FakeLLM("SELECT 1;"))

        with self.assertRaisesRegex(OllamaModelError, "Prompt"):
            model("   ")

    def test_rejects_empty_model_response(self):
        model = create_ollama_model_callable(
            llm=FakeLLM(SimpleNamespace(content="   "))
        )

        with self.assertRaisesRegex(OllamaModelError, "空"):
            model("Return one SQL statement")

    def test_wraps_model_invocation_error(self):
        model = create_ollama_model_callable(
            llm=FakeLLM(RuntimeError("connection refused"))
        )

        with self.assertRaisesRegex(OllamaModelError, "调用失败"):
            model("Return one SQL statement")


if __name__ == "__main__":
    unittest.main()

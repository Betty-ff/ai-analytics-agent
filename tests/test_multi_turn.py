import unittest

from app.core.agent import (
    MAX_HISTORY_CHARS,
    MAX_HISTORY_TURNS,
    _prepare_history,
    _truncate_with_tail,
)


class PrepareHistoryTests(unittest.TestCase):
    def test_empty_history_returns_empty(self):
        self.assertEqual(_prepare_history(None), [])
        self.assertEqual(_prepare_history([]), [])

    def test_strips_base64_images(self):
        history = [
            {"role": "user", "content": "诊断退货"},
            {"role": "assistant", "content": "报告\n\n![图](data:image/png;base64,AAAA)\n\n结论"},
        ]
        prepared = _prepare_history(history)
        self.assertEqual(prepared[1]["role"], "assistant")
        self.assertNotIn("data:image", prepared[1]["content"])
        self.assertIn("结论", prepared[1]["content"])

    def test_truncates_long_content(self):
        history = [{"role": "assistant", "content": "x" * (MAX_HISTORY_CHARS + 100)}]
        prepared = _prepare_history(history)
        # 截断后长度约等于上限（+ 省略标记的少量余量），不应无限保留原文
        self.assertLessEqual(len(prepared[0]["content"]), MAX_HISTORY_CHARS + 30)

    def test_keeps_only_recent_turns(self):
        history = []
        for i in range(10):
            history.append({"role": "user", "content": f"q{i}"})
            history.append({"role": "assistant", "content": f"a{i}"})
        prepared = _prepare_history(history)
        # 只保留最近 MAX_HISTORY_TURNS 轮 = 2 * MAX_HISTORY_TURNS 条
        self.assertEqual(len(prepared), MAX_HISTORY_TURNS * 2)
        # 10 轮 q0..q9，保留最近 4 轮 = q6..q9
        self.assertEqual(prepared[0]["content"], f"q{10 - MAX_HISTORY_TURNS}")

    def test_filters_non_user_assistant_messages(self):
        history = [
            {"role": "user", "content": "hi"},
            {"role": "system", "content": "不应该保留"},
            {"role": "assistant", "content": "hello"},
        ]
        prepared = _prepare_history(history)
        roles = [m["role"] for m in prepared]
        self.assertEqual(roles, ["user", "assistant"])

    def test_handles_object_messages(self):
        class M:
            def __init__(self, role, content):
                self.role = role
                self.content = content

        history = [M("user", "q"), M("assistant", "a")]
        prepared = _prepare_history(history)
        self.assertEqual(
            prepared,
            [{"role": "user", "content": "q"},
             {"role": "assistant", "content": "a"}],
        )


class TruncateWithTailTests(unittest.TestCase):
    def test_short_content_unchanged(self):
        content = "短内容"
        self.assertEqual(_truncate_with_tail(content, 100), content)

    def test_long_content_keeps_head_and_tail(self):
        content = "开头概览" + "中" * 3000 + "结尾结论：Pet 品类退货率最高"
        out = _truncate_with_tail(content, 500)
        # 首部保留
        self.assertIn("开头概览", out)
        # 尾部结论保留（截前 N 字符会丢，这是本次优化的核心）
        self.assertIn("结尾结论：Pet 品类退货率最高", out)
        # 有省略标记
        self.assertIn("（中间内容省略）", out)
        # 总长不超 max_chars + 省略标记
        self.assertLessEqual(len(out), 500 + 30)

    def test_history_truncation_preserves_tail_conclusion(self):
        # 诊断报告结论在尾部，历史截断后追问「结论是什么」仍需看到结论
        report = "## 一、概览\n" + "x" * 3000 + "\n## 五、建议：无明显异常品类"
        history = [
            {"role": "user", "content": "诊断退货"},
            {"role": "assistant", "content": report},
        ]
        prepared = _prepare_history(history)
        self.assertIn("无明显异常品类", prepared[1]["content"])


if __name__ == "__main__":
    unittest.main()

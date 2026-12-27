import unittest

from app.sql_rag.knowledge_base import split_markdown_document
from app.sql_rag.section_catalog import (
    build_section_catalog,
    score_section_metadata,
)


class SectionCatalogTests(unittest.TestCase):
    def test_catalog_extracts_structured_metadata_from_knowledge(self):
        text = """## 5.2 products

products.unit_price 是当前标价，不能代替 order_items.unit_price。
products.cost 是当前成本，不是历史成交时成本。
"""
        entries = build_section_catalog(
            {"schema_card": text},
            chunks=split_markdown_document(text, "schema_card"),
        )

        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertIn("products", entry.tables)
        self.assertIn("products.unit_price", entry.fields)
        self.assertIn("order_items.unit_price", entry.fields)
        self.assertIn("当前", entry.time_attributes)
        self.assertIn("不能", entry.limitation_types)

    def test_catalog_metadata_scores_knowledge_concepts(self):
        text = """## 历史成本

products.cost 是当前成本，不是成交时成本快照。
"""
        entry = build_section_catalog(
            {"data_limitations": text},
            chunks=split_markdown_document(text, "data_limitations"),
        )[0]

        self.assertGreater(
            score_section_metadata("历史成本快照", entry),
            0.5,
        )

    def test_catalog_uses_table_aliases_as_structured_metadata(self):
        text = """## 5.2 products

products.unit_price 是当前标价。
"""
        entry = build_section_catalog(
            {"schema_card": text},
            chunks=split_markdown_document(text, "schema_card"),
        )[0]

        self.assertGreater(
            score_section_metadata("商品表里的 unit_price 是什么？", entry),
            score_section_metadata("订单明细里的 unit_price 是什么？", entry),
        )

    def test_catalog_uses_business_term_aliases(self):
        text = """## 退款金额

退款金额 = SUM(returns.refund_amount)。
"""
        entry = build_section_catalog(
            {"metric_dictionary": text},
            chunks=split_markdown_document(text, "metric_dictionary"),
        )[0]

        self.assertGreater(
            score_section_metadata("退款总额的指标口径是什么？", entry),
            0.5,
        )


if __name__ == "__main__":
    unittest.main()

import os
import tempfile
import unittest
from unittest.mock import patch

import config
from core import dataset_state


class DatasetStateTests(unittest.TestCase):
    def setUp(self):
        self._snapshot = config.get_dataset_snapshot()

    def tearDown(self):
        config.restore_dataset_snapshot(self._snapshot)

    def test_default_dir_prefers_generated_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "预处理结果.csv"), "w", encoding="utf-8") as f:
                f.write("order_id\n1\n")
            with patch.object(config, "DEFAULT_ARTIFACTS_DIR", tmp):
                self.assertEqual(config._resolve_default_data_dir(), tmp)

    def test_default_dir_falls_back_to_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(config, "DEFAULT_ARTIFACTS_DIR", tmp):
                self.assertEqual(
                    config._resolve_default_data_dir(),
                    config.BASELINE_DATA_DIR,
                )

    def test_default_label_degrades_when_artifacts_missing(self):
        with patch.object(config, "_DEFAULT_DATA_DIR", config.BASELINE_DATA_DIR):
            self.assertIn("34,500", config.get_dataset_label())

    def test_artifacts_dir_follows_upload_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            config.set_dynamic_data_dir(tmp)
            config.set_wide_data_source(
                os.path.join(tmp, "current_wide.db"),
                os.path.join(tmp, "wide_metrics.json"),
            )
            self.assertEqual(config.get_data_mode(), "uploaded")
            self.assertEqual(config.get_artifacts_dir(), tmp)
            self.assertEqual(config.get_dataset_label(), "上传数据集")

    def test_snapshot_restore_returns_to_builtin(self):
        with tempfile.TemporaryDirectory() as tmp:
            config.set_dynamic_data_dir(tmp)
            config.set_wide_data_source(
                os.path.join(tmp, "current_wide.db"),
                os.path.join(tmp, "wide_metrics.json"),
            )
            config.restore_dataset_snapshot(self._snapshot)
            self.assertEqual(config.get_data_mode(), "builtin")
            self.assertEqual(config.get_artifacts_dir(), self._snapshot["default_dir"])
            self.assertEqual(config.get_active_db_path(), config.ECOMMERCE_DB_PATH)

    def test_dataset_state_reset_restores_builtin(self):
        with tempfile.TemporaryDirectory() as tmp:
            config.set_dynamic_data_dir(tmp)
            config.set_wide_data_source(
                os.path.join(tmp, "current_wide.db"),
                os.path.join(tmp, "wide_metrics.json"),
            )
            dataset_state.reset_to_builtin()
            self.assertEqual(config.get_data_mode(), "builtin")
            self.assertFalse(config.is_using_dynamic())
            self.assertEqual(config.get_active_db_path(), config.ECOMMERCE_DB_PATH)


if __name__ == "__main__":
    unittest.main()

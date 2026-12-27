import os
import tempfile
import unittest
from unittest.mock import patch

from app import config
from app.core import dataset_state


class DatasetStateTests(unittest.TestCase):
    def setUp(self):
        self._snapshot = config.get_dataset_snapshot()

    def tearDown(self):
        config.restore_dataset_snapshot(self._snapshot)

    def test_default_dir_points_to_seeds_default_artifacts(self):
        self.assertTrue(
            os.path.normpath(config.DEFAULT_ARTIFACTS_DIR).endswith(
                os.path.normpath(os.path.join("seeds", "default_artifacts"))
            )
        )
        self.assertEqual(config._resolve_default_data_dir(), config.DEFAULT_ARTIFACTS_DIR)

    def test_default_label_degrades_when_artifacts_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(config, "DEFAULT_ARTIFACTS_DIR", tmp):
                self.assertIn("未生成", config.get_dataset_label())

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

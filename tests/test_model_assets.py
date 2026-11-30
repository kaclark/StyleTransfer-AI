"""Exercise model caching and failed downloads without external network access."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError

import model_assets


class ModelAssetsTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.dumps({
            "modelTopology": {"node": [{"name": "test"}]},
            "weightsManifest": [{"paths": ["weights.bin"], "weights": [
                {"name": "test", "shape": [2], "dtype": "float32"},
            ]}],
        }).encode()

    def test_download_cache_and_repair_truncated_weight(self):
        def download(path):
            return self.manifest if path.endswith("model.json") else b"12345678"

        with tempfile.TemporaryDirectory() as directory, patch.object(model_assets, "download", side_effect=download) as fetch:
            model_assets.prepare_models(directory)
            self.assertEqual(fetch.call_count, 4)
            fetch.reset_mock()
            model_assets.prepare_models(directory)
            fetch.assert_not_called()
            (Path(directory) / model_assets.MODEL_NAMES[0] / "weights.bin").write_bytes(b"bad")
            model_assets.prepare_models(directory)
            fetch.assert_called_once_with(f"{model_assets.MODEL_NAMES[0]}/weights.bin")

    def test_failed_download_does_not_publish_manifest(self):
        def download(path):
            if path.endswith("model.json"):
                return self.manifest
            raise RuntimeError("network offline")

        with tempfile.TemporaryDirectory() as directory, patch.object(model_assets, "download", side_effect=download):
            with self.assertRaisesRegex(RuntimeError, "network offline"):
                model_assets.prepare_models(directory)
            self.assertFalse((Path(directory) / model_assets.MODEL_NAMES[0] / "model.json").exists())

    def test_rejects_truncated_weights(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(model_assets, "download", side_effect=lambda path: self.manifest if path.endswith("model.json") else b"bad"):
            with self.assertRaisesRegex(RuntimeError, "Incomplete model weights"):
                model_assets.prepare_models(directory)
            self.assertFalse((Path(directory) / model_assets.MODEL_NAMES[0] / "model.json").exists())

    def test_weight_paths_stay_in_model_directory(self):
        for path in ("../outside", "/absolute", "folder/../../outside"):
            with self.assertRaises(ValueError):
                model_assets.shard_path(Path("models/test"), path)

    def test_tries_alternate_host(self):
        with patch.object(model_assets, "urlopen", side_effect=URLError("offline")) as fetch:
            with self.assertRaisesRegex(RuntimeError, "Model download failed") as raised:
                model_assets.download("example/model.json")
            self.assertEqual(fetch.call_count, 2)
            for origin in model_assets.MODEL_ORIGINS:
                self.assertIn(origin, str(raised.exception))


if __name__ == "__main__":
    unittest.main()

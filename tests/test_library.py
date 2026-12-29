"""隔离的目录和合成权重，禁止测试连接外部服务或加载用户模型。"""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scribe import model
from scribe.document import Problem


class Library(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for name, value in (("HOME", self.root/"data"), ("CUSTOM", None), ("MODEL", self.root/"missing")):
            mocked = patch.object(model, name, value)
            mocked.start()
            self.addCleanup(mocked.stop)
        self.name = "Qwen3-ASR-0.6B-Q8_0.gguf"
        self.url = "https://huggingface.co/example/repo/blob/main/" + self.name
        self.body = b"GGUF synthetic data"
        self.sha = hashlib.sha256(self.body).hexdigest()
        self.revision = "a" * 40
        self.meta = dict(sha=self.revision, siblings=[
            dict(rfilename=self.name, lfs=dict(sha256=self.sha, size=len(self.body)))])

    def test_import_by_structure(self):
        for key in model.MODELS:
            folder = self.root/key
            folder.mkdir()
            with self.assertRaises(Problem):
                model.local_model(folder)
            for name in model.expected(key):
                file = folder/name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(b"sample")
            self.assertEqual(model.local_model(folder), key)
        (self.root/"sense"/self.name).write_bytes(b"mixed")
        with self.assertRaises(Problem):
            model.local_model(self.root/"sense")
        self.assertFalse(model.settings())

    def test_private_or_unknown_link_never_fetched(self):
        cases = ["http://huggingface.co/example/repo/blob/main/" + self.name,
                 self.url.replace(".co/", ".co.invalid/"), self.url.replace("example/repo", "test/.."),
                 self.url.replace(".co/", ".co@localhost/"), self.url + "?token=x",
                 self.url.replace(self.name, "runner.exe"), "file:///test", "https://127.0.0.1/x"]
        with patch("scribe.network.read_small") as fetch:
            for url in cases:
                with self.subTest(url=url), self.assertRaises(Problem):
                    model.resolve_weight(url)
            fetch.assert_not_called()
        for key in model.MODELS[:-1]:
            self.assertEqual(model.catalog_link(model.CAT[key]["files"][0]["url"]), key)
        self.assertIsNone(model.catalog_link(model.CAT["cu"]["files"][0]["url"]))

    def resolve(self):
        with patch("scribe.network.read_small", return_value=json.dumps(self.meta).encode()):
            result = model.resolve_weight(self.url)
        self.assertEqual(result["key"], "g06")
        source = result["source"]
        self.assertIn("/resolve/" + self.revision + "/", source["url"])
        return source

    def test_metadata_does_not_control_extraction(self):
        source = self.resolve()
        with self.assertRaises(Problem):
            model.checked_source("g17", source)
        with self.assertRaises(Problem):
            model.checked_source("g06", dict(source, size=4_000_000_001))
        source.update(target="../other", extract={"foo":"bar"})
        item = model.checked_source("g06", source)
        self.assertEqual(item["target"], self.name)
        self.assertNotIn("extract", item)
        with patch("scribe.network.read_small", return_value=b"{}"), self.assertRaises(Problem):
            model.resolve_weight(self.url)

    def test_verified_install_and_removal(self):
        source = self.resolve()
        old = self.root/"existing"
        old.mkdir()
        (old/self.name).write_bytes(b"previous")
        model.activate("g06", old, None, external=True)
        with patch("scribe.network.fetch") as fetch:
            response = fetch.return_value.__enter__.return_value
            response.iter_content.return_value = [b"X"*len(self.body)]
            with tempfile.TemporaryDirectory() as tmp, self.assertRaises(Problem):
                model.install("g06", Path(tmp), lambda _: None, source=source)
            self.assertEqual(model.locations()["g06"], str(old))
            response.iter_content.return_value = [self.body]
            with tempfile.TemporaryDirectory(dir=self.root) as tmp:
                stage = model.install("g06", Path(tmp), lambda _: None, source=source)
                model.activate("g06", stage, self.root, source=source)
        current = model.locations()["g06"]
        self.assertEqual(model.download_source(current), source)
        self.assertEqual(model.settings()["previous"]["g06"], str(old))
        weight = Path(current)/self.name
        weight.write_bytes(b"modified")
        with self.assertRaises(Problem):
            model.remove("g06", current)
        self.assertTrue(weight.exists())
        weight.write_bytes(self.body)
        model.remove("g06", current)
        self.assertFalse(weight.exists())
        self.assertIsNone(model.download_source(current))
        self.assertEqual((old/self.name).read_bytes(), b"previous")

    def test_cuda_wheel_follows_interpreter(self):
        self.assertIn(model.ORT, model.COMPONENTS)
        wheel = model.CAT[model.ORT]["files"][0]
        self.assertIn("cp" + model.ORT[3:] + "-win_amd64", wheel["url"])
        self.assertTrue(any(name.endswith(".pyd") for name in wheel["extract"]))

"""仅用临时目录验证默认路径、升级和隔离。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scribe import app, model


class Storage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.root = root / "中文 路径"
        self.home = self.root / "data"
        self.old = root / "old"
        self.old.mkdir()
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("VIDEOSCRIBE_DATA_DIR", None)
        os.environ.pop("VIDEOSCRIBE_MODEL", None)
        for target, value in (("model.HOME", self.home), ("model.LEGACY_HOME", self.old),
                              ("model.MODEL", self.home/"models"/model.MODEL.name),
                              ("model.CUSTOM", None), ("app.HOME", self.home),
                              ("app.PREF", self.home/"folder.txt")):
            p = patch("scribe." + target, value)
            p.start()
            self.addCleanup(p.stop)

    def test_source_and_portable(self):
        self.assertEqual(model.data_directory(self.root), self.home)
        self.root.mkdir()
        (self.root/"VideoScribe.exe").touch()
        self.assertEqual(model.data_directory(self.root/"app"), self.home)
        model.initialize_data()
        self.assertEqual(app.initial_folder(), self.home/"文稿")
        self.assertFalse(list(self.home.iterdir()))

    def test_import_once_preserves_old_data(self):
        archive = self.old/"用户指定"
        archive.mkdir()
        (archive/"原稿.md").write_text("原稿", encoding="utf8")
        (self.old/"folder.txt").write_text(str(archive), encoding="utf8")
        old_model = self.old/"models"/model.MODEL.name
        old_model.mkdir(parents=True)
        old = dict(ui={"size":15}, paths={"sense":str(archive)}, managed={str(archive):"sense"},
                   defaults=dict(storage=str(self.old/"models"), temp=str(self.old/"work"),
                                 components=str(archive), device="cpu"))
        src = self.old/"settings.json"
        src.write_text(json.dumps(old), encoding="utf8")
        before = src.read_bytes()
        model.initialize_data()
        self.assertEqual(app.initial_folder(), archive)
        self.assertEqual(model.locations(), {"q06":str(old_model), "sense":str(archive)})
        self.assertNotIn("managed", model.settings())
        self.assertEqual(model.settings()["defaults"], dict(components=str(archive), device="cpu"))
        self.assertEqual(model.settings()["ui"]["size"], 15)
        model.change(ui={"size":17})
        model.initialize_data()
        self.assertEqual(model.settings()["ui"]["size"], 17)
        self.assertEqual(src.read_bytes(), before)
        self.assertEqual((archive/"原稿.md").read_text("utf8"), "原稿")

    def test_isolated_process_and_job(self):
        (self.old/"VideoScribe").mkdir()
        (self.old/"VideoScribe"/"settings.json").write_text('{"ui":{"size":9}}', encoding="utf8")
        env = dict(os.environ, VIDEOSCRIBE_DATA_DIR=str(self.home), LOCALAPPDATA=str(self.old))
        script = """
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch
from scribe import app, jobs, model
from scribe.document import Video, parse_link
model.initialize_data()
assert not model.settings()
cfg = model.defaults()
for key, sub in [('storage','models'), ('components','components'), ('temp','work')]:
    assert Path(cfg[key]) == model.HOME/sub
model.change(defaults=cfg)
assert not {'storage','components','temp'}.intersection(model.settings()['defaults'])
job = jobs.Job(1, 'https://youtu.be/AbCde_1x-02', app.initial_folder(), {})
def collect(task, job, update):
    assert Path(task['work']).parent == model.HOME/'work'
    return dict(info=asdict(Video(parse_link(job.url),'标题','作者')), paragraphs=['样例'])
with patch('scribe.jobs.invoke', collect):
    jobs.execute(job)
assert job.stage == '已完成', job.error
assert job.path.parent == model.HOME/'文稿'
assert not list((model.HOME/'work').iterdir())
"""
        subprocess.run([sys.executable, "-E", "-s", "-B", "-X", "utf8", "-c", script],
                       env=env, check=True, timeout=30)
        self.assertEqual(len(list((self.home/"文稿").glob("*.md"))), 1)
        self.assertEqual(len(list((self.old/"VideoScribe").iterdir())), 1)

"""交互回归。使用自建链接和文稿，不访问网络、模型或操作系统剪贴板。"""
import tempfile
import gc
import time
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from scribe.app import App, make_job
from scribe.document import ModelNeeded, Problem, Video, parse_link, read_export, save
from scribe.intake import describe, inspect_input
from scribe.jobs import execute
from scribe.reader import Reader


URL = "https://youtu.be/AbCde_1x-02?t=8"
BILI = "https://www.bilibili.com/video/BV1234567890"


class Intake(unittest.TestCase):
    def test_open_only_selected_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            info = Video(parse_link(URL), "标题 & [讲解]", "Li_Ming")
            body = ["## 原文", "![图](file:x) 不加载资源。", r"**测试** A_B <div> C:\test &amp;"]
            path = save(Path(tmp), info, body)
            before = path.read_bytes()
            video, text, doc = read_export(path)
            self.assertEqual(text, "\n\n".join(body))
            self.assertEqual((video.title, video.author), (info.title, info.author))
            self.assertEqual(doc.encode(), before)
            self.assertEqual(path.read_bytes(), before)
            other = path.with_name("其他.md")
            other.write_text("# 其他文章", encoding="utf-8")
            with self.assertRaises(Problem):
                read_export(other)

    def test_share_and_repeated(self):
        entries = inspect_input(f"\n【某视频】哔哩哔哩 https://b23.tv/abc7。\n{URL}\n"
                                f"https://youtube.com/watch?v=AbCde_1x-02\n{BILI}?p=2\n{BILI}\nwrong")
        self.assertEqual(entries[0].raw, "https://b23.tv/abc7")
        self.assertEqual(entries[2].repeated, 3)
        self.assertFalse(entries[4].repeated)
        self.assertIn("第 7 行", describe(entries))
        self.assertIn("识别到 4 条", describe(entries))
        self.assertIn("P2", entries[3].title)
        self.assertIn("P1", describe(entries))

    def test_ambiguous_and_unsafe(self):
        for text in (URL + " " + BILI, "https://bad.invalid/?next=" + URL,
                     "https://user:pwd@youtu.be/AbCde_1x-02", "file:///tmp/media", "纯文本"):
            self.assertTrue(inspect_input(text)[0].error)
        self.assertFalse(inspect_input(" \n  \n"))

    def test_model_missing(self):
        with tempfile.TemporaryDirectory() as tmp, patch("scribe.jobs.HOME", Path(tmp)), \
                patch("scribe.jobs.invoke", side_effect=ModelNeeded("本地模型未安装")):
            job = make_job(inspect_input(URL)[0], Path(tmp), {})
            execute(job)
            self.assertEqual(job.stage, "需要模型")
            self.assertTrue(job.done)
            self.assertFalse(job.path)
            self.assertFalse(list(Path(tmp).rglob("*.md")))


class Desktop(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"当前环境无法初始化 Tk，{exc}")
        self.root.withdraw()
        self.addCleanup(self.cleanup_root)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        for name, value in [("scribe.app.initial_folder", lambda: self.folder),
                            ("scribe.model.HOME",self.folder), ("scribe.model.CUSTOM",None),
                            ("scribe.jobs.HOME", self.folder), ("scribe.model.MODEL", self.folder/"missing"),
                            ("scribe.app.CUSTOM", None), ("scribe.center.CUSTOM", None)]:
            p = patch(name, value)
            p.start()
            self.addCleanup(p.stop)
        self.app = App(self.root)
        self.addCleanup(self.stop)

    def cleanup_root(self):
        self.root.destroy()
        self.app=None
        self.root=None
        gc.collect()

    def stop(self):
        for token in self.root.tk.call("after","info"):
            self.root.after_cancel(token)
        for job in self.app.jobs.values():
            job.cancel.set()
        self.app.scheduler.pending.put(None)
        self.app.scheduler.thread.join(timeout=3)
        self.app.scheduler.installer.join(timeout=3)

    def wait_jobs(self):
        deadline = time.monotonic() + 4
        while any(not j.done or (j.started and not j.ended) for j in self.app.jobs.values()):
            if time.monotonic() > deadline:
                self.fail("本地任务未完成")
            time.sleep(.02)
        self.root.update()

    @patch("scribe.jobs.invoke")
    def test_read_and_clear(self, invoke):
        invoke.return_value = {"info": asdict(Video(parse_link(URL), "访谈", "嘉宾")),
                               "paragraphs": ["这是第一个 API。", "第二个 API。"]}
        a = self.app
        a.input.insert("end", f"分享标题 {URL}\n错误\n{URL}")
        a.submit()
        self.wait_jobs()
        self.assertEqual([j.stage for j in a.jobs.values()], ["已完成", "失败", "已跳过"])
        invoke.assert_called_once()
        job = a.jobs["1"]
        a.select(job.uid)
        a.refresh()
        self.assertIn("阅读文稿", a.visible_actions[1])
        reader = Reader(self.root, job)
        reader.win.withdraw()
        reader.search.insert(0, "api")
        reader.find()
        first = reader.match
        self.assertIsNotNone(first)
        reader.find()
        self.assertNotEqual(first, reader.match)
        reader.find(True)
        self.assertEqual(first, reader.match)
        with patch("scribe.reader.copy_text") as copier:
            reader.copy()
            self.assertEqual(copier.call_args.args[1], job.body)
            reader.copy(True)
            self.assertEqual(copier.call_args.args[1], job.path.read_text(encoding="utf-8"))
        reader.win.destroy()
        a.clear_done()
        self.assertTrue(job.path.is_file())
        self.assertEqual(list(a.jobs), ["2"])

    @patch("scribe.jobs.invoke")
    def test_continue_after_install(self, invoke):
        invoke.side_effect = [ModelNeeded("安装后继续"),
                              {"info": asdict(Video(parse_link(URL))), "paragraphs": ["本地测试"]}]
        a = self.app
        a.input.insert("end", URL)
        a.submit()
        self.wait_jobs()
        self.assertEqual(a.jobs["1"].stage, "需要模型")
        with patch("scribe.assets.manage") as install, patch("scribe.app.messagebox.askokcancel", return_value=True):
            a.model_action()
            self.wait_jobs()
            install.assert_called_once()
        with patch("scribe.app.ready", return_value=True):
            a.poll()
            self.wait_jobs()
        self.assertEqual(a.jobs["1"].stage, "已完成")
        self.assertEqual(invoke.call_count, 2)

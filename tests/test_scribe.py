"""纯离线回归用例，平台与语音引擎均不联网。"""
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from scribe.captions import Cue, paragraphs, parse, unusable
from scribe.document import Cancelled, Problem, Video, parse_link, render, save, units
from scribe.jobs import Job, execute
from scribe.sources import Track, candidates
from scribe.worker import collect

YT = "https://youtu.be/AbCde_1x-02?t=37"
BILI = "https://www.bilibili.com/video/BV1234567890"
INFO = Video(parse_link(YT), "本地录制", "自建样例", "20261201", ("访谈",), 6)


class Files(unittest.TestCase):
    def test_rolling_speech(self):
        text = """WEBVTT

00:00.000 --> 00:02.000 align:start
<v 小李>现在是 12:30，不是 3:2

00:01.800 --> 00:03.000 align:start
不是 3:2，<00:02.000><c>用 Python 3。</c>

00:03.000 --> 00:04.000
对。

00:04.100 --> 00:05.000
对。

00:07.000 --> 00:08.000
<v 主持人>好。"""
        ps = paragraphs(parse(text, "vtt"))
        self.assertEqual(ps, ["小李：现在是 12:30，不是 3:2，用 Python 3。对。对。", "主持人：好。"])
        self.assertNotIn("-->", render(INFO, ps))

    def test_formats(self):
        self.assertEqual(paragraphs(parse("1\n00:00:00,000 --> 00:00:02,700\n<i>上海</i>", "srt")), ["上海"])
        obj = {"events": [{"tStartMs": 0, "dDurationMs": 2000, "segs": [{"utf8": "GPU 4 GB"}]}]}
        self.assertEqual(paragraphs(parse(json.dumps(obj), "json3")), ["GPU 4 GB"])
        self.assertTrue(unusable(parse('{"body":[{"from":0,"to":1,"content":"[Music]"}]}', "json")))
        self.assertFalse(unusable([Cue(0, 2, "短介绍。")], 100))
        self.assertTrue(unusable([Cue(i, i+1, "回声") for i in range(20)]))

    def test_format_and_injection(self):
        doc = render(Video(parse_link(YT), "## 标题\n\n![x](foo)", date="20260230"),
                     ["## 假标题", "<img src=x>", "![远程](https://invalid.example)"])
        self.assertEqual([x for x in doc.splitlines() if x.startswith("## ")], ["## 基本信息", "## 完整文字稿"])
        self.assertIn("作者：未提供  \n", doc)
        self.assertIn("发布日期：未提供  \n", doc)
        self.assertIn("原始链接：https://www.youtube.com/watch?v=AbCde_1x-02  \n", doc)
        self.assertNotIn("![", doc)
        self.assertNotIn("<img", doc)
        with self.assertRaises(Problem):
            render(INFO, [" "])

    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "中文目录"
            video = Video(parse_link(BILI + "?p=3"), "../" + "专名" * 300, "CON", "20240229")
            first = save(folder, video, ["第一份"])
            original = first.read_bytes()
            with ThreadPoolExecutor(max_workers=4) as pool:
                files = list(pool.map(lambda n: save(folder, video, [str(n)]), range(5)))
            self.assertEqual(len(set(files)), 5)
            self.assertEqual(first.read_bytes(), original)
            self.assertIn(video.title, first.read_text(encoding="utf-8"))
            self.assertTrue(any("2024-02-29" in f.name for f in files))
            for f in folder.iterdir():
                self.assertTrue(f.name.startswith("_CON"))
                self.assertIn("P3", f.name)
                self.assertLessEqual(units(f), 248)
                self.assertEqual(f.suffix, ".md")
            with self.assertRaises(Cancelled):
                save(folder, INFO, ["取消"], lambda: (_ for _ in ()).throw(Cancelled()))
            self.assertEqual(len(list(folder.iterdir())), 6)


class Tasks(unittest.TestCase):
    def test_urls(self):
        self.assertEqual(parse_link(YT).key, parse_link("https://youtube.com/shorts/AbCde_1x-02?list=a").key)
        self.assertEqual(parse_link(BILI + "?p=2&t=3&auth=a").url, BILI + "?p=2")
        self.assertNotEqual(parse_link(BILI).key, parse_link(BILI + "?p=2").key)
        self.assertEqual(parse_link("https://b23.tv/somekey?tracking=x").url, "https://b23.tv/somekey")
        for url in ("file:///C:/test", "https://youtube.com/playlist?list=x", BILI + "?p=0",
                    "https://abc@youtu.be/AbCde_1x-02", "https://youtu.be.invalid/AbCde_1x-02"):
            with self.assertRaises(Problem):
                parse_link(url)

    def test_tracks(self):
        manual = Track("zh-Hans", False, "vtt", "https://example.invalid")
        auto = Track("zh-orig", True, "json3", "https://example.invalid")
        trans = Track("zh", True, "vtt", "https://example.invalid/?tlang=zh")
        en = Track("en", False, "vtt", "https://example.invalid")
        self.assertEqual(candidates([auto, en, manual, trans], "zh"), [manual, auto])
        self.assertEqual(candidates([en, auto, trans], ""), [auto])
        self.assertFalse(candidates([en, manual], ""))

    @patch("scribe.worker.send")
    @patch("scribe.network.read_small")
    @patch("scribe.speech.recognize")
    @patch("scribe.sources.source_for")
    def test_paths(self, factory, asr, read, emit):
        source = factory.return_value
        source.metadata.return_value = INFO
        asr.return_value = ["模型返回正文"]
        track = Track("zh", False, "json", "https://example.invalid")
        for tracks, force, body, count in [
                ([track], False, '[{"from":0,"to":6,"content":"文字"}]', 0),
                ([], False, "[]", 1), ([track], False, "[]", 2), ([track], True, "[]", 3)]:
            source.tracks.return_value = tracks
            read.return_value = '{"body":' + body + '}'
            collect(dict(url=YT, seen=[], force=force, language=""), Path("."))
            self.assertEqual(asr.call_count, count)
            self.assertEqual(emit.call_args.kwargs["info"]["author"], INFO.author)
            self.assertEqual(emit.call_args.kwargs["info"]["link"]["video"], INFO.link.video)
        source.audio.assert_not_called()
        source.tracks.side_effect = Problem("需要登录")
        with self.assertRaises(Problem):
            collect(dict(url=YT, seen=[], force=False, language=""), Path("."))
        self.assertEqual(asr.call_count, 3)

    def test_batch(self):
        with tempfile.TemporaryDirectory() as tmp, patch("scribe.jobs.HOME", Path(tmp)), patch("scribe.jobs.invoke") as run:
            from dataclasses import asdict
            batch = {}
            out = Path(tmp) / "归档"
            jobs = [Job(i, url, out, batch) for i, url in enumerate([YT, "invalid", BILI, YT, BILI+"?p=2", BILI+"?p=3"], 1)]
            jobs[4].cancel.set()
            result = dict(info=asdict(INFO), paragraphs=["内容"])
            run.side_effect = [result, Problem("需要登录"), result, result]
            for j in jobs:
                execute(j)
            self.assertEqual([j.stage for j in jobs], ["已完成", "失败", "失败", "已跳过", "已取消", "已完成"])
            execute(jobs[2])
            self.assertEqual(jobs[2].stage, "已完成")
            self.assertEqual(len(list(out.iterdir())), 3)
            self.assertFalse(list((Path(tmp) / "work").iterdir()))

    def test_segments_and_interruption(self):
        from scribe.speech import transcribe, RATE
        import numpy as np
        block = np.full(RATE * 2, .1)
        data = [(0, RATE * 2, 0, block), (RATE, RATE * 3, RATE, block)]
        with tempfile.TemporaryDirectory() as tmp, patch("scribe.speech.chunks", return_value=data):
            path = Path(tmp) / "test.pcm"
            path.write_bytes(b"\0" * RATE * 6)
            seq = iter(["今天学习普通话", "普通话和英语。"])
            self.assertEqual(transcribe(path, lambda _: next(seq), lambda _: None), ["今天学习普通话和英语。"])
            seq = iter(["仅第一段"])
            with self.assertRaises(Problem):
                transcribe(path, lambda _: next(seq), lambda _: None)


if __name__ == "__main__":
    unittest.main()

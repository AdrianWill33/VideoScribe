"""离线验证启动入口、采集依赖和 YouTube 字幕路径。"""
import io
import json
import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scribe import center, worker
from scribe.document import parse_link, read_export
from scribe.jobs import Job, execute


class Runtime(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "仅 Windows 桌面入口")
    def test_direct_launch_redirects_before_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            script = root / "start.pyw"
            script.write_bytes(Path("start.pyw").read_bytes())
            bundled = root / ".lab/rc1-runtime"
            bundled.mkdir(parents=True)
            for name in ("python.exe", "pythonw.exe"):
                (bundled / name).touch()
            with patch.object(sys, "executable", str(root/".venv/Scripts/pythonw.exe")), \
                    patch.dict(os.environ, {"TCL_LIBRARY":"invalid", "TK_LIBRARY":"invalid"}), \
                    patch("subprocess.Popen") as launch, patch("scribe.app.main") as main:
                with self.assertRaises(SystemExit):
                    runpy.run_path(str(script))
                main.assert_not_called()
                launch.assert_called_once()
                self.assertEqual(launch.call_args.args[0][0], str(bundled/"pythonw.exe"))
                self.assertEqual(launch.call_args.args[0][-1], str(script))
                self.assertNotIn("TK_LIBRARY", launch.call_args.kwargs["env"])

    def test_dependency_message(self):
        for module, name in (("requests","requests"), ("yt_dlp","yt-dlp"), ("private_name","运行组件")):
            error = ModuleNotFoundError("private detail", name=module)
            with patch.object(worker, "TOKEN", ""), patch.object(worker, "process", side_effect=error), \
                    patch("sys.stdin", io.StringIO('{"work":".","token":"example"}')), \
                    patch("sys.stdout", new_callable=io.StringIO) as result:
                worker.main()
            event = json.loads(result.getvalue())
            self.assertEqual(event["token"], "example")
            self.assertIn(name, event["error"])
            self.assertNotIn("private", event["error"])
        with patch("scribe.center.find_spec", side_effect=lambda k: None if k=="yt_dlp" else True):
            self.assertIn("yt-dlp", center.runtime_status())

    def test_youtube_caption_with_real_imports(self):
        from yt_dlp import YoutubeDL
        url = "https://youtu.be/AbCde_1x-02"
        link = parse_link(url)
        meta = dict(id=link.video, title="自建讲座", uploader="讲者", language="zh", duration=6,
                    subtitles={"zh":[dict(ext="vtt",url="https://www.youtube.com/example")]})
        caption = "WEBVTT\n\n00:00:00.000 --> 00:00:06.000\n这是 API 示例。"

        def collect(task, job, update):
            events = []
            with patch("scribe.worker.send", side_effect=lambda **event: events.append(event)):
                worker.collect(task, Path(task["work"]))
            for event in events[:-1]:
                update(event)
            return events[-1]

        with tempfile.TemporaryDirectory() as tmp, patch("scribe.jobs.invoke", collect), \
                patch.object(YoutubeDL, "extract_info", return_value=meta) as extract, \
                patch("scribe.network.read_small", return_value=caption), \
                patch("scribe.sources.download_audio") as audio, patch("scribe.speech.recognize") as speech:
            root = Path(tmp)
            job = Job(1, url, root/"文稿", {}, config={"temp":str(root/"临时")})
            execute(job)
            self.assertEqual(job.stage, "已完成", job.error)
            video, body, _ = read_export(job.path)
            self.assertEqual((video.title, video.author, video.link.key), ("自建讲座", "讲者", link.key))
            self.assertEqual(body, "这是 API 示例。")
            extract.assert_called_once_with(link.url, download=False, ie_key="Youtube")
            audio.assert_not_called()
            speech.assert_not_called()

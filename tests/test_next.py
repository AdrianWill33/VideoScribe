import json
from pathlib import Path
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from dataclasses import asdict
import numpy as np
from scribe.document import Pending, Problem, ModelNeeded, Video,parse_link,read_export
from scribe.jobs import execute, Job, process_audio
from scribe.devices import DeviceFailure
from scribe.model import unpack,remove,activate,settings
from scribe.sources import Track
from scribe.selection import choose
from scribe.speech import transcribe,RATE
from scribe.worker import collect
import test_experience as experience
from test_experience import URL,BILI


class Next(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.raw=self.root/"clip.pcm"

    def job(self,url=URL,n=1,batch=None):
        return Job(n,url,self.root,batch if batch is not None else {},config={"temp":str(self.root/"work")})

    def test_overlap_once(self):
        self.raw.write_bytes(b"\1\0"*(3*RATE))
        samples=np.ones(2*RATE)
        with patch("scribe.speech.chunks",return_value=[(0,2*RATE,0,samples),(RATE,3*RATE,RATE,samples)]):
            reply=iter(["请注意风险","注意风险注意风险再决定"])
            result=transcribe(self.raw,lambda _:next(reply),lambda s:None)
            self.assertEqual(result,["请注意风险注意风险再决定"])

    def test_soft_tail_and_control(self):
        self.raw.write_bytes(b"\x01\0"*RATE*2)
        for s in ["不","最后是九","language","对。对。不是 3.5%，是 0.35%。","小李：现在是 12:30，比例是 3:2，PyTorch 版本没变。"]:
            self.assertEqual(transcribe(self.raw,lambda _:s,lambda s:None),[s])
        for s in ("<|zh|>","<asr_text>","","这是循环"*9):
            with self.assertRaises(Problem):transcribe(self.raw,lambda _:s,lambda s:None)

    def test_hour_ranges(self):
        with self.raw.open("wb") as f:
            f.write(b"\1\0")
            f.seek(3601*RATE*2)
            f.write(b"\1\0")
        rec=[]
        text=iter(["第一句。","最后一个数字七。"])
        result=transcribe(self.raw,lambda _:next(text),lambda s:None,events=lambda **e:rec.append(e["coverage"]))
        self.assertEqual(len(result),2)
        self.assertEqual(rec[0]["owned"],0)
        self.assertEqual(rec[-1]["end"],3601*RATE+1)
        self.assertTrue(all(l["end"]==r["owned"] for l,r in zip(rec,rec[1:])))

    def test_retry_local(self):
        self.raw.write_bytes(b"\1\0"*(RATE*4))
        replies=iter(["","第一句。","第二句。"])
        self.assertEqual(transcribe(self.raw,lambda _:next(replies),lambda s:None),["第一句。第二句。"])

    @patch("scribe.network.read_small")
    def test_compare_tracks(self,read):
        from types import SimpleNamespace
        source=SimpleNamespace(domains=(),headers={})
        video=Video(parse_link(URL),duration=5400,language="zh")
        def build(stop):
            return json.dumps({"body":[{"content":f"句子{n}。","from":n,"to":n+15} for n in range(0,stop,15)]})
        tracks=[Track("zh",False,"json","a"),Track("zh",True,"json","b")]
        read.side_effect=[build(1800),build(5400)]
        result,why=choose({},video,source,tracks,lambda **e:None)
        self.assertIn("5385","".join(result))
        self.assertIn("空档",why)
        read.side_effect=[build(1800)]
        with self.assertRaises(Pending) as stopped:
            choose({},video,source,tracks[:1],lambda **e:None)
        self.assertEqual(stopped.exception.stage,"覆盖存疑")
        self.assertIn("30:00",str(stopped.exception))
        self.assertFalse(stopped.exception.options)
        video.language=""
        with self.assertRaises(Pending):
            choose({},video,source,tracks+[Track("en",False,"json","c")],lambda **e:None)

    @patch("scribe.worker.send")
    @patch("scribe.speech.recognize")
    @patch("scribe.network.read_small")
    @patch("scribe.sources.source_for")
    def test_suspect_caption_stops_before_audio_or_commit(self, factory, read, asr, emit):
        source = factory.return_value
        source.metadata.return_value = Video(parse_link(URL), duration=5400, language="zh")
        source.tracks.return_value = [Track("zh", False, "json", "a"), Track("en", False, "json", "b")]
        read.return_value = self.track_data(0, 1800)
        with self.assertRaises(Pending) as pending:
            collect(dict(url=URL, seen=[], force=False, language=""), self.root)
        self.assertEqual(pending.exception.stage, "覆盖存疑")
        self.assertEqual(read.call_count, 1)
        asr.assert_not_called()
        source.audio.assert_not_called()
        self.assertFalse(any("paragraphs" in call.kwargs for call in emit.call_args_list))

    @staticmethod
    def track_data(start, stop, label="原文"):
        return json.dumps({"body": [
            {"content": f"{label}{i}。", "from": i, "to": i + 15}
            for i in range(start, stop, 15)
        ]})

    @patch("scribe.network.read_small")
    def test_ordinary_outro_stays_readable(self, read):
        from types import SimpleNamespace
        video = Video(parse_link(URL), duration=600, language="zh")
        read.return_value = self.track_data(0, 480)
        body, why = choose({}, video, SimpleNamespace(domains=(), headers={}),
                           [Track("zh", False, "json", "a")], lambda **e: None)
        self.assertIn("465", "".join(body))
        self.assertIn("未核对音频", why)

    @patch("scribe.network.read_small")
    def test_late_track_cannot_erase_prior_contradiction(self, read):
        from types import SimpleNamespace
        video = Video(parse_link(URL), duration=600, language="zh")
        tracks = [Track("zh", False, "json", "a"), Track("zh-Hans", False, "json", "b"),
                  Track("zh", True, "json", "c")]
        # 第二轨有其他两轨缺失的开头，第一轨有第二轨缺失的结尾。
        read.side_effect = [self.track_data(240, 600), self.track_data(0, 450), self.track_data(120, 600)]
        with self.assertRaises(Pending) as pending:
            choose({}, video, SimpleNamespace(domains=(), headers={}), tracks, lambda **e: None)
        self.assertEqual(pending.exception.stage, "覆盖存疑")
        self.assertEqual(read.call_count, 3)

    @patch("scribe.network.read_small")
    def test_explicit_track_checks_missing_tail_but_never_switches_silently(self, read):
        from types import SimpleNamespace
        video = Video(parse_link(URL), duration=5400, language="zh")
        tracks = [Track("zh", False, "json", "a"), Track("zh", True, "json", "b")]
        read.side_effect = [self.track_data(0, 4800), self.track_data(0, 5400)]
        with self.assertRaises(Pending) as pending:
            choose({"config": {"subtitle": tracks[0].label}}, video,
                   SimpleNamespace(domains=(), headers={}), tracks, lambda **e: None)
        self.assertEqual(pending.exception.options, {"subtitle": [tracks[1].label]})
        self.assertEqual(read.call_count, 2)

    @patch("scribe.sources.source_for")
    def test_changed_source(self,factory):
        factory.return_value.metadata.return_value=Video(parse_link(BILI+"?p=2"))
        with patch("scribe.worker.send"),self.assertRaises(Problem):
            collect(dict(url=BILI,seen=[],identity=parse_link(BILI).key),self.root)
        factory.return_value.tracks.assert_not_called()

    @patch("scribe.jobs.invoke")
    def test_resave(self,run):
        j=self.job()
        run.return_value=dict(info=asdict(Video(parse_link(URL))),paragraphs=["原文。"])
        with patch("scribe.jobs.save",side_effect=PermissionError):
            execute(j)
        self.assertEqual(j.stage,"保存失败，结果暂存")
        j.saving=True
        j.folder=self.root/"换 位置"
        execute(j)
        self.assertEqual(read_export(j.path)[1],"原文。")
        self.assertEqual(run.call_count,1)

    @patch("scribe.jobs.invoke")
    def test_cancel_late(self,run):
        j=self.job()
        def late(*args):
            j.cancel.set()
            return dict(info=asdict(Video(parse_link(URL))),paragraphs=["不允许保存"])
        run.side_effect=late
        execute(j)
        self.assertEqual(j.stage,"已取消")
        self.assertFalse(list(self.root.rglob("*.md")))

    @patch("scribe.jobs.invoke")
    def test_fallback(self,run):
        plan=dict(key="g17",device="vulkan:test",automatic=True,path="same",cpu_runtime="vk")
        j=self.job()
        run.side_effect=[DeviceFailure("显存不足"),dict(paragraphs=["完成"],metrics={"confirmed":True})]
        self.assertEqual(process_audio(j,"same",plan,lambda e:None),["完成"])
        self.assertEqual(run.call_args.args[0]["plan"]["device"],"cpu")
        self.assertEqual(run.call_args.args[0]["plan"]["path"],"same")
        self.assertEqual(run.call_count,2)
        run.reset_mock()
        run.side_effect=DeviceFailure("显存不足")
        with self.assertRaises(DeviceFailure):process_audio(j,"same",dict(plan,automatic=False),lambda e:None)
        self.assertEqual(run.call_count,1)
        run.side_effect=Problem("未知异常")
        with self.assertRaises(Problem):process_audio(j,"same",plan,lambda e:None)
        self.assertEqual(run.call_count,2)

    @patch("scribe.jobs.invoke")
    def test_seven(self,run):
        batch={}
        urls=[URL,"https://youtube.com/watch?v=AbCde_1x-02",BILI,BILI+"?p=2",URL+" "+BILI,
              "https://youtu.be/0123456789a","https://youtu.be/0123456789b"]
        jobs=[self.job(u,i,batch) for i,u in enumerate(urls,1)]
        jobs[-1].cancel.set()
        def draft(url):return dict(info=asdict(Video(parse_link(url),multipart=True)),paragraphs=["样例。"])
        run.side_effect=[draft(URL),draft(BILI),ModelNeeded("待安装"),Problem("请登录"),draft(urls[3])]
        for j in jobs:execute(j)
        self.assertEqual([j.category for j in jobs],["已完成","已跳过","已完成","待处理","失败","失败","已取消"])
        self.assertEqual(len(list(self.root.glob("*.md"))),2)
        execute(jobs[3])
        self.assertEqual(read_export(jobs[3].path)[0].link.part,2)
        self.assertEqual(len(list(self.root.glob("*.md"))),3)

    def test_archive_and_unlink(self):
        with zipfile.ZipFile(self.raw,"w") as zip:zip.writestr("../escape","data")
        with self.assertRaises(Problem):unpack({"extract":{}},self.raw,self.root)
        with patch("scribe.model.HOME",self.root/"config"):
            activate("sense",self.root,None,True)
            remove("sense",str(self.root.resolve()))
            self.assertTrue(self.raw.exists())
            self.assertFalse(settings()["paths"])


class Interaction(unittest.TestCase):
    cleanup_root=experience.Desktop.cleanup_root
    setUp=experience.Desktop.setUp
    stop=experience.Desktop.stop
    wait_jobs=experience.Desktop.wait_jobs

    @patch("scribe.jobs.invoke")
    def test_hundred(self,run):
        def mock(task,j,update):
            return dict(info=asdict(Video(parse_link(j.url))),paragraphs=["样例 "+str(j.number)])
        run.side_effect=mock
        a=self.app
        a.force.set(True)
        a.input.insert("end","\n".join(f"https://youtu.be/{i:011d}" for i in range(100)))
        a.submit()
        self.assertFalse(a.force.get())
        a.select("40")
        self.wait_jobs()
        self.assertEqual(a.selected().uid,"40")
        self.assertEqual(sum(j.stage=="已完成" for j in a.jobs.values()),100)
        a.filter.set("失败")
        a.apply_filter()
        self.assertFalse(a.tree.get_children())
        a.filter.set("全部")
        a.apply_filter()
        a.select("100")
        with patch("scribe.app.copy_text") as copy:
            a.copy_body()
            self.assertEqual(copy.call_args.args[1],"样例 100")
        a.toggle_input()
        a.toggle_input()
        a.clear_done()
        self.assertEqual(len(a.jobs),0)



    @patch("webbrowser.open")
    def test_check_original_uses_resolved_part(self, browser):
        a = self.app
        link = parse_link(BILI + "?p=2")
        job = Job(1, "https://b23.tv/abc7", self.folder, {}, stage="覆盖存疑",
                  video=Video(link), error="有长空档")
        a.add(job)
        a.select(job.uid)
        a.refresh()
        self.assertIn("查看原页", a.visible_actions[1])
        a.buttons["查看原页"].invoke()
        browser.assert_called_once_with(link.url)
        self.assertEqual(job.category, "待处理")
        self.assertIsNone(job.path)

    def test_cancel_one_waiter(self):
        a=self.app
        for i in range(2):
            a.add(Job(i+1,URL,self.folder,{},stage="需要模型"))
        waiting=list(a.jobs.values())
        a.select("1")
        a.cancel()
        finished=Job(0,"",self.folder,{},install=True,stage="已完成",
                     config={"resume":[j.token for j in waiting]})
        a.add(finished)
        a.install_id=finished.uid
        with patch.object(a,"requeue") as resume:
            a.scheduler.changes.put(finished)
            a.poll()
            a.scheduler.changes.put(finished)
            a.poll()
            resume.assert_called_once_with(waiting[1])

    def test_options_and_tabs(self):
        import tkinter as tk
        from scribe.center import center,options
        errors=[]
        self.root.report_callback_exception=lambda *e:errors.append(e)
        center(self.app)
        options(self.app)
        for w in self.root.winfo_children():
            if isinstance(w,tk.Toplevel):w.withdraw()
        self.root.update()
        self.assertFalse(errors)

    def test_diagnostics_with_components(self):
        from scribe import center
        from unittest.mock import Mock
        from tkinter import Frame
        frame = Frame(self.root)
        actions = {}
        paths = {k: str(self.folder / k) for k in center.COMPONENTS}
        def capture(parent, text, action, *args, **kwargs):
            actions[text] = action
            return Mock()
        def sync(*, target, **kwargs):
            return Mock(start=target)
        with patch.object(center, "button", capture), patch.object(center, "nvidia", return_value=[]), \
             patch.object(center, "drivers", return_value=[]), patch.object(center, "locations", return_value=paths), \
             patch.object(center, "available", return_value=True), patch.object(center, "change") as change, \
             patch.object(center.threading, "Thread", sync), patch.object(center, "invoke", return_value={}) as run:
            center.diagnostics(self.app, frame, self.root)
            actions["重新检测设备与组件"]()
            change.assert_called_once_with(cards=[])
            self.assertEqual([call.args[0]["mode"] for call in run.call_args_list],
                             ["runtime" if k==center.ORT else "probe" for k in paths])

    def test_stale_event(self):
        a=self.app
        j=Job(1,URL,self.folder,{},stage="失败")
        a.add(j)
        retry=Job(1,URL,self.folder,{},stage="已取消")
        a.add(retry,j)
        j.stage="已完成"
        j.preview="旧进度"
        a.scheduler.changes.put(j)
        a.poll()
        self.assertEqual(a.jobs["1"].stage,"已取消")
        self.assertFalse(a.jobs["1"].preview)

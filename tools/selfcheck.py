"""发行包内置离线检查。无用户素材，无模型或联网请求。"""
import os
import subprocess
import sys
import tempfile
import tkinter as tk
from pathlib import Path

def check():
    with tempfile.TemporaryDirectory() as d:
        os.environ["LOCALAPPDATA"]=d
        os.environ["VIDEOSCRIBE_DATA_DIR"]=str(Path(d).resolve()/"data")
        os.environ.pop("VIDEOSCRIBE_MODEL",None)
        from scribe.app import App
        from scribe.document import save,read_export,parse_link,Video
        from scribe.captions import parse,paragraphs
        from scribe.jobs import invoke,Job
        from scribe import center
        from scribe.engines import sample
        import imageio_ffmpeg
        for module in ("yt_dlp","yt_dlp_ejs","sherpa_onnx","requests","numpy"):
            __import__(module)
        assert len(sample())>0
        node=Path(sys.prefix)/"Lib/site-packages/nodejs_wheel/node.exe"
        for run in ([str(node),"-v"],[imageio_ffmpeg.get_ffmpeg_exe(),"-version"]):
            subprocess.run(run,creationflags=subprocess.CREATE_NO_WINDOW,check=True,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        url="https://youtu.be/AbCde_1x-02"
        v=Video(parse_link(url),"一份文稿","自建")
        path=save(Path(d),v,paragraphs(parse('1\n00:00:00,000 --> 00:00:02,000\n第一句。','srt')))
        assert read_export(path)[1]=="第一句。"
        job=Job(1,url,Path(d),{})
        assert invoke(dict(work=d,url=url,seen=[v.link.key]),job,lambda e:None)["skipped"]
        root=tk.Tk()
        root.withdraw()
        errors=[]
        root.report_callback_exception=lambda *e:errors.append(e)
        app=App(root)
        center.center(app)
        center.options(app)
        app.example()
        for child in root.winfo_children():
            if isinstance(child,tk.Toplevel):child.withdraw()
        root.update()
        app.scheduler.pending.put(None)
        app.scheduler.thread.join(3)
        app.scheduler.installer.join(3)
        root.destroy()
        if errors:raise errors[0][1]

if __name__=="__main__":
    try:
        check()
    except Exception as exc:
        import traceback
        print(type(exc).__name__,traceback.extract_tb(exc.__traceback__)[-1].lineno,file=sys.stderr)
        raise SystemExit(1)

"""显式运行才会访问提供的网址，不写文稿，不允许取媒体正文。"""
import sys
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scribe.document import Problem, parse_link
from scribe.worker import collect
import yt_dlp

original = yt_dlp.YoutubeDL.urlopen
def request(self, req):
    global media
    url = getattr(req,'url',str(req))
    if "videoplayback" in urlsplit(url).path:
        media += 1
        raise Problem("意外媒体请求")
    return original(self,req)

for i,url in enumerate(sys.argv[1:],1):
    link=parse_link(url)
    media=0
    def event(**kw):
        if "info" in kw:
            info=kw["info"]
            print("metadata",bool(info["title"]),bool(info["author"]),info["link"]["part"],
                  "chars",sum(map(len,kw["paragraphs"])),flush=True)
        if "origin" in kw or "stage" in kw:
            print(kw.get("origin",kw.get("stage")),flush=True)
    print(i,link.platform,flush=True)
    with patch("scribe.worker.send",event),patch.object(yt_dlp.YoutubeDL,"urlopen",request), \
        patch("scribe.sources.download_audio",side_effect=AssertionError) as audio, \
        patch("scribe.speech.recognize",side_effect=AssertionError) as asr:
        try:
            collect(dict(url=url,seen=[],language="en",force=False,subtitles_only=True),None)
        except Problem as e:
            print(str(e),flush=True)
        except Exception as e:
            print(type(e).__name__,flush=True)
        print("audio",audio.call_count,"media",media,"asr",asr.call_count,flush=True)

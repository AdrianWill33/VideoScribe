"""授权实测，必须显式传入平台链接和已就绪的配置。文稿仅放入临时目录。"""
import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scribe.jobs import Job,execute
from scribe.document import read_export
from scribe.model import defaults

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--model",default="auto")
    parser.add_argument("--device",default="auto")
    parser.add_argument("--force",action="store_true")
    args=parser.parse_args()
    start=time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        j=Job(1,args.url,Path(tmp),{},force=args.force,config=dict(defaults(),model=args.model,device=args.device))
        prev=""
        def update():
            nonlocal prev
            s=j.stage.split("%")[0]
            if s!=prev:
                print(round(time.monotonic()-start,1),s,flush=True)
                prev=s
        execute(j,update)
        if not j.path:
            print(j.error,j.hint,flush=True)
            return 1
        video,text,doc=read_export(j.path)
        print(json.dumps(dict(correct=video.link.key==j.identity and video.author==j.author and video.title==j.title,
                 platform=video.link.platform,part=video.link.part,source=j.origin,duration=j.duration,
                 length=len(text),same_body=text==j.body,coverage=j.coverage,metrics=j.metrics,
                 files=len(list(Path(tmp).iterdir())),elapsed=round(time.monotonic()-start,2)),ensure_ascii=False))
        return 0

if __name__=="__main__":
    sys.exit(main())

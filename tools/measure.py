"""使用固定短样，进程内加载一次，再运行四遍。独立进程分别测量各设备。"""
import argparse
import json
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scribe.engines import run,sample
from scribe.devices import nvidia,probe

p=argparse.ArgumentParser()
p.add_argument("key")
p.add_argument("path")
p.add_argument("runtime",nargs="?",default="")
p.add_argument("--device",default="cpu")
p.add_argument("--list",action="store_true")
p.add_argument("--seconds",type=int,choices=(10,15,20),default=15)
args=p.parse_args()
if args.list:
    print(nvidia())
    if args.runtime and args.key.startswith("g"):
        print(probe(args.runtime))
else:
    from scribe.model import CAT
    CAT[args.key]["limit"]=args.seconds
    with tempfile.TemporaryDirectory() as work:
        path=Path(work)/"sample.pcm"
        path.write_bytes(sample())
        texts,metrics=run(vars(args),path,lambda **kw:None,4)
        print(json.dumps(dict(chars=sum(map(len,texts)),**metrics),ensure_ascii=False))

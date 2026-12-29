"""用随附合成语音测量实际解码，无平台访问、无归档。"""
import argparse
import json
import sys
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scribe.engines import open_model, sample
from scribe.devices import Meter
from scribe.model import HERE
import numpy as np

parser=argparse.ArgumentParser()
parser.add_argument("key")
parser.add_argument("path")
parser.add_argument("runtime",nargs="?",default="")
parser.add_argument("--device",default="cpu")
parser.add_argument("--terms",default="")
args=parser.parse_args()
t=time.monotonic()
decode,name,_=open_model(vars(args))
meter=Meter(args.device!="cpu")
meter.start()
print(args.key,name,round(time.monotonic()-t,2),flush=True)
for case in json.loads((HERE/"samples/cases.json").read_text("utf8")):
    data=np.frombuffer(sample(case["id"]),"<i2").astype("float32")/32768
    t=time.monotonic()
    result=decode(data)
    print(case["id"],round(time.monotonic()-t,2),result,flush=True)
print(meter.finish())

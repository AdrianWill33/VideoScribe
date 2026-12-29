"""独立诊断，显式提供 CUPTI DLL 路径。只统计本进程的并发内核活动记录。"""
import ctypes as c
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scribe.engines import open_model,sample
from scribe.devices import nvidia
import numpy as np

lib=c.WinDLL(str(Path(sys.argv[1]).resolve()))
buffers={}
count=0
ptr=c.c_void_p
size=c.c_size_t
@c.WINFUNCTYPE(None,c.POINTER(ptr),c.POINTER(size),c.POINTER(size))
def allocate(address,length,maximum):
    buffer=c.create_string_buffer(4*1024*1024)
    buffers[c.addressof(buffer)]=buffer
    address[0]=c.addressof(buffer)
    length[0]=len(buffer)
    maximum[0]=0

@c.WINFUNCTYPE(None,ptr,c.c_uint32,ptr,size,size)
def complete(context,stream,buffer,capacity,valid):
    global count
    record=ptr()
    while lib.cuptiActivityGetNextRecord(ptr(buffer),size(valid),c.byref(record))==0:
        if c.c_int.from_address(record.value).value==10:
            count+=1
    buffers.pop(buffer,None)

def check(status):
    if status:
        raise RuntimeError("CUPTI status "+str(status))

check(lib.cuptiActivityRegisterCallbacks(allocate,complete))
check(lib.cuptiActivityEnable(10))
dev=nvidia()[0]
decode,_,_=open_model(dict(key=sys.argv[2],device=dev["id"],path=sys.argv[3],runtime=sys.argv[4]))
check(lib.cuptiActivityFlushAll(1))
count=0
result=decode(np.frombuffer(sample(),dtype="<i2").astype("float32")/32768)
check(lib.cuptiActivityFlushAll(1))
check(lib.cuptiActivityDisable(10))
print(sys.argv[2],dev["name"],"kernels",count,"characters",len(result),flush=True)

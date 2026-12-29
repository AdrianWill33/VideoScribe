"""只在用户打开诊断或真正需要推理时探测。运行库仅加载到短命子进程。"""
import ctypes as c
import os
import subprocess
import sys
import threading
from pathlib import Path

from .document import Problem
from .model import component, stamp, available


class DeviceFailure(Problem):
    pass


def memory():
    if sys.platform != "win32":
        return None
    state = (c.c_ulonglong*8)()
    state[0] = c.sizeof(state)
    return state[2] if c.windll.kernel32.GlobalMemoryStatusEx(c.byref(state)) else None


def nvidia():
    try:
        exe = Path(os.environ["SystemRoot"])/"System32/nvidia-smi.exe"
        data = subprocess.check_output([str(exe),"--query-gpu=uuid,name,driver_version,memory.free,memory.total",
                                        "--format=csv,noheader,nounits"], text=True, timeout=8,
                                        creationflags=subprocess.CREATE_NO_WINDOW, stderr=subprocess.DEVNULL)
        devices = []
        for line in data.splitlines():
            uid, name, driver, free, total = [s.strip() for s in line.split(",")]
            devices.append(dict(id="cuda:"+uid.removeprefix("GPU-").lower(), name=name, driver=driver,
                                free=int(free)*1048576, total=int(total)*1048576, shared=False))
        return devices
    except (OSError, ValueError, subprocess.SubprocessError, KeyError):
        return []


def drivers():
    import winreg
    result = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}") as k:
            for n in range(winreg.QueryInfoKey(k)[0]):
                name = winreg.EnumKey(k,n)
                if not name.isdigit():
                    continue
                try:
                    with winreg.OpenKey(k,name) as board:
                        result.append(tuple(winreg.QueryValueEx(board,f)[0] for f in ("DriverDesc","DriverVersion")))
                except OSError:
                    continue
    except OSError:
        pass
    return sorted(result)


def signature():
    return str((sys.getwindowsversion().build, drivers(),[(d["id"],d["driver"]) for d in nvidia()]))


def confirmed(key, bench, paths):
    comp = component(key,bench["device"])
    base = component(key,"cpu")
    return (available(comp,paths) and (not base or available(base,paths)) and bench["model"]==stamp(key,paths)
            and bench.get("runtime")==stamp(comp,paths) and bench.get("driver")==signature())


_dll_dirs = []


def dlls(paths):
    for path in paths:
        if path.is_dir():
            _dll_dirs.append(os.add_dll_directory(str(path)))
            os.environ["PATH"] = str(path)+os.pathsep+os.environ["PATH"]


def ggml(folder):
    p = Path(folder).resolve()
    dlls([p])
    os.environ["TRANSCRIBE_LIBRARY"] = str(p/"transcribe.dll")
    sys.path.insert(0,str(p))
    import transcribe_cpp
    return transcribe_cpp


def gid(device):
    return device.kind+":"+str(device.device_uuid or device.device_id or device.description)


def probe(runtime):
    tc = ggml(runtime)
    return [dict(id=gid(d), name=d.description, driver="", total=d.memory_total,
                 free=d.memory_free, shared=d.device_type=="igpu" or "UHD Graphics" in d.description)
            for d in tc.backends() if d.kind in ("vulkan","cuda")]


class Value(c.Structure):
    _fields_ = [("status",c.c_uint32),("value",c.c_double)]


class Item(c.Structure):
    _fields_ = [("name",c.c_wchar_p),("value",Value)]


class Meter:
    """Windows PDH 按当前推理进程采集计算和显存，无法读取时保留未知。"""
    def __init__(self, gpu):
        self.gpu = gpu
        self.stop = threading.Event()
        self.data = {}

    def start(self):
        if self.gpu and sys.platform=="win32":
            self.thread = threading.Thread(target=self._sample,daemon=True)
            self.thread.start()

    def _sample(self):
        pdh = c.windll.pdh
        query = c.c_void_p()
        if pdh.PdhOpenQueryW(None,0,c.byref(query)):
            return
        try:
            counters = {}
            for key,name in [("compute",r"\GPU Engine(*)\Utilization Percentage"),
                             ("dedicated",r"\GPU Process Memory(*)\Dedicated Usage"),
                             ("shared",r"\GPU Process Memory(*)\Shared Usage")]:
                counter = c.c_void_p()
                if not pdh.PdhAddEnglishCounterW(query,name,0,c.byref(counter)):
                    counters[key]=counter
            while not self.stop.is_set():
                pdh.PdhCollectQueryData(query)
                for key,counter in counters.items():
                    size,count = c.c_uint(),c.c_uint()
                    get = pdh.PdhGetFormattedCounterArrayW
                    get(counter,512,c.byref(size),c.byref(count),None)
                    if not size.value or size.value>32*1024**2:
                        continue
                    buf=c.create_string_buffer(size.value)
                    if get(counter,512,c.byref(size),c.byref(count),buf):
                        continue
                    for item in (Item*count.value).from_buffer(buf):
                        tag = item.name or ""
                        if not tag.startswith(f"pid_{os.getpid()}_") or item.value.status not in (0,1):
                            continue
                        if key=="compute" and not any(t in tag.lower() for t in ("compute","3d","cuda","engtype_graphics")):
                            continue
                        self.data[key]=max(item.value.value,self.data.get(key,0))
                self.stop.wait(.18)
        except (AttributeError,OSError,ValueError):
            pass
        finally:
            pdh.PdhCloseQuery(query)

    def finish(self):
        self.stop.set()
        if hasattr(self,"thread"):
            self.thread.join(1)
        if sys.platform=="win32":
            buf = (c.c_size_t*12)()
            buf[0] = c.sizeof(buf)
            if c.windll.psapi.GetProcessMemoryInfo(c.c_void_p(-1), c.byref(buf),c.sizeof(buf)):
                self.data["rss"]=buf[1]
        return self.data

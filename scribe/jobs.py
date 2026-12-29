import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from .document import Cancelled, Link, ModelNeeded, Pending, Problem, Video, parse_link, render, save
from .model import HOME, PREFS, defaults
from .devices import DeviceFailure

WAITING = ("需要模型","覆盖存疑","需要选择","保存失败，结果暂存")
GPU_LOCK = threading.Lock()


@contextmanager
def inference(job):
    while not GPU_LOCK.acquire(timeout=.2):
        job.check()
    try:
        job.check()
        yield
    finally:
        GPU_LOCK.release()


@dataclass
class Job:
    number: int
    url: str
    folder: Path
    batch: dict
    force: bool = False
    language: str = ""
    install: bool = False
    title: str = ""
    invalid: bool = False
    uid: str = ""
    stage: str = "等待"
    origin: str = ""
    hint: str = ""
    error: str = ""
    path: Path = None
    author: str = ""
    duration: float = 0
    platform: str = ""
    video: Video = None
    body: str = ""
    started: float = 0
    ended: float = 0
    attempt: int = 1
    token: str = field(default_factory=lambda: uuid.uuid4().hex)
    config: dict = field(default_factory=defaults)
    identity: tuple = ()
    options: dict = field(default_factory=dict)
    preview: str = ""
    engine: str = ""
    requested: str = ""
    metrics: dict = field(default_factory=dict)
    fallback: str = ""
    coverage: dict = field(default_factory=dict)
    saving: bool = False
    active: bool = True
    duplicate: str = ""
    seen: dict = field(default_factory=dict)
    predecessors: list = field(default_factory=list)
    track: str = ""
    trial: list = field(default_factory=list)
    cancel: threading.Event = field(default_factory=threading.Event)

    def check(self):
        if self.cancel.is_set() or not self.active:
            raise Cancelled

    @property
    def done(self):
        return self.stage in ("已完成", "已取消", "失败", "已跳过", *WAITING)

    @property
    def category(self):
        return "待处理" if self.stage in WAITING else self.stage if self.done else "进行中"

    @property
    def elapsed(self):
        return int((self.ended or time.monotonic()) - self.started) if self.started else 0


def stop_process(p):
    if p.poll() is None:
        if os.name == "nt":
            try:
                subprocess.run([str(Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"),
                                "/PID", str(p.pid), "/T", "/F"], timeout=6, capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if p.poll() is None:
            p.kill()
    p.wait()


def invoke(task, job, update):
    task = dict(task, token=job.token)
    job.check()
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        exe = exe.with_name("python.exe")
    cmd = [str(exe), "-E", "-s", "-B", "-X", "utf8", "-m", "scribe.worker"]
    with subprocess.Popen(cmd, cwd=Path(__file__).resolve().parents[1],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as p:
        events = queue.Queue()

        def reader():
            try:
                for row in p.stdout:
                    events.put(json.loads(row))
            except (ValueError, OSError):
                pass
            finally:
                events.put(None)

        threading.Thread(target=reader, daemon=True).start()
        try:
            p.stdin.write((json.dumps(task) + "\n").encode("ascii"))
            p.stdin.close()
            while True:
                job.check()
                try:
                    event = events.get(timeout=.15)
                except queue.Empty:
                    continue
                if event is None:
                    raise Problem("处理进程意外退出，请检查内存和运行组件，关闭其他程序后重试。")
                if event.pop("token",None)!=job.token:
                    continue
                if "error" in event:
                    if event.get("code") == "pending":
                        raise Pending(event["stage"],event["error"],event["options"])
                    if event.get("code") == "device":
                        raise DeviceFailure(event["error"])
                    if event.get("code") == "model":
                        raise ModelNeeded(event["error"])
                    raise Problem(event["error"])
                if any(k in event for k in ("info","skipped","installed","metrics","cards")):
                    try:
                        code = p.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        raise Problem("处理进程无法正常退出，未写入文件。")
                    job.check()
                    if code:
                        raise Problem("处理进程异常退出，未写入文件。")
                    return event
                update(event)
        finally:
            stop_process(p)


def video_from(info):
    data = dict(info)
    data["link"] = Link(**data["link"])
    return Video(**data)


def process_audio(job,work,plan,update):
    with inference(job):
        task=dict(mode="infer",work=work,plan=plan)
        try:
            result=invoke(task,job,update)
        except DeviceFailure as error:
            job.check()
            if not plan["automatic"] or plan["device"]=="cpu":
                raise
            job.batch[("fallback",plan["key"],plan["device"])]=True
            job.fallback=f"{error} 使用同一份权重和音频从头重试 CPU。"
            update(dict(preview="",stage="切换到 CPU  0%",coverage={}))
            task["plan"]=dict(plan,device="cpu",runtime=plan["cpu_runtime"],automatic=False)
            result=invoke(task,job,update)
        job.check()
        if not result["metrics"].get("confirmed") and not plan["automatic"] and plan["device"]!="cpu":
            job.hint+=" · 请求 GPU，实际计算设备待确认"
        job.metrics=result["metrics"]
        return result["paragraphs"]


def commit(job,changed):
    job.check()
    job.stage="保存"
    changed()
    paragraphs=job.body.split("\n\n")
    render(job.video,paragraphs)
    try:
        job.path=save(job.folder,job.video,paragraphs,job.check)
    except (OSError,Problem) as exc:
        job.check()
        why = str(exc) if isinstance(exc,Problem) else ("磁盘空间不足" if exc.errno==28 else "目录不可写或文件被占用")
        raise Pending("保存失败，结果暂存",why+"。换目录即可保存，关闭窗口将丢失本次结果。")
    job.stage="已完成"


def execute(job, changed=lambda: None):
    def update(event):
        job.check()
        if "key" in event:
            identity=tuple(event["key"])
            if job.identity and job.identity!=identity:
                raise Problem("来源已改变，请重新提交。")
            job.identity=identity
            job.batch[identity]=job.number
        if "metadata" in event:
            job.video=video_from(event["metadata"])
        for name in ("title","stage","origin","hint","duration","author","preview","coverage","engine","requested"):
            if name in event:
                setattr(job,name,event[name])
        changed()

    try:
        job.check()
        job.error=""
        job.ended=0
        job.started=time.monotonic()
        if job.saving:
            commit(job,changed)
            return
        if job.install:
            from .assets import manage, compare
            (compare if job.config.get("compare") else manage)(job,update)
            job.stage="已完成"
            return
        update({"stage":"读取视频信息"})
        link=parse_link(job.url)
        seen={k:v for k,v in job.batch.items() if v!=job.number and k[0]!="fallback"}
        for old in job.predecessors:
            if old.identity and old.stage!="已取消":
                job.seen[old.identity]=old.number
        job.predecessors.clear()
        seen.update(job.seen)
        if link.key in seen and not job.identity:
            job.hint=f"与第 {seen[link.key]} 行相同，已跳过"
            job.stage="已跳过"
            return
        job.batch[link.key]=job.number
        workroot=Path(job.config.get("temp") or HOME/"work")
        if str(workroot)==PREFS["temp"]:
            workroot=HOME/"work"
        workroot.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=workroot,prefix="vs-") as work:
            suppressed=[list(k[1:]) for k in job.batch if k[0]=="fallback"]
            task=dict(work=work,url=job.url,seen=list(seen),force=job.force,language=job.language,
                      identity=job.identity,config=dict(job.config,suppressed=suppressed))
            result=invoke(task,job,update)
            job.check()
            if result.get("skipped"):
                job.identity=tuple(result.get("duplicate",[]))
                n=seen.get(tuple(result.get("duplicate",[])))
                job.hint=f"与第 {n} 行指向同一视频和分 P" if n else "已在队列中"
                job.stage="已跳过"
                return
            video=video_from(result["info"])
            if job.identity and job.identity!=video.link.key:
                raise Problem("采集结果与原视频不符。")
            job.video=video
            if "plan" in result:
                job.track=result["track"]
                if "cpu"==result["plan"]["device"] and any(p[0]==result["plan"]["key"] for p in suppressed):
                    job.fallback="本批同配置显卡异常，暂用 CPU。"
                parts=process_audio(job,work,result["plan"],update)
            else:
                parts=result["paragraphs"]
            job.check()
            job.body="\n\n".join(parts)
            update(dict(stage="整理正文"))
        commit(job,changed)
    except Cancelled:
        job.stage="已取消"
    except Pending as exc:
        job.options,job.error,job.stage=exc.options,str(exc),exc.stage
    except ModelNeeded as exc:
        job.error,job.stage=str(exc),"需要模型"
    except Problem as exc:
        job.stage,job.error="失败",str(exc)
    except OSError as exc:
        job.stage="失败"
        job.error="磁盘空间不足，请释放空间后重试。" if exc.errno==28 else "无法使用临时目录或运行组件，请检查权限和磁盘空间。"
    except Exception:
        job.stage,job.error="失败","任务异常中止，请检查目录和组件后重试。"
    finally:
        job.predecessors.clear()
        if job.cancel.is_set() and job.stage!="已完成":
            job.stage,job.error="已取消",""
        if job.stage not in ("已完成","保存失败，结果暂存"):
            job.body=""
        job.preview=""
        job.ended=time.monotonic()
        changed()


class Scheduler:
    def __init__(self):
        self.pending=queue.Queue()
        self.installs=queue.Queue()
        self.changes=queue.Queue()
        self.thread=threading.Thread(target=self.run,args=(self.pending,),daemon=True)
        self.installer=threading.Thread(target=self.run,args=(self.installs,),daemon=True)
        self.thread.start()
        self.installer.start()

    def run(self, tasks):
        while True:
            job=tasks.get()
            if job is None:
                if tasks is self.pending:
                    self.installs.put(None)
                return
            execute(job,lambda:self.changes.put(job))

"""无常驻服务。父任务只通过输入输出管道交换当前尝试的数据。"""
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from . import PACKAGES
from .document import ModelNeeded, Problem, Pending, parse_link
from .model import install

TOKEN = ""


def send(**event):
    print(json.dumps(dict(token=TOKEN,**event),ensure_ascii=True),flush=True)


def stage(name):
    send(stage=name)


def collect(task, work):
    from .network import resolve, retry
    from .sources import source_for
    from .selection import choose
    cfg=task.get("config",{})
    stage("读取视频信息")
    link=retry(lambda:resolve(parse_link(task["url"])))
    expected=task.get("identity")
    if not expected and list(link.key) in task["seen"]:
        send(skipped=True, duplicate=link.key)
        return
    source=source_for(link)
    info=retry(source.metadata)
    if expected and tuple(expected)!=info.link.key:
        raise Problem("原分享链接指向的视频或分 P 已改变，已停止。请重新提交。")
    if list(info.link.key) in task["seen"]:
        send(skipped=True, duplicate=info.link.key)
        return
    hint="未指定分 P，已取 P1" if link.platform=="B站" and not link.specified else ""
    send(key=info.link.key,title=info.title or info.link.video,hint=hint,metadata=asdict(info),
         author=info.author or "",duration=info.duration)
    result=None
    reason="已指定重新转写"
    if not task["force"]:
        stage("获取字幕")
        result,reason=choose(task,info,source,retry(source.tracks),send)
    hint=" · ".join(filter(None,[hint,reason]))
    send(hint=hint)
    if not result:
        from .speech import recognize
        if task.get("subtitles_only"):
            raise Problem("未取得可确认的原声字幕，诊断模式未获取音频。")
        send(origin="本地转写")
        prepared=recognize(source,info,work,stage,cfg)
        if isinstance(prepared,dict):
            send(info=asdict(info),**prepared)
            return
        result=prepared
    stage("整理正文")
    send(info=asdict(info),paragraphs=result)


def process(task,work):
    mode=task.get("mode","fetch")
    if mode=="clip":
        from .network import retry, resolve
        from .sources import source_for
        from .speech import convert
        link=retry(lambda:resolve(parse_link(task["url"])))
        source=source_for(link)
        info=retry(source.metadata)
        if list(info.link.key)!=task["identity"]:
            raise Problem("来源已改变，取消试用。")
        retry(lambda:source.select_audio(task.get("audio","")))
        retry(lambda:source.audio(work/"source",stage))
        convert(work/"source",work/"audio.pcm",info.duration)
        with (work/"audio.pcm").open("rb+") as f:
            f.truncate(min(32000*10,(work/"audio.pcm").stat().st_size))
        send(installed=True)
    elif mode=="weight_info":
        from .model import resolve_weight
        send(info=resolve_weight(task["url"]))
    elif mode=="assets":
        from .model import verify
        for key in task["keys"]:
            folder=work/key
            folder.mkdir()
            if task.get("copy"):
                import shutil
                from .model import expected
                for name in expected(key):
                    target=folder/"stage"/name
                    target.parent.mkdir(exist_ok=True,parents=True)
                    shutil.copyfile(Path(task["copy"])/name,target)
                verify(key,folder/"stage",source=task.get("source"))
            else:
                install(key,folder,stage,source=task.get("source"))
        send(installed=True)
    elif mode=="infer":
        from .engines import run,sample
        path=work/"audio.pcm"
        if task.get("sample"):
            path.write_bytes(sample(task["sample"]))
        result,metrics=run(task["plan"],path,send,task.get("repeat",1))
        send(paragraphs=result,metrics=metrics)
    elif mode=="probe":
        from .devices import probe
        send(cards=probe(task["runtime"]))
    elif mode=="runtime":
        from .devices import dlls
        lib=Path(task["runtime"])/"sherpa_onnx/lib"
        dlls([lib.parent.parent/"bin",lib])
        import ctypes
        for dll in ("cudart64_12","cublasLt64_12","cublas64_12","cudnn64_9","cufft64_11"):
            ctypes.WinDLL(str(lib.parent.parent/"bin"/(dll+".dll")))
        sys.path.insert(0,task["runtime"])
        # 在独立进程内验证指定组件可实际导入。
        __import__("sherpa_onnx")
        send(installed=True)
    else:
        collect(task,work)


def main():
    global TOKEN
    task=json.loads(sys.stdin.readline())
    TOKEN=task["token"]
    from .devices import DeviceFailure
    try:
        process(task,Path(task["work"]))
    except Pending as e:
        send(error=str(e),code="pending",stage=e.stage,options=e.options)
    except DeviceFailure as e:
        send(error=str(e),code="device")
    except ModelNeeded as e:
        send(error=str(e),code="model")
    except Problem as e:
        send(error=str(e))
    except ImportError as exc:
        package = PACKAGES.get((exc.name or "").split(".")[0], "运行组件")
        send(error=f"无法加载 {package}。请查看「设置 → 设备诊断」，源码版请用「启动 VideoScribe.cmd」重新打开。")
    except MemoryError:
        send(error="内存不足，请释放内存或改用轻量模型。")
    except OSError as e:
        send(error="磁盘空间不足，请腾出空间。" if e.errno==28 else "无法访问文件或启动运行库，请检查目录权限与组件版本。")
    except Exception:
        send(error="返回数据或运行组件异常，请检查平台及组件版本后重试。")


if __name__=="__main__":
    lib=Path(sys.base_prefix)/"Library"/"bin"
    if os.name=="nt" and lib.is_dir():
        dll=os.add_dll_directory(str(lib))
    main()

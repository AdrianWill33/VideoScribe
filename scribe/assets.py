"""安装仅使用清单中指定的资源，暂存期间不更改已启用的版本。"""
import shutil
import tempfile
from pathlib import Path
from contextlib import ExitStack

from .document import Problem
from .jobs import inference, invoke
from .model import (CAT, MODELS, ORT, activate, available, component, locations, settings,
                    sizes, stamp, change, download_source)


def package_keys(key,device,paths):
    dep=component(key,device) if key in MODELS else ""
    keys=[key] if not available(key,paths) else []
    if dep and not available(dep,paths):
        keys.insert(0,dep)
    if dep=="cu" and not available("vk",paths):
        keys.insert(0,"vk")
    return keys


def storage(key,cfg):
    return Path(cfg["storage" if key in MODELS else "components"]).resolve()


def manage(job,update):
    cfg=job.config
    key=cfg["asset"]
    dev=cfg.get("check_device","cpu")
    keys=cfg.get("keys",[])
    paths=locations()
    def status(s):
        update(dict(stage=s))
    with ExitStack() as stack:
        staging={}
        for k in keys:
            job.check()
            if k not in CAT:
                raise Problem("安装清单无此条目。")
            root=storage(k,cfg)
            root.mkdir(parents=True,exist_ok=True)
            source = cfg.get("source") if k == key else None
            if shutil.disk_usage(root).free<sizes(k, source)[2]:
                raise Problem("目标磁盘空间不足，请在存储设置中更改位置。")
            work=stack.enter_context(tempfile.TemporaryDirectory(dir=root,prefix=".vs-install-"))
            invoke(dict(mode="assets",keys=[k],work=work,copy=cfg.get("migrate"),source=source),job,update)
            staging[k]=Path(work)/k/"stage"
            paths[k]=str(staging[k])
        if cfg.get("link"):
            paths[key]=cfg["link"]
        status("核对资产并等待自检")
        with inference(job):
            root=Path(cfg["temp"])
            root.mkdir(parents=True,exist_ok=True)
            work=stack.enter_context(tempfile.TemporaryDirectory(dir=root,prefix="vs-check-"))
            if key in MODELS:
                if not available(key,paths):
                    raise Problem("所选目录缺少必要权重或分词器。")
                dep=component(key,dev)
                if dep and not available(dep,paths):
                    raise Problem("请先安装对应运行组件。")
                args=dict(key=key,path=paths[key],runtime=paths.get(dep,""),device=dev,terms="")
                weight = cfg.get("source") or download_source(paths[key])
                if weight:
                    args["version"] = weight["sha"][:12]
                r=invoke(dict(mode="infer",work=work,plan=args,sample="terms"),job,update)
                text="".join(r["paragraphs"]).lower()
                if sum(x in text for x in ("老师","python","api","参数","不是"))<2:
                    raise Problem("模型自检未识别出参考样本的关键内容，原配置保持不变。")
                job.metrics=r["metrics"]
            elif key==ORT:
                invoke(dict(mode="runtime",work=work,runtime=paths[key]),job,update)
            else:
                cards=invoke(dict(mode="probe",work=work,runtime=paths[key]),job,update)["cards"]
                if key=="cu" and not any(c["id"].startswith("cuda:") for c in cards):
                    raise Problem("未找到可用的 CUDA 设备，请检查驱动。")
            job.check()
            for k,p in staging.items():
                activate(k,p,storage(k,cfg),source=cfg.get("source") if k == key else None)
            if cfg.get("link"):
                activate(key,Path(cfg["link"]),None,external=True)
            paths=locations()
            checks=settings().get("checks",{})
            checks[key]=dict(stamp=stamp(key,paths),metrics=job.metrics)
            change(checks=checks)



def compare(job,update):
    import random
    from statistics import median
    from .devices import signature
    from .model import plan
    cfg=job.config
    root=Path(cfg["temp"])
    root.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as work:
        clip=cfg.get("clip")
        if clip:
            invoke(dict(mode="clip",work=work,**clip),job,update)
        results=[]
        with inference(job):
            for k,dev in cfg["compare"]:
                job.check()
                p=plan(dict(cfg,model=k,device=dev,terms=""))
                result=invoke(dict(mode="infer",work=work,plan=p,sample=None if clip else "terms",
                                   repeat=4 if cfg.get("benchmark") else 1),job,lambda event:job.check())
                r=result["metrics"]
                text="\n".join(result["paragraphs"])
                results.append((text,r))
        job.check()
        if cfg.get("benchmark"):
            (a,cpu),(b,gpu)=results
            key=gpu["model"]
            paths=locations()
            comp=component(key,gpu["device"])
            ratio=median(cpu["times"][1:])/median(gpu["times"][1:])
            gpu["ratio"]=round(ratio,2)
            ok=a==b and gpu["confirmed"] and cpu["stable"] and gpu["stable"] and "api" in a.lower()
            scores=settings().get("bench",{})
            scores[key]=dict(device=gpu["device"],driver=signature(),model=stamp(key,paths),
                             runtime=stamp(comp,paths),accelerated=ok and ratio>1.05,ok=ok,
                             seconds=median(gpu["times"][1:]),ratio=gpu["ratio"])
            change(bench=scores)
        else:
            random.shuffle(results)
        job.trial=results

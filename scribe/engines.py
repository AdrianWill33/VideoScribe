"""仅从隔离推理进程调用。设备、权重、术语和音频由父任务显式传入。"""
import ctypes
import os
import re
import sys
import time
import wave
from pathlib import Path

from .devices import DeviceFailure, Meter, dlls, ggml, gid, memory, nvidia
from .document import Problem
from .model import CAT, HERE, expected, title, verify


class Shorten(Exception):
    pass


def gpu_error(exc):
    return bool(re.search(r"cuda error|cudnn_status|device lost|device_lost|out of (?:device |gpu )?memory|"
                          r"cuda failure|cuda execution provider|cudaerror|vulkan.*(?:error|failed)|cublas_status",
                          str(exc),re.I))


def open_model(plan):
    key, device = plan["key"], plan["device"]
    folder, runtime = Path(plan["path"]), Path(plan["runtime"] or ".")
    terms = plan.get("terms","").strip()
    if len(terms.encode("utf8"))>72 or "\n" in terms or "<|" in terms:
        raise Problem("术语过长或含有控制符，请缩短至 72 个 UTF-8 字节以内。")
    verify(key,folder,False,False)
    avail = memory()
    if device=="cpu" and avail and avail < sum(p.stat().st_size for p in folder.glob("*.onnx*")) + 250_000_000:
        raise Problem("可用内存不足，请释放内存或明确改用轻量模型。")
    if CAT[key]["engine"]=="gguf":
        if device.startswith("cuda:"):
            dlls([runtime/"bin"])
        tc = ggml(runtime)
        target = None
        if device!="cpu":
            matches = [d for d in tc.backends() if gid(d)==device]
            if len(matches)!=1:
                raise DeviceFailure("无法唯一匹配指定显卡，请重新检测设备。")
            target = matches[0]
        file = folder/next(iter(expected(key)))
        try:
            engine = tc.Model(file, device=target) if target else tc.Model(file,backend="cpu")
            assigned = engine.device
            if (target and gid(assigned)!=device) or (not target and assigned.kind!="cpu"):
                raise DeviceFailure("实际后端与所选设备不符。")
            if terms and not engine.supports("context_prompt"):
                raise Problem("此 GGUF 模型不支持术语提示，请清空术语。")
            session = engine.session(n_threads=4)
        except (tc.BackendError,tc.OutOfMemory) as exc:
            if target:
                raise DeviceFailure("GPU 初始化失败或显存不足。") from exc
            raise Problem("CPU 内存不足或引擎初始化失败。") from exc

        def decode(samples):
            try:
                r=session.run(samples,timestamps="none",prompt=terms or None)
            except (tc.OutputTruncated,tc.OutputRepetition,tc.InputTooLong):
                raise Shorten
            except (tc.BackendError,tc.OutOfMemory) as e:
                if target:
                    raise DeviceFailure("显卡中途异常或显存不足。") from e
                raise
            return r.text.strip()
        return decode, assigned.description, True

    if device!="cpu":
        matches=[d for d in nvidia() if d["id"]==device]
        if len(matches)!=1:
            raise DeviceFailure("选定的 NVIDIA 显卡不可用，请检查驱动或重新选择。")
        os.environ["CUDA_VISIBLE_DEVICES"]="GPU-"+device.split(":",1)[1]
        sys.path.insert(0,str(runtime))
        lib = runtime/"sherpa_onnx/lib"
        dlls([runtime/"bin",lib])
        try:
            for name in ("cudart64_12","cublasLt64_12","cublas64_12","cudnn64_9","cufft64_11"):
                ctypes.WinDLL(str(runtime/"bin"/(name+".dll")))
        except OSError as exc:
            raise DeviceFailure("CUDA 12 / cuDNN 9 组件加载失败，请检查安装。") from exc
    import sherpa_onnx
    if device!="cpu" and not Path(sherpa_onnx.__file__).resolve().is_relative_to(runtime.resolve()):
        raise DeviceFailure("未加载选定的 GPU 运行库。")
    if key=="sense":
        if terms:
            raise Problem("SenseVoice 不支持术语。")
        engine=sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(folder/"model.int8.onnx"),tokens=str(folder/"tokens.txt"),
            num_threads=4,language="auto",use_itn=False)
    else:
        engine=sherpa_onnx.OfflineRecognizer.from_qwen3_asr(
            conv_frontend=str(folder/"conv_frontend.onnx"), encoder=str(folder/"encoder.int8.onnx"),
            decoder=str(folder/"decoder.int8.onnx"), tokenizer=str(folder/"tokenizer"),
            provider="cpu" if device=="cpu" else "cuda", num_threads=4,hotwords=terms,
            max_total_len=512,max_new_tokens=256)
    def decode(samples):
        # 保守按每秒 14 个音频 token 估计，保留提示、模板与输出余量。
        budget = min(256,512-48-len(terms.encode("utf8"))-int(len(samples)/16000*14+14))
        if key!="sense" and budget<150:
            raise Shorten
        stream=engine.create_stream()
        stream.accept_waveform(16000,samples)
        engine.decode_stream(stream)
        r=stream.result
        if key!="sense" and max(len(r.tokens or []),len(r.text))>=budget-10:
            raise Shorten
        return r.text.strip()
    return decode, "CPU" if device=="cpu" else matches[0]["name"], device=="cpu"


def sample(name="terms"):
    if name not in ("terms","monologue","dialog","terms_b","monologue_b","dialog_b"):
        raise Problem("样本不存在。")
    with wave.open(str(HERE/"samples"/(name+".wav")),"rb") as w:
        if (w.getframerate(),w.getsampwidth(),w.getnchannels())!=(16000,2,1):
            raise Problem("测试样本格式异常。")
        return w.readframes(w.getnframes())


def run(plan, path, report, repeat=1):
    from .speech import transcribe
    device=plan["device"]
    t=time.monotonic()
    report(stage="加载本地模型", engine=title(plan["key"]), requested=device)
    try:
        decode,name,mapped=open_model(plan)
        loaded=time.monotonic()-t
        meter=Meter(device!="cpu")
        meter.start()
        timings, texts = [], []
        for _ in range(repeat):
            t=time.monotonic()
            result=transcribe(path,decode,lambda s:report(stage=s),CAT[plan["key"]]["limit"],
                              lambda **event: report(**event))
            timings.append(round(time.monotonic()-t,3))
            texts.append("\n\n".join(result))
        stats=meter.finish()
    except (Shorten,DeviceFailure,Problem):
        raise
    except Exception as e:
        if device!="cpu" and gpu_error(e):
            raise DeviceFailure("显卡初始化或执行失败，请检查驱动与显存。") from e
        raise Problem("模型或运行库无法加载，请检查版本、文件和可用内存。") from e
    verified=device=="cpu" or (stats.get("compute",0)>0 and (mapped or device.startswith("cuda:")))
    actual="CPU" if device=="cpu" else (name+" · "+device.split(":")[0].upper()+
             (" · 计算活动已确认，可能混合执行" if verified else " · 实际执行待确认"))
    metrics=dict(**stats, device=device, actual=actual, confirmed=verified, load=round(loaded,3),
                 times=timings, duration=path.stat().st_size/32000, stable=len(set(texts))==1,
                 model=plan["key"], version=plan.get("version", CAT[plan["key"]]["version"]))
    return result, metrics

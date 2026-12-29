import re
import shutil
import subprocess

from .captions import Cue, paragraphs, unusable, overlap
from .document import Problem
from .engines import Shorten, DeviceFailure, gpu_error

RATE = 16000


def cut_point(samples, low, high):
    import numpy as np
    step=RATE//10
    span=(high-low)//step*step
    if span < step:
        return high,0
    power=np.mean(samples[low:low+span].reshape(-1,step)**2,axis=1)
    i=int(power.argmin())
    if power[i] < .009**2:
        return low+i*step+step//2,0
    return high,min(RATE,high//6)


def chunks(path, limit=15):
    import numpy as np
    total=path.stat().st_size//2
    if total==0 or path.stat().st_size%2:
        raise Problem("音频采样长度异常。")
    start=window=0
    with path.open("rb") as audio:
        while start<total:
            audio.seek(2*start)
            samples=np.frombuffer(audio.read(limit*RATE*2),dtype="<i2").astype("float32")/32768
            if len(samples)!=min(total-start,limit*RATE):
                raise Problem("读取音频时意外中断。")
            pad=0
            if start+len(samples)<total:
                high=min(len(samples),total-start-RATE)
                cut,pad=cut_point(samples,high-3*RATE,high)
                samples=samples[:cut]
            end=start+len(samples)
            yield start,end,window,samples
            start,window=end-pad,pad


def transcribe(path,decode,report,limit=15,events=lambda **kw:None):
    import numpy as np
    total=path.stat().st_size//2
    cues,records=[],[]
    cursor=0

    def segment(start,end,window,data,depth,number):
        nonlocal cursor
        if start+window!=cursor or end<=cursor or end>total or len(data)!=end-start:
            raise Problem("音频覆盖范围不连续，未生成文稿。")
        silent=not np.any(data)
        text=""
        if not silent:
            try:
                text=decode(data).strip()
                if (not any(x.isalnum() for x in text) or re.search(r"<\|[^>]*\|>|<asr_text>",text)
                        or re.search(r"(.{2,24})\1{5,}",text) or len(text)>max(65,len(data)/RATE*32)):
                    raise Shorten
            except Shorten:
                if depth>=2 or len(data)<RATE:
                    raise Problem(f"第 {number} 段无法确认完整，可能为有声空段、循环或长度截断。未保存残稿。")
                middle=len(data)//2
                cut,pad=cut_point(data,max(window+1,middle-RATE//4),middle+RATE//5)
                report(f"第 {number} 段重新切分 · 第 {depth+1} 次")
                segment(start,start+cut,window,data[:cut],depth+1,number)
                segment(start+cut-pad,end,pad,data[cut-pad:],depth+1,number)
                return
            except (DeviceFailure,Problem):
                raise
            except Exception as exc:
                if gpu_error(exc):
                    raise DeviceFailure("显卡计算中断或显存不足。") from exc
                raise Problem(f"第 {number} 段识别中断，未保存残稿。") from exc
        if text and window and cues and records and records[-1]["end"]==end-len(data)+window and not records[-1]["silent"]:
            n=overlap(cues[-1].text,text,3,min(22,max(3,int(window/RATE*18))))
            if n and len(text)>n:
                text=text[n:].strip()
        records.append(dict(id=len(records)+1,source=number,start=start,owned=cursor,end=end,
                            overlap=window,attempts=depth+1,silent=silent,reason="数字静音" if silent else "结构检查通过"))
        if text:
            cues.append(Cue(cursor/RATE,end/RATE,text))
        cursor=end
        report(f"转写音频  {cursor*100//total}%  ·  第 {number} 段")
        events(preview="\n\n".join(x.text for x in cues[-2:]),coverage=records[-1])

    report("转写音频  0%")
    stream=chunks(path) if limit==15 else chunks(path,limit)
    for i,(start,end,window,data) in enumerate(stream,1):
        segment(start,end,window,data,0,i)
    if cursor!=total or unusable(cues):
        raise Problem("音频覆盖不完整、正文为空或严重重复，未保存。")
    return paragraphs(cues,rolling=False)

def convert(audio, raw, duration):
    import imageio_ffmpeg
    try:
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    except RuntimeError:
        raise Problem("未找到 FFmpeg。请重新完整解压程序包，源码版请运行「修复依赖」。") from None
    cmd = [ffmpeg, "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file,pipe",
           "-i", str(audio), "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(RATE),
           "-f", "s16le", str(raw)]
    result = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode or not raw.exists() or raw.stat().st_size < 2:
        raise Problem("FFmpeg 无法完整转换音频，请检查磁盘空间后重试。")
    seconds = raw.stat().st_size / (RATE * 2)
    if duration and seconds + max(2, duration * .002) < duration:
        raise Problem("音频比视频明显短，可能只取得了试听片段，未生成文稿。")


def recognize(source, info, work, report, config=None):
    from .network import retry
    from .model import plan, defaults
    cfg={**defaults(),**(config or {})}
    track=retry(lambda:source.select_audio(cfg["audio"]))
    selected=plan(cfg)
    if shutil.disk_usage(work).free<info.duration*70000+150000000:
        raise Problem("临时目录空间不足，请更改位置。")
    audio,raw=work/"audio.bin",work/"audio.pcm"
    report("获取音频")
    retry(lambda:source.audio(audio,report))
    report("转换音频")
    convert(audio,raw,info.duration)
    audio.unlink()
    return dict(plan=selected,track=track)

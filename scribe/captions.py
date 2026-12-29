import html
import json
import math
import re
from collections import Counter
from dataclasses import dataclass

from .document import line


@dataclass
class Cue:
    start: float
    end: float
    text: str
    rolling: bool = False


STAMP = r"(?:\d+:)?\d{2}:\d{2}[.,]\d{1,3}"
TIMING = re.compile(rf"^({STAMP})\s*-->\s*({STAMP})")
EFFECT = re.compile(
    r"[\[【(（]\s*(?:music|applause|laughter|silence|cheering|inaudible|"
    r"音乐|音樂|掌声|笑声|音效|沉默|背景音乐|鼓掌)\s*[\]】)）]|[♪♫♬]+", re.I)
SPEAKER = re.compile(r"^(?:>>|【[^】]{1,24}】|[^\s，。！？:：]{1,16}[：:](?!\d))")


def seconds(s):
    result = 0.0
    for n in s.replace(",", ".").split(":"):
        result = result * 60 + float(n)
    return result


def clean(s):
    s = re.sub(r"<v(?:\.[^\s>]*)?\s+([^>]+)>", r"\1：", s, flags=re.I)
    s = re.sub(rf"<(?:{STAMP}|/?(?:c|v|i|b|u|font|ruby|rt|lang)(?:[. ][^>]*)?)>", "", s, flags=re.I)
    s = re.sub(r"\{\\[^}]*\}", "", s).replace("\u200b", "")
    return line(EFFECT.sub("", html.unescape(s)))


def parse(data, fmt):
    if isinstance(data, bytes):
        data = data.decode("utf-8-sig")
    data = data.lstrip("\ufeff").strip()
    if not data:
        return []
    if fmt in ("json", "json3"):
        obj = json.loads(data)
        if "body" in obj:
            return [Cue(float(b["from"]), float(b["to"]), clean(b["content"])) for b in obj["body"]]
        cues = []
        for event in obj["events"]:
            if not event.get("segs"):
                continue
            s = float(event["tStartMs"]) / 1000
            t = "".join(seg.get("utf8", "") for seg in event["segs"])
            cues.append(Cue(s, s + float(event.get("dDurationMs", 0)) / 1000, clean(t)))
        return cues
    cues = []
    for block in re.split(r"\n[ \t]*\n+", data.replace("\r\n", "\n").replace("\r", "\n")):
        rows = block.strip().splitlines()
        if not rows or re.match(r"^(WEBVTT|NOTE|STYLE|REGION)\b", rows[0]):
            continue
        if len(rows) > 1 and TIMING.match(rows[1]):
            rows = rows[1:]
        match = TIMING.match(rows[0])
        if not match or any(TIMING.match(row) for row in rows[1:]):
            raise ValueError("invalid caption block")
        raw = " ".join(rows[1:])
        cues.append(Cue(seconds(match[1]), seconds(match[2]), clean(raw),
                        bool(re.search(rf"<{STAMP}>", raw)) or "align:start" in rows[0]))
    return cues


def unusable(cues, duration=0):
    if any(not (0 <= c.start <= c.end and math.isfinite(c.end)) for c in cues):
        return "字幕时间信息损坏"
    speech = [c for c in cues if any(x.isalnum() for x in c.text)]
    if not speech:
        return "字幕为空或只有音效"
    if any(b.start < a.start - .25 for a, b in zip(speech, speech[1:])):
        return "字幕时间顺序异常"
    if duration and speech[-1].end > duration + max(15, duration * .05):
        return "字幕时长与当前视频不符"
    most = Counter(c.text for c in speech).most_common(1)[0][1]
    if len(speech) >= 16 and most >= len(speech) * .85:
        return "字幕存在严重重复"
    if duration and len(speech) >= 4 and speech[-1].end < duration * .55:
        last = speech[-1].text
        if last.endswith(("，", ",", "、", "但是", "因为", "所以", " and", " the")):
            return "字幕在句中提前结束"
    return ""


def overlap(a, b, minimum=3, limit=300):
    for n in range(min(len(a), len(b), limit), minimum - 1, -1):
        if a.endswith(b[:n]):
            return n
    return 0


def join_text(a, b):
    if not a or not b:
        return a or b
    space = (a[-1].isascii() and a[-1] not in "([/-" and b[0].isascii()
             and b[0] not in ".,!?:;)]%'/-")
    return a + (" " if space else "") + b


def coverage(cues, duration):
    """返回待核对的区间。孤立长片尾不能判定为缺稿。"""
    speech = [c for c in cues if any(x.isalnum() for x in c.text)]
    if not speech or not duration:
        return []
    intervals = []
    previous = 0
    for cue in speech:
        if cue.start - previous > max(45, min(150, duration * .12)):
            intervals.append((previous, cue.start))
        previous = max(previous, cue.end)
    # 长视频的片尾也要有核对上限，避免十分钟的缺口被百分比掩盖。
    if duration - previous > max(45, min(150, duration * .15)):
        intervals.append((previous, duration))
    return intervals


def confirms_gap(gaps, cues):
    for start, end in gaps:
        inside = [c for c in cues if start + 1 < c.start < end and any(x.isalnum() for x in c.text)]
        if len(inside) >= 3 and inside[-1].end - inside[0].start >= 4:
            return True
    return False


def paragraphs(cues, *, rolling=True):
    result, para, prev = [], "", None
    for c in cues:
        text = c.text.strip()
        if not text:
            continue
        gap = c.start - prev.end if prev else 0
        if rolling and prev and (gap < -.03 or (gap < .12 and (c.rolling or prev.rolling))):
            # 仅在显示时间交叠或带滚动标记时合并，连续说两次的短句保留。
            n = overlap(prev.text, text, 2 if c.rolling else 3)
            if n and (prev.text != text or c.rolling or c.start == prev.start):
                text = text[n:].lstrip()
        prev = c
        if not text:
            continue
        if para and (gap >= 1.6 or SPEAKER.match(text) or
                     (len(para) >= 120 and para.endswith(tuple("。！？.!?；")) or len(para) >= 360)):
            result.append(para)
            para = ""
        para = join_text(para, text)
    if para:
        result.append(para)
    return result

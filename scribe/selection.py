"""只比较原声轨，不把不同轨道的字幕拼到一起。"""
from urllib.parse import urlsplit, parse_qs

from .document import Pending, Problem
from .captions import paragraphs, parse, unusable, coverage, confirms_gap
from .network import retry
from .sources import candidates


def gap_time(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return (f"{hours}:" if hours else "") + f"{minutes:02d}:{seconds:02d}"


def review_reason(gaps, duration, contradicted):
    if contradicted:
        return "同语言的其他字幕在此轨空档内仍有连续讲话。"
    if len(gaps) > 1:
        return "字幕有多处长空档。"
    if gaps:
        start, end = gaps[0]
        # 只请求核对，不据时长认定缺稿或自动下载音频。
        if end - start >= duration / 2:
            return f"{gap_time(start)} 至 {gap_time(end)} 无字幕，无法确认是否还有讲话。"
    return ""


def choose(task, info, source, tracks, send):
    from .network import read_small
    valid = [t for t in tracks if t.lang and t.lang not in ("und", "danmaku", "live_chat")
             and "tlang" not in parse_qs(urlsplit(t.url).query, keep_blank_values=True)]
    lang = task.get("language") or info.language
    selected = candidates(valid, lang)
    choice = task.get("config", {}).get("subtitle")
    if choice:
        selected = [t for t in valid if t.label == choice]
        if len(selected) != 1:
            raise Problem("已选字幕轨发生变化，请重新选择。")
        # 指定轨仅允许用其他原声轨比对，不能静默换轨。
        selected.extend(t for t in candidates(valid, selected[0].lang) if t.label != choice)
    elif valid and not selected and (not lang or lang == "und"):
        raise Pending("需要选择", "无法确认原声语言，请核对字幕类型和语种。", {"subtitle": [t.label for t in valid]})
    reason = "没有可用原语言字幕" if tracks else "没有字幕"
    checked = []
    rejected = []
    for track in selected:
        send(origin=track.label)
        data = retry(lambda: read_small(track.url, source.domains, source.headers))
        try:
            cues = parse(data, track.fmt)
            fault = unusable(cues, info.duration)
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
            fault = "字幕格式损坏"
        if fault:
            rejected.append(track.label + "：" + fault)
            if choice and track.label == choice:
                return None, rejected[0]
            continue
        gaps = coverage(cues, info.duration)
        checked.append((track, cues, gaps))
        if not gaps:
            break
    if not checked:
        return None, rejected[0] if rejected else reason

    # 按原优先级逐轨判断。已经被排除的轨道仍可证明另一轨存在缺口。
    concern = ""
    for chosen, cues, gaps in (checked[:1] if choice else checked):
        conflict = any(confirms_gap(gaps, other) for _, other, _ in checked if other is not cues)
        issue = review_reason(gaps, info.duration, conflict)
        if issue:
            concern = concern or chosen.label + "：" + issue
            continue
        send(origin=chosen.label)
        explanation = [concern] if concern else []
        if not concern and chosen != selected[0]:
            explanation.extend(rejected[:1])
        if gaps:
            explanation.append("有较长无字幕区间，未核对音频")
        explanation.append("字幕结构检查通过")
        return paragraphs(cues), " · ".join(explanation)

    first = checked[0][0]
    send(origin=first.label)
    others = [t.label for t in valid if t.label != first.label]
    action = "请选择其他字幕或强制重新转写。" if others else "请核对原页，或选择强制重新转写。"
    raise Pending("覆盖存疑", concern + action, {"subtitle": others} if others else {})

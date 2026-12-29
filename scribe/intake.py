"""在本机预览用户主动粘贴的内容。解析时不请求网址。"""
import re
from dataclasses import dataclass

from .document import Link, Problem, parse_link

# 只从分享文案的独立网址位置开始匹配，不提取外部网址参数中的嵌套链接。
_ADDRESS = re.compile(r"""(?<![a-zA-Z0-9_./:=?&@%\\-])https?://[^\s<>"'“”‘’【】《》。，；！？、（）]+""", re.I)


@dataclass(frozen=True)
class Entry:
    number: int
    raw: str
    link: Link = None
    error: str = ""
    repeated: int = 0

    @property
    def title(self):
        if not self.link:
            return f"第 {self.number} 行的链接"
        part = f"  ·  P{self.link.part}" if self.link.platform == "B站" else ""
        return self.link.video + part


def inspect_input(value):
    rows, seen = [], {}
    for number, raw in enumerate(value.splitlines(), 1):
        raw = raw.strip()
        if not raw:
            continue
        urls = _ADDRESS.findall(raw)
        if len(urls) > 1:
            rows.append(Entry(number, raw, error="这一行有多条网址，请将它们分行粘贴。"))
            continue
        url = urls[0].rstrip(".,;!?)]}") if urls else raw
        try:
            link = parse_link(url)
        except Problem as exc:
            rows.append(Entry(number, raw, error=str(exc)))
            continue
        rows.append(Entry(number, url, link, repeated=seen.get(link.key, 0)))
        seen.setdefault(link.key, number)
    return rows


def describe(entries):
    if not entries:
        return "每行一条，支持带标题的分享文案。B 站默认取第一 P。"
    invalid = [str(e.number) for e in entries if e.error]
    repeats = sum(bool(e.repeated) for e in entries)
    details = [f"识别到 {len(entries) - len(invalid) - repeats} 条"]
    if repeats:
        details.append(f"重复 {repeats} 条")
    if invalid:
        details.append("第 " + "、".join(invalid[:3]) + (" 等" if len(invalid) > 3 else "") + " 行需修改")
    if any(e.link and e.link.platform == "B站" and not e.link.specified for e in entries):
        details.append("未指定分 P 时取 P1")
    return "    ·    ".join(details)

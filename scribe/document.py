import datetime
import html
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


class Problem(Exception):
    """可直接呈现在界面上的消息。"""


class ModelNeeded(Problem):
    """用户同意安装之后可继续的任务。"""


class Cancelled(Exception):
    pass


class Pending(Problem):
    def __init__(self, stage, reason, options=None):
        super().__init__(reason)
        self.stage, self.options = stage, options or {}


@dataclass(frozen=True)
class Link:
    platform: str
    video: str
    part: int = 1
    specified: bool = False

    @property
    def url(self):
        if self.platform == "YouTube":
            return "https://www.youtube.com/watch?v=" + self.video
        if self.platform == "b23":
            return "https://b23.tv/" + self.video
        return f"https://www.bilibili.com/video/{self.video}?p={self.part}"

    @property
    def key(self):
        return self.platform, self.video, self.part


def parse_link(raw):
    raw = raw.strip()
    if re.search(r'[\s\\\x00-\x1f]', raw) or len(raw) > 4096:
        raise Problem("每行只粘贴一条完整视频网址。")
    try:
        u = urlsplit(raw if "://" in raw else "https://" + raw)
    except ValueError:
        raise Problem("网址格式错误。") from None
    if u.scheme not in ("http", "https") or u.netloc.lower() != u.hostname:
        raise Problem("仅支持不含登录信息和端口的视频网址。")
    host, path, q = u.hostname, u.path.rstrip("/"), parse_qs(u.query, keep_blank_values=True)
    if host in ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"):
        if host == "youtu.be":
            v = path[1:]
        elif path == "/watch":
            v = q.get("v", [""])[0]
        else:
            v = re.sub("^/(shorts|live|embed)/", "", path)
        if not re.fullmatch(r"[\w-]{11}", v, re.ASCII):
            raise Problem("需要单条 YouTube 视频地址，不能只给播放列表或频道。")
        return Link("YouTube", v)
    if host in ("b23.tv", "www.b23.tv") and re.fullmatch(r"/[a-zA-Z0-9_-]{1,64}", path):
        return Link("b23", path[1:])
    if host in ("bilibili.com", "www.bilibili.com", "m.bilibili.com"):
        m = re.fullmatch(r"/video/(BV[a-zA-Z0-9]{10}|av[0-9]{1,18})", path)
        p = q.get("p", ["1"])[0]
        if not m or not re.fullmatch("[1-9][0-9]{0,4}", p):
            raise Problem("请使用 B 站 BV 或 av 视频网址，分 P 从 1 开始。")
        return Link("B站", m[1], int(p), "p" in q)
    raise Problem("仅支持 YouTube 和 B 站视频链接。")


@dataclass
class Video:
    link: Link
    title: str = ""
    author: str = ""
    date: str = ""
    tags: tuple = ()
    duration: float = 0
    multipart: bool = False
    language: str = ""

    def __post_init__(self):
        try:
            self.date = datetime.datetime.strptime(str(self.date).replace("-", ""), "%Y%m%d").date().isoformat()
        except ValueError:
            self.date = ""


def line(value):
    return " ".join(str(value or "").replace("\x00", "").split())


def escape(value):
    s = line(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    s = re.sub(r"([\\\x60*_\[\]~|])", r"\\\1", s)
    s = re.sub(r"^([#=+\-])", r"\\\1", s)
    return re.sub(r"^(\d+)([.)])(?=\s)", r"\1\\\2", s)


def render(info, paragraphs):
    url = info.link.url
    if info.link.platform not in ("YouTube", "B站") or parse_link(url).key != info.link.key:
        raise Problem("无法确认视频出处，未保存。")
    body = "\n\n".join(escape(p) for p in paragraphs if line(p))
    if not any(c.isalnum() for paragraph in paragraphs for c in paragraph):
        raise Problem("未取得有效正文，未保存。")
    fields = [("标题", info.title), ("作者", info.author), ("平台", info.link.platform),
              ("发布日期", info.date), ("原始链接", url), ("标签", "、".join(info.tags))]
    meta = "  \n".join(k + "：" + (url if k == "原始链接" else escape(v) or "未提供")
                       for k, v in fields)
    return f"## 基本信息\n\n{meta}\n\n## 完整文字稿\n\n{body}\n"


def read_export(path):
    """读取用户明确选择的本项目成稿。仅作为纯文字显示。"""
    if path.suffix.lower() != ".md" or not path.is_file():
        raise Problem("请选择 VideoScribe 导出的 .md 文件。")
    limit = 16 * 1024 * 1024
    with path.open("rb") as file:
        raw = file.read(limit + 1)
    if len(raw) > limit:
        raise Problem("文稿超过 16 MB，请使用系统文本编辑器打开。")
    doc = raw.decode("utf-8-sig").replace("\r\n", "\n")
    header, _, body = doc.partition("\n\n## 完整文字稿\n\n")
    lines = header.removeprefix("## 基本信息\n\n").splitlines()
    fields = ["标题", "作者", "平台", "发布日期", "原始链接", "标签"]
    if (not header.startswith("## 基本信息\n\n") or len(lines) != len(fields)
            or not body.strip() or "\x00" in doc
            or any(not s.startswith(k + "：") for s, k in zip(lines, fields))):
        raise Problem("找不到标准的基本信息和完整文字稿，请选择 VideoScribe 导出的原稿。")

    def plain(text):
        return html.unescape(re.sub(r"\\([\\\x60*_\[\]~|#=+.)-])", r"\1", text))

    title, author, platform, date, url, tags = [s.split("：", 1)[1].rstrip() for s in lines]
    link = parse_link(url)
    if link.platform != platform or url != link.url or platform == "b23":
        raise Problem("文稿来源地址与平台不匹配，请检查原始文稿。")
    info = Video(link, plain(title), plain(author), date, tuple(plain(tags).split("、")))
    return info, plain(body.rstrip("\n")), doc


def safe(value):
    s = re.sub(r'[\x00-\x1f<>:"/\\|?*\u202a-\u202e\u2066-\u2069]', " ", line(value))
    s = line(s).strip(". ")
    if re.match(r"^(con|prn|aux|nul|clock\$|conin\$|conout\$|(?:com|lpt)[0-9¹²³])(\.|$)", s, re.I):
        s = "_" + s
    return s


def units(text):
    return len(str(text).encode("utf-16-le")) // 2


def filenames(folder, info):
    author = safe(info.author) or "未知作者"
    title = safe(info.title).removeprefix(author).strip(" -·｜")
    title = re.sub(r"^【(?:重磅|必看|高清|完整版|强烈推荐)】", "", title).strip()
    title = re.sub(r"^(?:必看|重磅|高清完整版)[：:！! ]+", "", title)
    topic = (title or info.link.video)[:20].rstrip(" .") or info.link.video
    part = f" P{info.link.part}" if info.multipart or info.link.part > 1 else ""
    for i in range(10000):
        suffix = (f" - {info.date}" if i and info.date else "")
        if i > bool(info.date):
            suffix += f" ({i + 1 - bool(info.date)})"
        a, t = author[:60], topic
        while True:
            name = f"{safe(a)} - {safe(t)}{part}{suffix}.md"
            if units(folder / name) <= 248:
                break
            if len(t) > 1:
                t = t[:-1]
            elif len(a) > 1:
                a = a[:-1]
            else:
                raise Problem("目录路径过长，请选择较短的保存位置。")
        yield folder / name


def save(folder, info, paragraphs, check=lambda: None):
    data = render(info, paragraphs).encode("utf-8")
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    out = tempfile.NamedTemporaryFile(dir=folder, prefix=".vs-", suffix=".part", delete=False)
    draft = Path(out.name)
    try:
        with out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        for target in filenames(folder, info):
            check()
            try:
                if os.name == "nt":
                    os.rename(draft, target)  # Windows 已存在时拒绝替换
                else:
                    os.link(draft, target)
                return target
            except FileExistsError:
                continue
        raise Problem("同名文件太多，请换一个目录。")
    finally:
        draft.unlink(missing_ok=True)

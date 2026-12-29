import datetime
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from .document import Pending, Problem, Video, parse_link
from .network import Temporary, download_audio, read_small


@dataclass
class Track:
    lang: str
    auto: bool
    fmt: str
    url: str

    @property
    def label(self):
        return ("自动字幕" if self.auto else "人工字幕") + " · " + self.lang


def base(lang):
    lang = lang.lower().removeprefix("ai-").split("-")[0]
    return "zh" if lang in ("zh", "cmn", "zho") else lang


def candidates(tracks, language):
    valid = [t for t in tracks if t.lang and base(t.lang) not in ("und", "danmaku", "live_chat")
             and "tlang" not in parse_qs(urlsplit(t.url).query, keep_blank_values=True)]
    want = base(language)
    if not want or want == "und":
        originals = {base(t.lang) for t in valid if t.lang.endswith("-orig")}
        langs = originals or {base(t.lang) for t in valid}
        if len(langs) != 1:
            return []
        want = next(iter(langs))
    return sorted((t for t in valid if base(t.lang) == want),
                  key=lambda t: (t.auto, t.lang != language, not t.lang.endswith("-orig")))


class Log:
    subtitle_error = False

    def debug(self, msg):
        pass

    def warning(self, msg):
        if re.search(r"subtitles?.*(skipped|po token|unavailable|failed)|skipping.*subtitles?", msg, re.I):
            self.subtitle_error = True

    def error(self, msg):
        pass


class Youtube:
    domains = ("youtube.com", "googlevideo.com", "youtube-nocookie.com")
    headers = {}

    def __init__(self, link):
        self.link = link

    def metadata(self):
        from yt_dlp import YoutubeDL
        from yt_dlp.utils import DownloadError
        log = Log()
        node = Path(sys.prefix) / "Lib/site-packages/nodejs_wheel/node.exe"
        opts = dict(quiet=True, logger=log, noplaylist=True, cachedir=False, socket_timeout=16, check_formats=False,
                    retries=0, extractor_retries=0, skip_download=True, ignore_no_formats_error=True,
                    js_runtimes={"node": {"path": str(node)} if node.exists() else {}},
                    extractor_args={"youtube": {"skip": ["translated_subs"]}})
        try:
            with YoutubeDL(opts) as ydl:
                data = ydl.extract_info(self.link.url, download=False, ie_key="Youtube")
        except DownloadError as e:
            if re.search(r"sign in|login|private|members.only|not available in|blocked|restricted|unavailable|403", str(e), re.I):
                raise Problem("YouTube 限制访问、需要登录或视频已下架。请先检查公开视频页。") from None
            raise Temporary("读取 YouTube 失败，请检查网络。若多次失败请更新 yt-dlp。") from None
        if not data or data.get("id") != self.link.video or data.get("is_live") or data.get("is_upcoming"):
            raise Problem("无法确认完整视频，请使用已发布的单条视频。")
        self.data, self.sub_error = data, log.subtitle_error
        lang = next((f.get("language") for f in data.get("formats") or []
                     if (f.get("language_preference") or 0) >= 10 and f.get("language")), "")
        lang = lang or next((l.removesuffix("-orig") for l in data.get("automatic_captions") or {}
                             if l.endswith("-orig")), "") or data.get("language") or ""
        return Video(self.link, data.get("title"), data.get("uploader") or data.get("channel"),
                     data.get("upload_date") or data.get("release_date"), tuple(data.get("tags") or ()),
                     data.get("duration") or 0, language=lang)

    def tracks(self):
        result = []
        seen = set()
        for auto, field in enumerate(("subtitles", "automatic_captions")):
            for lang, formats in (self.data.get(field) or {}).items():
                for fmt in ("json3", "vtt", "srt"):
                    entry = next((f for f in formats if f.get("ext") == fmt and f.get("url")), None)
                    if not entry:
                        continue
                    query = parse_qs(urlsplit(entry["url"]).query, keep_blank_values=True)
                    if "tlang" in query or lang == "live_chat":
                        continue
                    key = (auto, query.get("lang", [lang.removesuffix("-orig")])[0])
                    if key not in seen:
                        result.append(Track(lang, bool(auto), fmt, entry["url"]))
                        seen.add(key)
                    break
        if not result and self.sub_error:
            raise Temporary("平台暂未允许读取字幕，请稍后重试或确认音频可访问后选择强制转写。")
        return result

    def select_audio(self, wanted=""):
        choices = [f for f in self.data.get("formats", [])
                   if f.get("vcodec") == "none" and f.get("acodec") not in ("none", None)
                   and f.get("protocol") == "https" and not f.get("has_drm") and f.get("url")]
        if not choices:
            raise Problem("平台未提供可用的独立音频，无法转写。请检查权限或更新 yt-dlp。")
        def key(f):
            return f.get("language") or "未标明"
        languages = sorted({key(f) for f in choices})
        orig = {key(f) for f in choices if (f.get("language_preference") or 0) >= 10}
        if not wanted and len(orig) == 1:
            wanted = next(iter(orig))
        if (wanted and wanted not in languages) or (not wanted and len(languages) > 1):
            raise Pending("需要选择", "有多条音轨，无法确认原声或所选音轨已变化。", {"audio": languages})
        self.selected_audio = max((f for f in choices if not wanted or key(f) == wanted),
                                  key=lambda x: -abs((x.get("abr") or 0) - 96))
        return key(self.selected_audio)

    def audio(self, path, report):
        if not hasattr(self, "selected_audio"):
            self.select_audio()
        f = self.selected_audio
        headers = {k: v for k, v in (f.get("http_headers") or {}).items()
                   if k.lower() in ("user-agent", "accept", "referer", "accept-language")}
        download_audio(f["url"], ("googlevideo.com",), headers, path, report)
        if f.get("filesize") and path.stat().st_size != f["filesize"]:
            raise Temporary("音频下载不完整，请重试。")


class Bilibili:
    domains = ("bilibili.com", "hdslb.com", "biliimg.com", "bilivideo.com", "bilivideo.cn")

    def __init__(self, link):
        self.link = link
        self.headers = {"Referer": link.url, "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"}

    def api(self, endpoint, **params):
        url = "https://api.bilibili.com/x/" + endpoint + "?" + urlencode(params)
        try:
            obj = json.loads(read_small(url, ("api.bilibili.com",), self.headers))
        except ValueError:
            raise Temporary("B 站接口返回异常，请稍后再试。") from None
        code = obj.get("code")
        if code in (-101, -102, -403, -10403, 6002003) or re.search("登录|权限|地区|会员", obj.get("message") or ""):
            raise Problem("B 站要求登录或限制访问，请在原视频页确认权限。")
        if code in (-404, 62002, 62004):
            raise Problem("B 站视频不存在、已下架或不可见。")
        if code or not isinstance(obj.get("data"), dict):
            raise Temporary("B 站请求受限或接口变更，请稍后重试。")
        return obj["data"]

    def metadata(self):
        link = self.link
        params = {"bvid": link.video} if link.video.startswith("BV") else {"aid": link.video[2:]}
        try:
            detail = self.api("web-interface/view/detail", **params)
        except Temporary:
            detail = {}
        data = detail.get("View") or self.api("web-interface/view", **params)
        pages = data["pages"]
        if link.part > len(pages):
            raise Problem(f"该视频只有 {len(pages)} 个分 P，请检查链接。")
        page = pages[link.part - 1]
        if (page.get("page") != link.part or (link.video.startswith("BV") and data["bvid"] != link.video)
                or (link.video.startswith("av") and str(data["aid"]) != link.video[2:])):
            raise Problem("分 P 或视频标识不匹配，已停止。")
        self.link = parse_link(f'https://www.bilibili.com/video/{data["bvid"]}?p={link.part}')
        self.cid, self.aid = page["cid"], data["aid"]
        if data.get("is_upower_exclusive") or (data.get("rights") or {}).get("pay"):
            raise Problem("该视频限制访问，无法确认完整内容权限。")
        title = data.get("title") or ""
        if len(pages) > 1 and page.get("part"):
            title += f' · P{link.part} {page["part"]}'
        date = ""
        if data.get("pubdate"):
            zone = datetime.timezone(datetime.timedelta(hours=8))
            date = datetime.datetime.fromtimestamp(data["pubdate"], zone).date().isoformat()
        tags = tuple(t["tag_name"] for t in detail.get("Tags") or [] if t.get("tag_name"))
        return Video(self.link, title, (data.get("owner") or {}).get("name"), date, tags,
                     page.get("duration") or 0, len(pages) > 1)

    def tracks(self):
        obj = self.api("player/wbi/v2", aid=self.aid, cid=self.cid)
        if obj.get("need_login_subtitle"):
            raise Problem("B 站要求登录才能获取字幕。若原视频音频公开，可勾选强制重新转写后重试。")
        if not isinstance(obj.get("subtitle"), dict):
            raise Temporary("B 站未返回字幕信息，请稍后重试。")
        result = []
        for sub in obj["subtitle"].get("subtitles") or []:
            lang = sub.get("lan") or ""
            if sub.get("ai_type") == 1 or "翻译" in (sub.get("lan_doc") or ""):
                continue
            url = sub.get("subtitle_url")
            if not url:
                raise Problem("平台未提供可访问的字幕地址，请检查权限。")
            result.append(Track(lang, lang.startswith("ai-") or bool(sub.get("ai_status")),
                                "json", "https:" + url if url.startswith("//") else url))
        return result

    def select_audio(self, wanted=""):
        data = self.api("player/playurl", bvid=self.link.video, cid=self.cid, fnval=16, fourk=0)
        if data.get("is_preview") or data.get("isPreview"):
            raise Problem("平台只允许试听，无法生成完整文稿。")
        choices = (data.get("dash") or {}).get("audio") or []
        if not choices:
            raise Problem("B 站未提供可访问的独立音频，请检查视频权限。")
        audio = min(choices, key=lambda a: abs(a.get("bandwidth", 0) - 96000))
        self.audio_url = audio.get("baseUrl") or audio.get("base_url")
        if not self.audio_url:
            raise Problem("音频地址无效。")
        return "分 P 原音轨"

    def audio(self, path, report):
        if not hasattr(self, "audio_url"):
            self.select_audio()
        download_audio(self.audio_url, ("bilivideo.com", "bilivideo.cn", "bilibili.com"), self.headers, path, report)


def source_for(link):
    return Youtube(link) if link.platform == "YouTube" else Bilibili(link)

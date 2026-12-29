"""只在工作进程内访问公开资源。"""
import time
from urllib.parse import urljoin, urlsplit

import requests

from .document import Problem, parse_link


class Temporary(Problem):
    pass


def public_request(url, **options):
    # 显式指定空认证，禁止 requests 自动读取本机 .netrc。
    return requests.get(url, auth=lambda request: request, **options)


def retry(action):
    for delay in (1, 3, None):
        try:
            return action()
        except (Temporary, requests.RequestException, TimeoutError) as exc:
            if delay is None:
                if isinstance(exc, Temporary):
                    raise
                raise Problem("网络连接失败，请检查网络后重试。") from None
            time.sleep(delay)


def checked(url, domains):
    u = urlsplit(url)
    if (u.scheme != "https" or not u.hostname or u.netloc.lower() != u.hostname
            or "\\" in url or not any(u.hostname == d or u.hostname.endswith("." + d) for d in domains)):
        raise Problem("平台返回了意外地址，已停止访问。")
    return url


def fetch(url, domains, headers=None):
    for _ in range(5):
        response = public_request(checked(url, domains), headers=headers, stream=True,
                                timeout=(10, 25), allow_redirects=False)
        if response.is_redirect:
            response.close()
            url = urljoin(url, response.headers["Location"])
            continue
        code = response.status_code
        if code == 200 or code == 206:
            return response
        response.close()
        if code in (401, 403, 451):
            raise Problem("平台拒绝访问，可能需要登录、授权或受地区限制。请到原视频确认。")
        if code in (412, 429) or code >= 500:
            raise Temporary("平台限流或服务暂时不可用，请稍后再试。")
        raise Problem(f"资源不可用（HTTP {code}），请确认视频是否公开。")
    raise Problem("跳转次数异常，已停止。")


def resolve(link):
    if link.platform != "b23":
        return link
    url = link.url
    for _ in range(4):
        with public_request(url, allow_redirects=False, stream=True, timeout=(8, 12)) as r:
            if r.status_code in (412, 429) or r.status_code >= 500:
                raise Temporary("短链接请求受限，请稍后再试。")
            if not r.is_redirect:
                break
            url = urljoin(url, r.headers["Location"])
            target = parse_link(url)
            if target.platform == "B站":
                return target
            if target.platform != "b23":
                break
            url = target.url
    raise Problem("无法确认短链接指向的 B 站视频，请粘贴完整 BV 地址。")


def read_small(url, domains, headers=None):
    with fetch(url, domains, headers) as r:
        buf = bytearray()
        for chunk in r.iter_content(65536):
            buf.extend(chunk)
            if len(buf) > 32 * 1024 * 1024:
                raise Problem("平台返回的数据异常大，已停止。")
        return bytes(buf)


def download_audio(url, domains, headers, path, report):
    # 对只响应部分字节的服务器继续请求，禁止把第一块当作完整音频。
    offset, total, validator = 0, None, None
    with path.open("wb") as out:
        while True:
            opts = dict(headers, **{"Accept-Encoding": "identity"})
            if offset:
                opts["Range"] = f"bytes={offset}-"
                if validator:
                    opts["If-Range"] = validator
            with fetch(url, domains, opts) as r:
                tag = r.headers.get("ETag") or r.headers.get("Last-Modified")
                if offset and validator and validator != tag:
                    raise Temporary("下载期间音频发生变化，请重试。")
                validator = tag
                if r.headers.get("Content-Type", "").startswith(("text/", "application/json")):
                    raise Problem("无法读取完整音频，请检查原视频权限。")
                if r.status_code == 206:
                    import re
                    m = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", r.headers.get("Content-Range", ""))
                    if not m or int(m[1]) != offset:
                        raise Temporary("平台返回音频不完整，请稍后重试。")
                    if (total is not None and total != int(m[3])) or not offset <= int(m[2]) < int(m[3]):
                        raise Temporary("音频分段总量或范围不一致。")
                    total, expected = int(m[3]), int(m[2])+1
                elif offset:
                    raise Temporary("音频分段下载失败，请重试。")
                else:
                    total = int(r.headers.get("Content-Length", 0))
                    expected = total
                start = offset
                last = -1
                for chunk in r.iter_content(262144):
                    out.write(chunk)
                    offset += len(chunk)
                    if total and (pct := offset * 100 // total) != last:
                        report(f"获取音频  {pct}%")
                        last = pct
                if offset == start or (expected and offset != expected):
                    raise Temporary("音频数据异常，请稍后重试。")
                if not total or offset == total:
                    return
                if r.status_code != 206:
                    raise Temporary("音频传输中断，请重试。")

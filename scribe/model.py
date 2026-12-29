"""版本化资产、只读关联与可回滚的目录安装。"""
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tarfile
import tempfile
import threading
import uuid
import zipfile
from pathlib import Path

from .document import ModelNeeded, Problem

HERE = Path(__file__).resolve().parent


def data_directory(root):
    """源码以启动脚本为基准，便携版以启动器为基准，与工作目录无关。"""
    if root.name == "app" and (root.parent / "VideoScribe.exe").is_file():
        root = root.parent
    return root / "data"


LEGACY_HOME = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "VideoScribe"
HOME = Path(os.environ.get("VIDEOSCRIBE_DATA_DIR") or data_directory(HERE.parent))
if not HOME.is_absolute():
    raise ValueError("数据目录必须使用绝对路径。")
MODEL = HOME / "models" / "sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25"
CUSTOM = os.getenv("VIDEOSCRIBE_MODEL")
ORT = f"ort{sys.version_info.major}{sys.version_info.minor}"
CAT = json.loads((HERE / "catalog.json").read_text("utf8"))
CAT["sense"] = dict(name="SenseVoice", precision="INT8", engine="sense", files=[], devices=["cpu"],
                    version="外部模型", limit=18, license="自备", languages=["多语自动"])
MODELS = ("q06", "q17", "g06", "g17", "sense")
COMPONENTS = tuple(x for x in ("vk", "cu", ORT) if x in CAT)
LOCK = threading.RLock()
PREFS = dict(model="auto", device="auto", preference="auto", storage=str(HOME/"models"),
             temp=str(HOME/"work"), components=str(HOME/"components"), terms="", audio="", subtitle="")
DOMAINS = ("github.com", "githubusercontent.com", "huggingface.co", "hf.co", "files.pythonhosted.org")


def _write_config(target, content, *, replace):
    """同目录暂存。导入旧配置时，即使并行启动也不替换已有文件。"""
    tmp = tempfile.NamedTemporaryFile("w", dir=target.parent, delete=False, encoding="utf8")
    draft = Path(tmp.name)
    try:
        with tmp:
            tmp.write(content)
        if replace:
            draft.replace(target)
        else:
            try:
                if os.name == "nt":
                    draft.rename(target)
                else:
                    os.link(draft, target)
            except FileExistsError:
                pass
    finally:
        draft.unlink(missing_ok=True)


def initialize_data():
    """只在桌面入口执行。旧配置只读，已有本地设置优先。"""
    for path in (HOME, HOME/"文稿", HOME/"models", HOME/"components", HOME/"work",
                 HOME/"settings.json", HOME/"folder.txt"):
        if path.resolve() != path:
            raise OSError("默认数据路径含重定向。")
    HOME.mkdir(parents=True, exist_ok=True)
    if HOME == LEGACY_HOME or os.environ.get("VIDEOSCRIBE_DATA_DIR"):
        return
    for name in ("settings.json", "folder.txt"):
        source, target = LEGACY_HOME/name, HOME/name
        if target.exists() or not source.is_file() or source.resolve() != source:
            continue
        try:
            content = source.read_text(encoding="utf8")
        except (OSError, UnicodeError):
            continue
        if name == "settings.json":
            try:
                data = json.loads(content)
            except ValueError:
                continue
            if not isinstance(data, dict) or not isinstance(data.get("defaults", {}), dict):
                continue
            # 保留旧资源的使用路径，不让两个程序目录同时拥有卸载权。
            data.pop("managed", None)
            defaults_old = data.get("defaults", {})
            for key, sub in (("storage", "models"), ("components", "components"), ("temp", "work")):
                if defaults_old.get(key) == str(LEGACY_HOME/sub):
                    defaults_old.pop(key)
            content = json.dumps(data, ensure_ascii=False)
        _write_config(target, content, replace=False)


def settings():
    try:
        return json.loads((HOME/"settings.json").read_text("utf8"))
    except (OSError, ValueError):
        return {}


def change(**items):
    with LOCK:
        HOME.mkdir(parents=True, exist_ok=True)
        data = settings()
        data.update(items)
        # 默认目录随程序移动，仅把用户指定的其他位置写入配置。
        if "defaults" in items:
            data["defaults"] = {k:v for k,v in items["defaults"].items()
                                if k not in ("storage","components","temp") or v != PREFS[k]}
        _write_config(HOME/"settings.json", json.dumps(data, ensure_ascii=False), replace=True)


def defaults():
    return {**PREFS, **settings().get("defaults", {})}


def expected(key):
    out = {}
    for entry in CAT[key]["files"]:
        if "extract" in entry:
            for dest, sha, size in entry["extract"].values():
                out[dest] = (sha, size)
        else:
            out[entry["target"]] = (entry["sha"], entry["size"])
    if key == "sense":
        out = {"model.int8.onnx": (None, None), "tokens.txt": (None, None)}
    return out


def title(key):
    spec = CAT.get(key)
    if not spec:
        return "自动选择" if key == "auto" else key
    return " ".join(filter(None, (spec["name"], spec["precision"], spec["engine"].upper() if key in MODELS else "")))


def sizes(key, source=None):
    if source:
        size = checked_source(key, source)["size"]
        return size, size, size * 2 + 64_000_000
    installed = sum(v[1] or 0 for v in expected(key).values())
    download = sum(f["size"] for f in CAT[key]["files"])
    return download, installed, installed + download + 64_000_000


def identify(folder):
    if (folder/"model.int8.onnx").is_file():
        return "sense"
    if (folder/"decoder.int8.onnx.data").is_file():
        return "q17"
    for k in ("g06", "g17"):
        if (folder / next(iter(expected(k)))).is_file():
            return k
    return "q06"


def local_model(folder):
    """手动导入按完整目录结构判断，不把任意目录猜成默认模型。"""
    folder = Path(folder).resolve()
    matches = []
    for key in MODELS:
        if key == "q06" and (folder/"decoder.int8.onnx.data").exists():
            continue
        if available(key, {key: str(folder)}):
            matches.append(key)
    if len(matches) > 1:
        raise Problem("目录中有多个模型，请为每个模型选择独立目录。")
    if not matches:
        raise Problem("未识别到完整模型。请选择 Qwen3-ASR 或 SenseVoice 的模型目录，保留权重和分词文件。")
    return matches[0]


def catalog_link(url):
    for key in MODELS:
        for item in CAT[key]["files"]:
            if url == item["url"]:
                return key
    return None


# 只允许取单个权重。用户不能指定解压路径、脚本、运行库或重定向目标。
GGUF_LINK = re.compile(
    r"https://huggingface\.co/([\w-]{1,96}/[\w.-]{1,96})/(?:blob|resolve)/"
    r"(main|[0-9a-f]{40})/(Qwen3-ASR-(0\.6|1\.7)B-Q8_0\.gguf)(?:\?download=true)?", re.ASCII)


def checked_source(key, source):
    if not isinstance(source, dict) or not isinstance(source.get("url"), str):
        raise Problem("外部权重来源无效。")
    match = GGUF_LINK.fullmatch(source["url"])
    if (key not in ("g06", "g17") or not match or match[2] == "main"
            or match[1].split("/")[1] in (".", "..") or match[3] not in expected(key)
            or type(source.get("size")) is not int or not 0 < source["size"] <= 4_000_000_000
            or not isinstance(source.get("sha"), str) or not re.fullmatch("[a-f0-9]{64}", source["sha"])):
        raise Problem("外部权重的版本、大小或校验信息无效。")
    return dict(url=source["url"], target=match[3], size=source["size"], sha=source["sha"])


def resolve_weight(url):
    """只读公开仓库元数据。安装前将 main 固定为具体提交和 LFS 摘要。"""
    from .network import read_small, retry
    match = GGUF_LINK.fullmatch(url)
    if not match or match[1].split("/")[1] in (".", ".."):
        raise Problem("请粘贴内置模型的来源链接，或 Hugging Face 上受支持的 Qwen3-ASR GGUF 文件链接。")
    repo, ref, name, size = match.groups()
    key = "g06" if size == "0.6" else "g17"
    api = f"https://huggingface.co/api/models/{repo}/revision/{ref}?blobs=true"
    try:
        data = json.loads(retry(lambda: read_small(api, ("huggingface.co",))))
        revision = data["sha"]
        if not re.fullmatch("[a-f0-9]{40}", revision) or ref not in ("main", revision):
            raise Problem("无法核对仓库版本。")
        lfs = next(f["lfs"] for f in data["siblings"] if f["rfilename"] == name)
        source = checked_source(key, dict(url=f"https://huggingface.co/{repo}/resolve/{revision}/{name}",
                                          size=lfs["size"], sha=lfs["sha256"]))
        return dict(key=key, source=source)
    except (ValueError, KeyError, TypeError, StopIteration):
        raise Problem("无法核对权重大小与 SHA-256，请检查公开文件链接。") from None


def download_source(path):
    return settings().get("downloads", {}).get(str(path))


def locations():
    result = {}
    if MODEL.is_dir():
        result["q06"] = str(MODEL)
    elif not os.environ.get("VIDEOSCRIBE_DATA_DIR"):
        old = LEGACY_HOME / "models" / MODEL.name
        if old.is_dir():
            result["q06"] = str(old)
    result.update(settings().get("paths", {}))
    if CUSTOM:
        result[identify(Path(CUSTOM))] = CUSTOM
    return result


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as fp:
        for b in iter(lambda: fp.read(2**20), b""):
            h.update(b)
    return h.hexdigest()


def verify(key, root, full=True, strict=True, source=None):
    root = Path(root).resolve()
    files = expected(key)
    if source:
        weight = checked_source(key, source)
        files = {weight["target"]: (weight["sha"], weight["size"])}
    for name, (sha, size) in files.items():
        if not strict and name in ("NOTICE", "LICENSE", "MODIFICATIONS.md"):
            continue
        p = root/name
        if not p.resolve().is_relative_to(root) or not p.is_file() or not p.stat().st_size:
            raise Problem(f"{title(key)} 文件缺失或路径异常：{name}")
        if strict and size and (p.stat().st_size != size or (full and digest(p) != sha)):
            raise Problem(f"{name} 不符合当前清单，请重新安装或关联正确版本。")
    return True


def available(key, paths):
    try:
        return bool(paths.get(key)) and verify(key, paths[key], False, key not in MODELS)
    except (OSError, Problem):
        return False


def ready():
    paths = locations()
    return any(available(k, paths) for k in MODELS)


def compatible(key, device, terms=""):
    return (device == "auto" or device.split(":")[0] in CAT[key]["devices"]) and not (terms and key == "sense")


def component(key, device):
    if CAT[key]["engine"] == "gguf":
        return "cu" if device.startswith("cuda:") else "vk"
    if device.startswith("cuda:"):
        return ORT
    return ""


def stamp(key, paths):
    h = hashlib.sha256()
    for name in expected(key):
        p = Path(paths[key])/name
        if p.exists():
            s = p.stat()
            h.update(f"{p}:{s.st_size}:{s.st_mtime_ns}".encode("utf8"))
    return h.hexdigest()


def key_order(cfg, paths):
    if cfg["model"] != "auto":
        return [cfg["model"]]
    if CUSTOM:
        return [identify(Path(CUSTOM))]
    order = ["q17","g17","q06","g06","sense"] if cfg["preference"] == "quality" else list(("q06","g06","q17","g17","sense"))
    scores = settings().get("bench", {})
    def rank(k):
        record = scores.get(k, {})
        valid = record and available(k,paths) and record.get("model") == stamp(k, paths) and record.get("ok")
        return (not valid or not record.get("accelerated"), record.get("seconds", 1e9) if valid and cfg["preference"] == "speed" else 0)
    return sorted(order, key=rank) if cfg["preference"] != "quality" else order


def plan(cfg):
    paths = locations()
    keys = [k for k in key_order(cfg, paths) if k in MODELS and compatible(k,cfg["device"],cfg.get("terms"))]
    if not keys:
        raise Problem("所选模型不支持此设备或术语，请更改本项设置。")
    for k in keys:
        dev = cfg["device"]
        if dev == "auto":
            dev = "cpu"
            bench = settings().get("bench", {}).get(k, {})
            if not cfg.get("cpu_only") and bench.get("accelerated") and available(k,paths):
                from .devices import confirmed
                if confirmed(k, bench, paths):
                    dev = bench["device"]
            if [k,dev] in cfg.get("suppressed",[]):
                dev="cpu"
        comp = component(k,dev)
        if available(k,paths) and (not comp or available(comp,paths)):
            source = download_source(paths[k])
            version = source["sha"][:12] if source else CAT[k]["version"]
            return dict(key=k, device=dev, path=paths[k], version=version, runtime=paths.get(comp,""),
                        cpu_runtime=paths.get(component(k,"cpu"),""), terms=cfg.get("terms",""),
                        automatic=cfg["device"]=="auto")
    if CUSTOM and cfg["model"]=="auto":
        raise Problem("环境变量指定的模型或配套组件不可用，请检查设置。")
    raise ModelNeeded("缺少可用模型或运行组件，安装并自检后可继续。")


def unpack(item, src, target):
    wanted = item["extract"]

    def copy(entry, stream):
        name, _, length = entry
        file = target/name
        if not file.resolve().is_relative_to(target.resolve()):
            raise Problem("清单含非法目标。")
        file.parent.mkdir(parents=True, exist_ok=True)
        with stream, file.open("xb") as out:
            shutil.copyfileobj(stream, out, 2**20)
        if file.stat().st_size != length:
            raise Problem("解压文件长度异常。")

    def guard(name, link):
        if link or "\\" in name or ":" in name or name.startswith("/") or ".." in name.split("/"):
            raise Problem("压缩包包含链接或非法路径，已拒绝。")
        return wanted.get(name.removeprefix("./"))

    if zipfile.is_zipfile(src):
        with zipfile.ZipFile(src) as z:
            for e in z.infolist():
                entry = guard(e.filename, stat.S_ISLNK(e.external_attr >> 16))
                if entry:
                    copy(entry,z.open(e))
    else:
        with tarfile.open(src,"r|*") as z:
            for e in z:
                entry = guard(e.name, not (e.isfile() or e.isdir()))
                if entry and e.isfile():
                    copy(entry,z.extractfile(e))


def install(key, work, report, cache=None, source=None):
    from .network import fetch, retry, Temporary
    if key not in CAT or not CAT[key]["files"]:
        raise Problem("此资产只支持本地关联。")
    total, _, peak = sizes(key, source)
    if shutil.disk_usage(work).free < peak:
        raise Problem(f"安装空间不足，请预留 {peak/1e9:.2f} GB。")
    target = work/"stage"
    target.mkdir()
    complete = 0
    files = [checked_source(key, source)] if source else CAT[key]["files"]
    for i,item in enumerate(files):
        tmp = work/f"part{i}"
        def receive():
            received, last = 0, -1
            with fetch(item["url"], ("huggingface.co", "hf.co") if source else DOMAINS) as response, tmp.open("wb") as out:
                for b in response.iter_content(512*1024):
                    received += len(b)
                    if received > item["size"]:
                        raise Problem("组件下载大小异常。")
                    out.write(b)
                    pct = (complete+received)*100//total
                    if pct != last:
                        report(f"下载 {title(key)}  {pct}%")
                        last = pct
            if received != item["size"]:
                raise Temporary("下载中断，请检查网络后重新安装。")
        if cache:
            tmp = cache[item["sha"]]
        else:
            retry(receive)
        report("核对下载内容")
        if digest(tmp) != item["sha"]:
            raise Problem("下载校验失败，原有版本保持不变。")
        if "extract" in item:
            report("解压已验证的组件")
            unpack(item,tmp,target)
        else:
            path=target/item["target"]
            path.parent.mkdir(exist_ok=True,parents=True)
            if cache:
                shutil.copyfile(tmp,path)
            else:
                tmp.rename(path)
        complete += item["size"]
    report("逐文件校验")
    verify(key, target, source=source)
    return target


def activate(key, stage, root, external=False, source=None):
    if source:
        source = checked_source(key, source)
    with LOCK:
        state = settings()
        paths = state.get("paths", {})
        managed = state.get("managed", {})
        if external:
            dest = stage.resolve()
        else:
            dest = root/("vs-"+key+"-"+uuid.uuid4().hex)
            stage.rename(dest)
            managed[str(dest)] = key
        old = paths.get(key)
        paths[key] = str(dest)
        previous = state.get("previous", {})
        if old and old != str(dest):
            previous[key] = old
        downloads = state.get("downloads", {})
        if source and not external:
            downloads[str(dest)] = source
        change(paths=paths, managed=managed, previous=previous, downloads=downloads)


def remove(key, folder):
    """仅删除由本应用登记且校验一致的文件。外部目录完全不动。"""
    with LOCK:
        state = settings()
        paths, managed = state.get("paths",{}), state.get("managed",{})
        prev = state.get("previous", {})
        downloads = state.get("downloads", {})
        path = Path(folder)
        if managed.get(folder) == key:
            if not path.name.startswith("vs-"+key+"-") or path.resolve()!=path:
                raise Problem("目录位置异常，无法安全移除。")
            verify(key,path,source=downloads.get(folder))
            for name in expected(key):
                (path/name).unlink()
            for sub in sorted({(path/n).parent for n in expected(key)},key=lambda p:-len(p.parts)):
                try:
                    sub.rmdir()
                except OSError:
                    pass
            managed.pop(folder)
            downloads.pop(folder, None)
        if paths.get(key)==folder:
            paths.pop(key)
        if prev.get(key)==folder:
            prev.pop(key)
        change(paths=paths,managed=managed,previous=prev,downloads=downloads)

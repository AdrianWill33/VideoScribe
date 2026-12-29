"""从项目根目录按明确清单创建源码迁移包，不遍历本机环境。"""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def sources():
    root = [
        ".gitignore", "AGENTS.md", "README.md", "PRD.md",
        "docs/ARCHITECTURE.md", "docs/VALIDATION.md",
        "requirements.txt", "requirements-win314.lock",
        "启动 VideoScribe.cmd", "修复依赖.cmd", "runtime.cmd", "start.pyw",
        "scribe/catalog.json", "scribe/VideoScribe.ico", "scribe/samples/cases.json",
    ]
    tools = [
        "Launcher.cs", "package.py", "source.py", "selfcheck.py", "prepare.ps1",
        "make_shortcut.ps1", "samples.ps1", "live.py", "real.py", "measure.py",
        "quality.py", "cuda_proof.py",
    ]
    paths = list(map(Path, root)) + [Path("tools", name) for name in tools]
    for directory, pattern in (("scribe", "*.py"), ("tests", "test_*.py")):
        paths.extend(sorted(Path(directory).glob(pattern)))
    cases = Path("scribe/samples/cases.json")
    for case in json.loads(cases.read_text("utf8")):
        if not case["id"].isidentifier():
            raise ValueError("Invalid sample id")
        paths.append(cases.with_name(case["id"] + ".wav"))
    for path in paths:
        if not path.is_file() or path.resolve() != Path.cwd() / path:
            raise ValueError(f"Missing or redirected source: {path}")
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("dist/VideoScribe-Source.zip"))
    archive = parser.parse_args().out
    checksum = archive.with_suffix(".sha256")
    if archive.suffix.lower() != ".zip" or archive.exists() or checksum.exists():
        parser.error("Choose an unused --out path ending in .zip")
    files = sources()
    archive.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(archive, "x", compression=ZIP_DEFLATED) as package:
        for path in files:
            package.write(path, Path("VideoScribe-Source") / path)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    with checksum.open("x", encoding="utf8") as stream:
        stream.write(f"{digest}  {archive.name}\n")
    print(archive, len(files), digest)


if __name__ == "__main__":
    main()

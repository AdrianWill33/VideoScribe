"""从干净的 python-build-standalone Windows 环境构建便携目录。"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

parser=argparse.ArgumentParser()
parser.add_argument("--runtime",type=Path,default=Path(".lab/python"))
parser.add_argument("--out",type=Path,default=Path("dist/VideoScribe-Release"))
parser.add_argument("--zip",action="store_true")
args=parser.parse_args()
root=args.out
archive=root.with_name(root.name+".zip")
checksum=archive.with_suffix(".sha256")
if any(p.exists() for p in ([root, archive, checksum] if args.zip else [root])):
    parser.error("Output exists. Choose a new --out directory, e.g. --out dist/VideoScribe-next")
if not (args.runtime/"pythonw.exe").is_file() or args.runtime.resolve() in root.resolve().parents:
    parser.error("Use a standalone Windows runtime and build outside it.")
compiler=Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
if not compiler.is_file():
    parser.error("Missing .NET Framework 4.x x64 compiler")
root.mkdir(parents=True)
app=root/"app"
app.mkdir()
rt=root/"runtime"
def copy_runtime():
    def ignore(folder,names):
        hidden={"__pycache__", "direct_url.json"}
        if Path(folder)==args.runtime/"Lib":
            hidden.add("ensurepip")
        if Path(folder)==args.runtime:
            hidden.update(("Scripts","include","libs"))
        if Path(folder).name=="site-packages":
            hidden.update(n for n in names if n=="pip" or n.startswith("pip-") or n.endswith(".whl"))
        return {n for n in names if n in hidden or n.endswith((".pdb",".pyc"))}
    shutil.copytree(args.runtime,rt,ignore=ignore)
copy_runtime()
source=Path("scribe")
cases=source/"samples/cases.json"
assets=[source/"catalog.json",source/"VideoScribe.ico",cases]
for case in json.loads(cases.read_text("utf8")):
    if not case["id"].isidentifier():
        parser.error("Invalid sample id")
    assets.append(cases.with_name(case["id"]+".wav"))
for path in [*source.glob("*.py"),*assets]:
    target=app/path
    target.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(path,target)
shutil.copyfile("start.pyw",app/"start.pyw")
shutil.copyfile("tools/selfcheck.py",app/"selfcheck.py")
for doc in ("README.md","requirements-win311.lock"):
    shutil.copyfile(doc,root/doc)
launcher=root/"VideoScribe.exe"
subprocess.run([str(compiler),"/nologo","/target:winexe","/platform:x64","/codepage:65001","/reference:System.Windows.Forms.dll",
                "/win32icon:"+str(Path("scribe/VideoScribe.ico").resolve()),"/out:"+str(launcher.resolve()),str(Path("tools/Launcher.cs").resolve())],check=True)
print("built",launcher,flush=True)
if args.zip:
    with zipfile.ZipFile(archive,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=5) as z:
        for p in sorted(root.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:z.write(p,p.relative_to(root.parent))
    h=hashlib.sha256()
    with archive.open("rb") as f:
        for chunk in iter(lambda:f.read(2**20),b""):h.update(chunk)
    with checksum.open("x",encoding="utf8") as stream:
        stream.write(h.hexdigest()+"  "+archive.name+"\n")
    print(archive.stat().st_size,h.hexdigest())

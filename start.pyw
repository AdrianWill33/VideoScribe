"""启动窗口。出错时只展示错误类型，避免泄露链接或用户文本。"""
import ctypes
import os
import subprocess
import sys
from pathlib import Path

try:
    sys.dont_write_bytecode = True
    if os.name == "nt":
        # 双击 .pyw 或使用旧快捷方式时，Windows 可能先调用系统 Python。
        script = Path(__file__).resolve()
        bundled = script.parent / ".lab" / "rc1-runtime"
        if (bundled / "pythonw.exe").is_file() and (bundled / "python.exe").is_file():
            if Path(sys.executable).parent.resolve() != bundled.resolve():
                env = os.environ.copy()
                for key in ("PYTHONHOME", "PYTHONPATH", "TCL_LIBRARY", "TK_LIBRARY"):
                    env.pop(key, None)
                subprocess.Popen([str(bundled / "pythonw.exe"), "-E", "-s", "-B", "-X", "utf8", str(script)],
                                 cwd=script.parent, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
                raise SystemExit
        lib = Path(sys.base_prefix) / "Library" / "bin"
        if lib.is_dir():
            base = Path(sys.base_prefix)
            os.environ["PATH"] = os.pathsep.join([str(base), str(lib), str(base / "DLLs"), os.getenv("PATH", "")])
            for name in ("tcl", "tk"):
                path = lib.parent / "lib" / (name + "8.6")
                if path.is_dir():
                    os.environ[name.upper() + "_LIBRARY"] = str(path)
            dll = os.add_dll_directory(str(lib))
        os.environ.pop("PYTHONHOME", None)
        os.environ.pop("PYTHONPATH", None)
        os.environ["PYTHONNOUSERSITE"] = "1"
    from scribe.app import main
    main()
except Exception as exc:
    if os.name != "nt":
        raise
    ctypes.windll.user32.MessageBoxW(None, f"启动失败（{type(exc).__name__}）。请重新完整解压程序包，源码版请运行「修复依赖」。",
                                    "VideoScribe", 16)

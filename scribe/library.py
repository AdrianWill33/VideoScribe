"""设置中的本地模型库。目录只读，安装、下载和推理仍使用现有任务管道。"""
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path
from queue import Empty, Queue

from .assets import package_keys, storage
from .document import Problem
from .jobs import Job, invoke
from .model import (CAT, COMPONENTS, CUSTOM, HOME, MODELS, ORT, available, catalog_link,
                    component, defaults, download_source, identify, local_model, locations,
                    remove, settings, sizes, stamp, title)
from .theme import FONT, colors as c
from .widgets import button, label, row


OPTIONS = {
    "q06": ("日常转写", "第一次使用可选这款，普通电脑就能运行。"),
    "q17": ("较大模型", "占用更多内存，可用短样比较转写效果。"),
    "g06": ("轻量显卡版", "适合试用显卡加速，也可用 CPU。"),
    "g17": ("大模型显卡版", "需要更多内存，支持显卡加速。"),
    "sense": ("本地导入", "选择含 model.int8.onnx 和 tokens.txt 的 SenseVoice 文件夹。"),
    "vk": ("通用引擎", "GGUF 需要此组件，支持 CPU 及 Vulkan 显卡。"),
    "cu": ("英伟达加速", "仅在 GGUF 使用 NVIDIA CUDA 时需要。"),
    ORT: ("英伟达加速", "仅在 ONNX 使用 NVIDIA CUDA 时需要。"),
}


def model_library(app, main, request_install):
    panel = tk.Frame(main, bg=c.PAPER)
    panel.pack(fill="both", expand=True)
    top = row(panel, pady=(0, 10))
    components = tk.BooleanVar(main, False)
    toggle = button(top, "运行组件", lambda: refresh(not components.get()), small=True, flat=True)
    toggle.pack(side="right")
    button(top, "导入文件夹", lambda: attempt(import_folder), small=True).pack(side="left")
    button(top, "从链接下载", lambda: download_page(), small=True).pack(side="left", padx=6)
    table = ttk.Treeview(panel, columns=("purpose", "name", "state"), show="headings",
                         height=5, selectmode="browse")
    for key, name, width in (("purpose", "用途", 112), ("name", "名称", 226), ("state", "状态", 102)):
        table.column(key, width=round(width * app.scale), minwidth=55)
        table.heading(key, text=name, anchor="w")
    table.pack(fill="x")
    detail = label(panel, "", 10, c.MUTED, justify="left")
    detail.pack(fill="x", pady=(14, 5))
    detail.bind("<Configure>", lambda e: detail.config(wraplength=max(200, e.width-6)))
    actions = row(panel, pady=6)

    def attempt(command):
        try:
            command()
        except (Problem, OSError) as error:
            detail.config(text=str(error), fg=c.WARN)

    def refresh(show_components=False):
        components.set(show_components)
        toggle.config(text="返回模型" if show_components else "运行组件")
        paths = locations()
        checks = settings().get("checks", {})
        table.delete(*table.get_children())
        rows = COMPONENTS if show_components else MODELS
        for key in rows:
            state = "未安装" if key != "sense" else "可导入"
            if key in paths:
                if not available(key, paths):
                    state = "文件不完整"
                elif checks.get(key, {}).get("stamp") == stamp(key, paths):
                    state = "可使用"
                else:
                    state = "待自检"
            name = CAT[key]["name"]
            if key in MODELS and key != "sense":
                name += "  " + CAT[key]["engine"].upper()
            table.insert("", "end", iid=key, values=(OPTIONS[key][0], name, state))
        first = next((k for k in rows if k in paths), rows[0])
        table.selection_set(first)
        table.focus(first)
        app.inspect()

    def install(key, link=None, source=None, migrate=None):
        if CUSTOM and key == identify(Path(CUSTOM)) and (link or source or migrate or not available(key, locations())):
            raise Problem("请先解除 VIDEOSCRIBE_MODEL 环境变量并重启。")
        paths = locations()
        if migrate:
            keys = [key]
            source = download_source(migrate)
        elif link:
            dep = component(key, "cpu")
            keys = [dep] if dep and not available(dep, paths) else []
        else:
            keys = package_keys(key, "cpu", paths)
            if source and key not in keys:
                keys.append(key)
        request_install(app, key, keys, source=source, link=link, migrate=migrate)
        if app.install_id:
            app.back()

    def import_folder():
        folder = filedialog.askdirectory(parent=main, title="选择可信的模型文件夹", mustexist=True)
        if folder:
            install(local_model(folder), link=str(Path(folder).resolve()))

    def discard(key, loc, owned):
        if app.install_id or any(not j.done or j.stage == "需要模型" for j in app.jobs.values()):
            raise Problem("请先处理或取消等待中的任务。")
        text = "卸载已管理的文件" if owned else "仅解除关联，原文件保留"
        if messagebox.askyesno("移除资源", f"{text}？依赖此资源的转写将不可用。\n{loc}",
                               parent=main, default="no"):
            remove(key, loc)
            refresh(components.get())

    def subpage():
        panel.pack_forget()
        view = tk.Frame(main, bg=c.PAPER)
        view.pack(fill="both", expand=True)
        def leave():
            view.destroy()
            panel.pack(fill="both", expand=True)
        button(view, "←  模型与组件", leave, small=True).pack(anchor="w", pady=(0, 12))
        return view

    def more(key, loc):
        view = subpage()
        area = tk.Text(view, wrap="char", width=1, bg=c.FIELD, fg=c.INK,
                       font=(FONT, 10), bd=0, padx=14, pady=12)
        area.pack(fill="both", expand=True)
        source = download_source(loc)
        spec = CAT[key]
        area.insert("end", title(key) + "\n" + str(loc or storage(key, defaults())) + "\n\n")
        size, used, peak = sizes(key, source)
        if size:
            area.insert("end", f"下载 {size/1e6:.1f} MB，安装 {used/1e6:.1f} MB，峰值 {peak/1e9:.2f} GB\n")
        if key in MODELS:
            area.insert("end", "设备  " + " / ".join(spec["devices"]) + "\n")
            area.insert("end", "语言  " + (" / ".join(spec["languages"]) or "未知") + "\n")
        if source:
            area.insert("end", "第三方权重，许可见来源仓库。\n")
        elif loc and loc not in settings().get("managed", {}) and key in MODELS:
            area.insert("end", "本地文件。下方如有下载清单，仅供对照。\n")
        else:
            area.insert("end", f"{spec['version']}   {spec['license']}\n")
        for item in ([source] if source else spec["files"]):
            area.insert("end", f"\n{item['url']}\nSHA-256  {item['sha']}\n")
        area.config(state="disabled")

    def download_page():
        view = subpage()
        label(view, "模型链接", 11, bold=True).pack(anchor="w")
        entry = ttk.Entry(view)
        entry.pack(fill="x", pady=8)
        entry.focus_set()
        label(view, "支持内置模型的来源链接，或 Hugging Face 公开仓库中的 Qwen3-ASR 0.6B / 1.7B Q8_0 GGUF 文件链接。",
              9, c.MUTED, justify="left", wraplength=410).pack(anchor="w")
        status = label(view, "", 9, c.MUTED, wraplength=410, justify="left")
        status.pack(fill="x", pady=10)
        results = Queue()
        job = Job(0, "", HOME, {})
        view.bind("<Destroy>", lambda e: job.cancel.set())
        view.bind("<Unmap>", lambda e: job.cancel.set())

        def finish(key, source=None):
            try:
                install(key, source=source)
            except (Problem, OSError) as error:
                status.config(text=str(error), fg=c.WARN)

        def poll():
            try:
                result = results.get_nowait()
            except Empty:
                view.after(100, poll)
                return
            entry.config(state="normal")
            check.config(state="normal")
            status.config(text="")
            if job.cancel.is_set():
                return
            if isinstance(result, str):
                status.config(text=result, fg=c.WARN)
            else:
                finish(**result)

        def check_link():
            url = entry.get().strip()
            key = catalog_link(url)
            if key:
                finish(key)
                return
            job.cancel.clear()
            check.config(state="disabled")
            entry.config(state="disabled")
            status.config(text="正在核对文件信息…", fg=c.MUTED)
            def lookup():
                try:
                    data = invoke(dict(mode="weight_info", url=url, work=str(HOME)), job, lambda e: None)
                    results.put(data["info"])
                except Problem as error:
                    results.put(str(error))
                except Exception:
                    results.put("无法读取模型信息，请检查公开链接。")
            threading.Thread(target=lookup, daemon=True).start()
            view.after(100, poll)

        check = button(view, "检查链接", check_link, True)
        check.pack(anchor="w")

    def picked(event):
        if not table.selection():
            return
        key = table.selection()[0]
        paths, state = locations(), settings()
        loc = paths.get(key)
        ready = available(key, paths)
        info = OPTIONS[key][1]
        if not ready and key != "sense":
            total = sum(sizes(k)[0] for k in package_keys(key, "cpu", paths))
            info += f"  下载约 {total/1e6:,.0f} MB"
        detail.config(text=info, fg=c.MUTED)
        for child in actions.winfo_children():
            child.destroy()

        def add(name, command, primary=False):
            button(actions, name, lambda: attempt(command), primary=primary, small=True).pack(side="left", padx=2)

        if not ready and key == "sense":
            add("选择文件夹", import_folder, True)
        else:
            add("自检" if ready else "下载安装", lambda: install(key), True)
        if loc and state.get("paths", {}).get(key) == loc and not (CUSTOM and identify(Path(CUSTOM)) == key):
            owned = state.get("managed", {}).get(loc) == key
            add("卸载" if owned else "解除关联", lambda: discard(key, loc, owned))
            if owned:
                add("迁移", lambda: install(key, migrate=loc))
            if key in state.get("previous", {}):
                add("回滚", lambda: install(key, link=state["previous"][key]))
        button(actions, "来源与校验", lambda: more(key, loc), small=True, flat=True).pack(side="right")

    table.bind("<<TreeviewSelect>>", picked)
    refresh()

import ctypes
import os
import queue
import re
import sys
import tempfile
import tkinter as tk
from collections import Counter
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from .document import Problem, line, read_export, parse_link
from .intake import describe, inspect_input
from .jobs import Job, Scheduler, WAITING
from .model import CUSTOM, HOME, ready, defaults, change, compatible, key_order, locations, initialize_data
from .center import center, options, request_install, trial_result, details
from .assets import package_keys
from .reader import Reader
from .theme import FONT, colors as c, Appearance
from .widgets import brand, button, clock, copy_text, label, row


LANGUAGES = {"自动判断": "", "中文": "zh", "英语": "en", "日语": "ja", "韩语": "ko", "粤语": "yue"}
PREF = HOME / "folder.txt"
TITLE = "VideoScribe  ·  视频文稿采集器"


def initial_folder():
    try:
        folder = Path(PREF.read_text(encoding="utf-8").strip())
        if folder.is_absolute() and folder.is_dir() and os.access(folder, os.W_OK):
            return folder
    except (OSError, ValueError):
        pass
    return HOME / "文稿"


def make_job(entry, folder, batch, force=False, lang=""):
    job = Job(entry.number, entry.raw, folder, batch, force, lang, title=entry.title)
    if entry.error:
        job.invalid, job.stage, job.error = True, "失败", entry.error
    else:
        job.platform = "YouTube" if entry.link.platform == "YouTube" else "B站"
    return job


class App:
    def __init__(self, root):
        self.root, self.scheduler = root, Scheduler()
        self.jobs, self.closing, self.counter = {}, False, 0
        self.install_id = None
        self.batch_config = defaults()
        self.batch_custom = False
        self.filter = tk.StringVar(value="全部")
        self.edit_timer = self.notice_timer = None
        self.folder = initial_folder()
        self.force = tk.BooleanVar()
        self.lang = tk.StringVar(value="自动判断")
        self.root.title(TITLE)
        # 低分辨率或较高系统缩放下留出任务和操作区。
        scale = min(root.winfo_fpixels("1i") / 96, root.winfo_screenheight() / 675,
                    root.winfo_screenwidth() / 800)
        root.tk.call("tk", "scaling", scale * 96 / 72)
        self.scale = scale
        self.appearance = root.appearance = Appearance(root, scale)
        prefs = self.appearance.prefs
        root.configure(bg=c.BG)
        max_w, max_h = root.winfo_screenwidth() - 32, root.winfo_screenheight() - 75
        min_w, min_h = min(max_w, round(765*scale)), min(max_h, round(610*scale))
        width = max(min_w, min(prefs.get("width", round(956*scale)), max_w))
        height = max(min_h, min(prefs.get("height", round(720*scale)), max_h))
        root.geometry(f"{width}x{height}")
        root.minsize(min_w, min_h)
        if prefs.get("maximized") and root.state() != "withdrawn":
            root.state("zoomed")
        root.option_add("*Font", (FONT, 10))
        self.compact = height < 680 * scale
        self.page = None
        self.home = tk.Frame(root, bg=c.BG)
        self.home.pack(fill="both", expand=True)
        head = row(self.home, padx=22, pady=(10 if self.compact else 16, 12))
        brand(head, scale)
        label(head, "VideoScribe", 16, c.INK, True).pack(side="left")
        self.model_btn = button(head, "设置", lambda: center(self), small=True)
        self.model_btn.pack(side="right")
        button(head, "打开旧稿", self.open_saved, small=True, flat=True).pack(side="right", padx=8)
        self.build_input()
        self.build_tasks(scale, width)
        self.input.focus_set()
        self.inspect()
        self.refresh()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Control-l>", self.focus_input)
        root.bind("<Control-Return>", self.submit)
        root.after(140, self.poll)
        root.after(1000, self.tick)
        root.bind("<Control-o>", self.open_saved)
        root.bind("<Control-comma>", lambda e: center(self) if self.page is None else None)
        root.bind("<Escape>", self.back)
        root.bind("<<AppearanceChanged>>", self.color_states)
        self.color_states()

    def show_page(self, name):
        if self.page is not None:
            self.page.destroy()
        self.home.pack_forget()
        self.page = tk.Frame(self.root, bg=c.BG)
        self.page.pack(fill="both", expand=True)
        bar = row(self.page, padx=18, pady=12)
        back = button(bar, "←  返回", self.back, small=True)
        back.pack(side="left")
        label(bar, name, 13, c.INK, True).pack(side="left", padx=14)
        back.focus_set()
        return self.page

    def back(self, event=None):
        if self.page is None:
            return
        self.page.destroy()
        self.page = None
        self.home.pack(fill="both", expand=True)
        self.refresh()
        (self.input if self.card.winfo_manager() else self.tree).focus_set()
        return "break"

    def color_states(self, event=None):
        for tag in WAITING:
            self.tree.tag_configure(tag, foreground=c.AMBER)
        self.tree.tag_configure("失败", foreground=c.WARN)
        for tag in ("已取消", "已跳过"):
            self.tree.tag_configure(tag, foreground=c.MUTED)



    def build_input(self):
        card = self.card = tk.Frame(self.home, bg=c.PAPER, padx=16, pady=12,
                                    highlightthickness=1, highlightbackground=c.EDGE)
        card.pack(fill="x", padx=22)
        bar = row(card, pady=(0, 6))
        label(bar, "视频链接", 11, c.INK, True).pack(side="left")
        button(bar, "清空", lambda: self.input.delete("1.0", "end"), small=True, flat=True).pack(side="right")
        button(bar, "粘贴", self.paste, small=True).pack(side="right")
        box = row(card)
        self.input = tk.Text(box, height=3, wrap="none", font=(FONT, 10),
                             width=1, undo=True, bg=c.FIELD, fg=c.INK, relief="flat", padx=10, pady=7,
                             highlightthickness=1, highlightbackground=c.EDGE, highlightcolor=c.TEAL)
        self.input.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(box, command=self.input.yview)
        scroll.pack(side="right", fill="y")
        self.input.configure(yscrollcommand=scroll.set)
        self.input.tag_configure("bad", background=c.BAD, foreground=c.WARN)
        self.input.tag_configure("dup", foreground=c.MUTED, background=c.SOFT)
        self.input.bind("<<Modified>>", self.edited)
        self.input.bind("<Control-Return>", self.submit)
        self.input.bind("<Control-a>", self.focus_input)
        menu = tk.Menu(self.input, tearoff=False, bg=c.PAPER, fg=c.INK,
                       activebackground=c.TINT, activeforeground=c.INK)
        for caption, event in [("粘贴", "<<Paste>>"), ("复制", "<<Copy>>"), ("剪切", "<<Cut>>")]:
            menu.add_command(label=caption, command=lambda e=event: self.input.event_generate(e))
        self.input.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))
        tips = row(card, pady=(4, 5))
        label(tips, "Ctrl + Enter  提取", 9, c.MUTED).pack(side="right")
        self.feedback = label(tips, "", 9, c.MUTED, cursor="hand2")
        self.feedback.pack(side="left", expand=True, fill="x")
        self.feedback.bind("<Button-1>", self.jump_error)
        actions = row(card, pady=(3, 0))
        self.go = button(actions, "  提取文稿  ", self.submit, True)
        self.go.pack(side="right")
        self.batch_btn = button(actions, "本批设置", lambda: options(self), small=True)
        self.batch_btn.pack(side="right", padx=(12, 10))
        location = label(actions, "保存到  ", 9, c.MUTED, cursor="hand2")
        location.pack(side="left")
        location.bind("<Button-1>", lambda e: self.open_folder())
        button(actions, "更改", self.choose, small=True, flat=True).pack(side="right")
        self.where = tk.Entry(actions, relief="flat", readonlybackground=c.PAPER, fg=c.INK,
                              font=(FONT, 9), cursor="hand2", width=10)
        self.where.pack(side="left", expand=True, fill="x")
        self.where.bind("<Button-1>", lambda e: self.open_folder())
        self.where.bind("<Return>", lambda e: self.open_folder())
        self.show_folder()

    def build_tasks(self, scale, width):
        bar = self.toolbar = row(self.home, padx=22, pady=(8 if self.compact else 15, 7))
        label(bar, "提取队列", 11, c.INK, True).pack(side="left")
        self.clear_btn = button(bar, "清除已结束", self.clear_done, small=True, flat=True)
        self.retry_all_btn = button(bar, "重试失败项", self.retry_all, small=True, flat=True)
        selector=ttk.Combobox(bar,textvariable=self.filter,state="readonly",width=8,
                              values=["全部","进行中","待处理","失败","已完成","已跳过","已取消"])
        selector.pack(side="left",padx=6)
        selector.bind("<<ComboboxSelected>>",lambda e:self.apply_filter())
        self.fold=button(bar,"收起输入",self.toggle_input,small=True,flat=True)
        self.fold.pack(side="left")
        self.stats=label(self.home,"",9,c.MUTED)
        self.stats.pack(fill="x",padx=22)
        self.footer = tk.Frame(self.home, bg=c.BG)
        self.footer.pack(side="bottom", fill="x", padx=22, pady=(5, 12))
        self.progress_slot = tk.Frame(self.footer, bg=c.BG, height=7)
        self.progress = ttk.Progressbar(self.progress_slot, maximum=100)
        self.actions = tk.Frame(self.footer, bg=c.BG)
        self.actions.pack(side="bottom", fill="x", pady=(6, 0))
        self.detail = label(self.footer, "", 9, c.MUTED, justify="left", wraplength=width-64)
        self.detail.pack(fill="x")
        self.progress_slot.pack(fill="x")
        self.footer.bind("<Configure>", lambda e: self.detail.configure(wraplength=max(e.width-6, 200)))
        self.buttons = {
            "取消任务": self.cancel, "重试": self.retry, "修改链接": self.retry, "重新排队": self.retry,
            "安装并继续": self.model_action, "继续提取": self.retry,
            "打开文件": self.open_file, "所在目录": lambda: self.open_file(True),
            "复制正文": self.copy_body, "阅读文稿": self.read,
        }
        self.buttons.update({"设置重试":self.edit_item,"仅更改此项":self.edit_item,"选择":self.edit_item,
                             "重新转写另存":lambda:self.edit_item(True),"设备详情":self.device_details,
                             "查看预览":self.preview,"换目录保存":self.resave,"放弃结果":self.discard,
                             "查看原任务":self.original,"查看对比":lambda:trial_result(self,self.selected()),
                             "查看原页":self.original_page,"改用 CPU":self.use_cpu})
        self.buttons = {name: button(self.actions, name, action,
                                    name in ("阅读文稿", "安装并继续", "重试", "继续提取", "修改链接"),
                                    small=True)
                        for name, action in self.buttons.items()}
        self.visible_actions = None
        self.notice = label(self.actions, "", 9, c.TEAL)
        self.table = tk.Frame(self.home, bg=c.PAPER, highlightthickness=1, highlightbackground=c.EDGE)
        self.table.pack(fill="both", expand=True, padx=22)
        tree = self.tree = ttk.Treeview(self.table, show="headings", selectmode="browse", height=3,
                                       columns=("line", "platform", "title", "origin", "state"))
        for col, heading, w in [("line", "行号", 53), ("platform", "平台", 84), ("title", "视频", 140),
                                ("origin", "文字来源", 140), ("state", "状态", 198)]:
            tree.heading(col, text=heading, anchor="w")
            tree.column(col, width=int(w * scale), minwidth=40, stretch=col == "title")
        scroll = ttk.Scrollbar(self.table, command=tree.yview)
        scroll.pack(side="right", fill="y")
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(fill="both", expand=True)
        tree.bind("<<TreeviewSelect>>", self.detail_update)
        tree.bind("<Double-1>", self.default_action)
        tree.bind("<Return>", self.default_action)
        self.empty = tk.Frame(self.table, bg=c.PAPER)
        center = tk.Frame(self.empty, bg=c.PAPER)
        center.place(relx=.5, rely=.5, anchor="center")
        label(center, "暂无任务", 11, c.MUTED).pack()
        button(center, "查看文稿示例", self.example, flat=True).pack(pady=(6, 0))

    def focus_input(self, event=None):
        if self.page is not None: return
        if not self.card.winfo_manager():self.toggle_input()
        self.input.focus_set()
        self.input.tag_add("sel", "1.0", "end-1c")
        return "break"

    def paste(self):
        try:
            value = self.root.clipboard_get().strip()
        except tk.TclError:
            value = ""
        if not value:
            self.feedback.config(text="剪贴板里没有文字，请先复制视频链接。", fg=c.WARN)
            return
        if self.input.get("1.0", "end-1c") and not self.input.get("end-2c", "end-1c") == "\n":
            value = "\n" + value
        self.input.edit_separator()
        self.input.insert("end", value)
        self.input.mark_set("insert", "end-1c")
        self.input.see("end")
        self.input.focus_set()

    def edited(self, event=None):
        if self.input.edit_modified():
            self.input.edit_modified(False)
            if self.edit_timer:
                self.root.after_cancel(self.edit_timer)
            self.edit_timer = self.root.after(140, self.inspect)

    def inspect(self):
        if self.edit_timer:
            self.root.after_cancel(self.edit_timer)
            self.edit_timer = None
        entries = inspect_input(self.input.get("1.0", "end-1c"))
        for tag in ("bad", "dup"):
            self.input.tag_remove(tag, "1.0", "end")
        for e in entries:
            if e.error or e.repeated:
                self.input.tag_add("bad" if e.error else "dup", f"{e.number}.0", f"{e.number}.end")
        self.bad = next((e for e in entries if e.error), None)
        summary = describe(entries) if entries else "YouTube / B 站，每行一条"
        if self.current_lang():
            summary = self.lang.get() + "字幕  ·  " + summary
        if self.force.get():
            summary = ("强制转写，将获取音频" if ready() else "强制转写，将获取音频，需安装模型") + ("   ·   " + summary if entries else "")
        self.feedback.config(text=summary, fg=c.WARN if self.bad or self.force.get() else c.MUTED)
        enabled = any(e.link for e in entries)
        self.go.config(state="normal" if enabled else "disabled", bg=c.ACTION if enabled else c.SOFT,
                       cursor="hand2" if enabled else "arrow")
        return entries

    def jump_error(self, event=None):
        if self.bad:
            self.input.see(f"{self.bad.number}.0")
            self.input.mark_set("insert", f"{self.bad.number}.0")
            self.input.focus_set()
            self.feedback.config(text=f"第 {self.bad.number} 行   {self.bad.error}", fg=c.WARN)

    def show_folder(self):
        self.where.configure(state="normal")
        self.where.delete(0, "end")
        self.where.insert(0, str(self.folder))
        self.where.xview_moveto(1)
        self.where.configure(state="readonly")

    def choose(self):
        folder = filedialog.askdirectory(initialdir=str(self.folder if self.folder.exists() else HOME))
        if folder:
            try:
                with tempfile.TemporaryFile(dir=folder):
                    pass
                HOME.mkdir(exist_ok=True, parents=True)
                PREF.write_text(folder, encoding="utf-8")
            except OSError:
                messagebox.showerror("保存位置不可写", "请换一个有写入权限的本机目录。")
                return
            self.folder = Path(folder)
            self.show_folder()

    def open_folder(self):
        try:
            self.folder.mkdir(exist_ok=True, parents=True)
            os.startfile(str(self.folder))
        except OSError:
            messagebox.showerror("打开失败", "无法打开这个目录，请点击「更改」选择其他位置。")


    def current_lang(self):
        return LANGUAGES[self.lang.get()]

    def toggle_input(self):
        if self.card.winfo_manager():
            self.card.pack_forget()
            self.fold.config(text="展开输入")
        else:
            self.card.pack(before=self.toolbar,fill="x",padx=22)
            self.fold.config(text="收起输入")
            self.input.focus_set()

    def background(self,cfg,title):
        if self.install_id:
            self.select(self.install_id)
            return
        j=Job(0,"",self.folder,{},install=True,title=title,config=cfg)
        self.add(j)
        self.install_id=j.uid
        self.refresh()

    def model_action(self):
        j=self.selected()
        if self.install_id:
            self.select(self.install_id)
            return
        if not j or j.stage!="需要模型":
            center(self, "模型与组件")
            return
        paths=locations()
        device=j.config["device"]
        keys=[k for k in key_order(j.config,paths) if compatible(k,device,j.config["terms"])]
        if not keys or keys[0]=="sense" or (CUSTOM and j.config["model"]=="auto"):
            center(self, "模型与组件")
            return
        k=next((k for k in keys if k in paths),keys[0])
        packages=package_keys(k,device,paths)
        if not packages:
            self.retry()
            return
        request_install(self,k,packages,device=device if device!="auto" else "cpu")

    def submit(self,event=None):
        if self.closing or self.page is not None:return "break"
        entries=self.inspect()
        if not entries or not any(e.link for e in entries):
            self.jump_error()
            return "break"
        batch={}
        added=[]
        active=[j for j in self.jobs.values() if not j.install and (not j.done or j.stage in WAITING)]
        for e in entries:
            j=make_job(e,self.folder,batch,self.force.get(),self.current_lang())
            j.config=dict(self.batch_config)
            for old in active:
                if (j.force,j.language,j.folder,j.config)!=(old.force,old.language,old.folder,old.config):continue
                key=old.identity or parse_link(old.url).key
                j.seen[key]=old.number
                j.predecessors.append(old)
            if e.repeated:
                j.stage,j.hint="已跳过",f"与本批第 {e.repeated} 行重复"
                j.duplicate=next(t.uid for t in added if t.number==e.repeated)
            elif e.link and e.link.key in j.seen:
                j.stage,j.hint="已跳过","相同视频和设置的任务仍在队列中"
                j.duplicate=next(t.uid for t in active if (t.identity or parse_link(t.url).key)==e.link.key)
            self.add(j)
            added.append(j)
        self.filter.set("全部")
        self.apply_filter()
        self.select(next((j.uid for j in added if not j.done),added[0].uid))
        self.input.delete("1.0","end")
        self.input.edit_separator()
        self.batch_config=defaults()
        self.batch_custom=False
        self.lang.set("自动判断")
        self.force.set(False)
        if self.appearance.prefs["fold"] and self.card.winfo_manager():
            self.toggle_input()
            self.tree.focus_set()
        self.inspect()
        self.refresh()
        return "break"

    def add(self,j,replace=None):
        if j.done:j.predecessors.clear()
        if replace is None:
            self.counter+=1
            j.uid=str(self.counter)
            self.tree.insert("","end",iid=j.uid)
        else:
            replace.active=False
            replace.cancel.set()
            j.uid=replace.uid
            j.attempt=replace.attempt+1
        self.jobs[j.uid]=j
        self.draw(j)
        if not j.done:
            (self.scheduler.installs if j.install else self.scheduler.pending).put(j)

    def select(self,uid):
        if uid not in self.jobs:return
        if not self.shown(self.jobs[uid]):
            self.filter.set("全部")
            self.apply_filter()
        self.tree.selection_set(uid)
        self.tree.focus(uid)
        self.tree.see(uid)

    def selected(self):
        items=self.tree.selection()
        return self.jobs.get(items[0]) if items else None

    def cancel(self):
        j=self.selected()
        if not j:return
        if j.install and not messagebox.askyesno("取消后台操作",f"取消后将有 {len(j.config.get('resume',[]))} 项继续等待，其他任务不受影响。"):
            return
        if j.stage=="保存失败，结果暂存" and j.body:return
        if j.stage in WAITING:
            j.stage,j.error,j.hint="已取消","",""
        elif not j.done:
            j.cancel.set()
            if j.stage=="等待":j.stage="已取消"
        self.draw(j)
        self.refresh()

    def override(self,old,cfg,force,language,new=False):
        if self.jobs.get(old.uid) is not old or not new and old.stage not in ("需要选择","覆盖存疑","需要模型","失败","已取消","等待"):
            messagebox.showinfo("任务状态已改变","请重新选择任务后操作。")
            return
        j=Job(old.number,old.url,old.folder,{} if new else old.batch,force,language,
              title=old.title,platform=old.platform,identity=old.identity,config=dict(cfg))
        self.add(j,None if new else old)
        self.select(j.uid)
        self.refresh()

    def edit_item(self,new=False):
        if self.selected():options(self,self.selected(),new)

    def use_cpu(self):
        j=self.selected()
        if j:self.override(j,dict(j.config,device="cpu"),j.force,j.language)

    def requeue(self,old):
        if old.invalid:
            url=simpledialog.askstring("修改链接",f"请修正第 {old.number} 行的视频地址",initialvalue=old.url,parent=self.root)
            if not url:return
            entries=inspect_input(url)
            if len(entries)!=1 or entries[0].error:
                messagebox.showerror("链接无效","请粘贴一条有效的视频链接。")
                return
            old.url,old.title=entries[0].raw,entries[0].title
            old.platform="YouTube" if entries[0].link.platform=="YouTube" else "B站"
        j=Job(old.number,old.url,old.folder,old.batch,old.force,old.language,
              title=old.title,platform=old.platform,identity=old.identity,config=dict(old.config))
        self.add(j,old)

    def retry(self):
        j=self.selected()
        if not j or j.stage not in ("失败","已取消","需要模型"):return
        if j.install:
            center(self, "模型与组件")
            return
        self.requeue(j)
        self.refresh()

    def retry_all(self):
        for j in list(self.jobs.values()):
            if j.stage=="失败" and not j.install and not j.invalid:self.requeue(j)
        self.refresh()

    def resave(self):
        old=self.selected()
        path=filedialog.askdirectory(parent=self.root,title="选择本次另存目录")
        if not path or not old:return
        j=Job(old.number,old.url,Path(path),old.batch,old.force,old.language,config=old.config,
              title=old.title,identity=old.identity,video=old.video,platform=old.platform,
              origin=old.origin,body=old.body,metrics=old.metrics,saving=True)
        self.add(j,old)
        self.refresh()

    def discard(self):
        j=self.selected()
        if j and messagebox.askyesno("放弃暂存","确定清除这份还没有保存的正文吗？"):
            j.body=""
            self.cancel()

    def original(self):
        j=self.selected()
        if j and j.duplicate in self.jobs:self.select(j.duplicate)

    def original_page(self):
        import webbrowser
        j=self.selected()
        if j:webbrowser.open(j.video.link.url if j.video else parse_link(j.url).url)

    def device_details(self):
        j=self.selected()
        if not j:return
        msg=details(j.metrics) if j.metrics else j.engine+" "+j.requested+" · 实际执行待确认"
        messagebox.showinfo("本次识别",msg+"\n"+j.fallback+"\n"+j.track)

    def preview(self):
        j=self.selected()
        if not j:return
        w=tk.Toplevel(self.root, bg=c.BG)
        w.title("预览，尚未保存")
        box=tk.Text(w,bg=c.PAPER,fg=c.INK,height=10,width=56,wrap="char",font=(FONT,11),padx=14,pady=12)
        box.pack(fill="both",expand=True)
        button(w,"回到最新",lambda:box.see("end")).pack(pady=8)
        last=None
        def poll():
            nonlocal last
            if self.jobs.get(j.uid) is not j or j.done or j.cancel.is_set():
                w.destroy()
                return
            if last!=j.preview:
                follow=box.yview()[1]>.99
                old=box.yview()[0]
                box.config(state="normal")
                box.delete("1.0","end")
                box.insert("end",j.preview or "等待首段检查通过…")
                box.config(state="disabled")
                if follow:box.see("end")
                else:box.yview_moveto(old)
                last=j.preview
            w.after(400,poll)
        poll()

    def shown(self,j):
        return self.filter.get() in ("全部",j.category)

    def apply_filter(self):
        chosen=self.selected()
        for j in self.jobs.values():
            if self.shown(j):self.tree.move(j.uid,"","end")
            else:self.tree.detach(j.uid)
        if chosen and not self.shown(chosen):
            self.tree.selection_remove(chosen.uid)
        self.detail_update()

    def clear_done(self):
        for uid, j in list(self.jobs.items()):
            if j.stage in ("已完成", "已跳过", "已取消") and uid != self.install_id:
                self.tree.delete(uid)
                del self.jobs[uid]
        if self.jobs and not self.selected():
            self.select(next(iter(self.jobs)))
        self.refresh()


    def draw(self, j):
        if j.stage=="已跳过" and not j.duplicate:
            j.duplicate=next((old.uid for old in self.jobs.values() if old is not j and old.batch is j.batch
                              and old.identity and old.identity==j.identity),"")
        state = "正在取消" if j.cancel.is_set() and not j.done else j.stage
        if not self.shown(j):
            self.tree.detach(j.uid)
            if self.selected() is j:self.tree.selection_remove(j.uid)
        elif self.filter.get()!="全部" and not self.tree.parent(j.uid) and j.uid not in self.tree.get_children():
            self.tree.move(j.uid,"","end")
        if j.stage=="失败":state="失败 · "+j.error[:18]
        self.tree.item(j.uid, values=(j.number or "—", j.platform or "—", line(j.title),
                                     j.origin or "—", state), tags=(j.stage,))

    def refresh(self):
        if self.jobs:
            self.empty.place_forget()
        else:
            self.empty.place(relx=0, rely=0, relwidth=1, relheight=1)
            self.empty.lift()
        counts=Counter(j.category for j in self.jobs.values() if not j.install)
        self.stats.config(text="     ".join(f"{s} {counts[s]}" for s in ("进行中","已完成","待处理","已跳过","失败","已取消") if counts[s]))
        self.root.title(f"剩余 {counts['进行中']} 项  ·  {TITLE}" if counts["进行中"] else TITLE)
        self.clear_btn.pack_forget()
        self.retry_all_btn.pack_forget()
        if any(j.stage in ("已完成", "已取消", "已跳过") for j in self.jobs.values()):
            self.clear_btn.pack(side="right")
        if any(j.stage == "失败" and not j.invalid and not j.install for j in self.jobs.values()):
            self.retry_all_btn.pack(side="right")
        self.detail_update()

    def detail_update(self, event=None):
        j = self.selected()
        actions, pct = (), None
        color = c.MUTED
        msg = ""
        if j:
            if j.stage in WAITING:color = c.AMBER
            if j.stage=="保存失败，结果暂存":
                actions=("放弃结果","换目录保存")
                msg=j.error
            elif j.stage in ("需要选择","覆盖存疑"):
                actions=("取消任务","查看原页","选择")
                msg=j.error
            elif j.stage=="需要模型":
                actions=("取消任务","设置重试","安装并继续")
                msg=j.error
            elif j.stage == "失败":
                actions=("修改链接",) if j.invalid else ("重试",) if j.install else ("查看原页","设置重试","重试")
                if not j.install and j.config.get("device") not in ("cpu","auto"):
                    actions=("改用 CPU",)+actions
                msg, color = j.error, c.WARN
            elif j.stage == "已取消":
                actions = ("重新排队",)
                msg = "已取消本次任务。"
            elif j.stage == "已跳过":
                msg = "已跳过"
                if j.duplicate in self.jobs:actions=("查看原任务",)
            elif j.stage == "已完成":
                if j.install:
                    msg="后台任务完成。"
                    if j.trial:actions=("查看对比",)
                else:
                    actions = ("重新转写另存","打开文件", "所在目录", "复制正文", "阅读文稿")
                    msg = f"{len(j.body):,} 字符   ·   耗时 {clock(j.elapsed)}   ·   {j.path}"
                    color = c.MUTED
            else:
                if not j.cancel.is_set() and not j.install:
                    if j.stage=="等待":actions+=("仅更改此项",)
                    if j.engine:actions+=("查看预览",)
                if not j.cancel.is_set():
                    actions+=("取消任务",)
                fields = [line(j.author)[:30], "时长 " + clock(j.duration) if j.duration else "",
                          "正在取消" if j.cancel.is_set() else j.stage,
                          "已用 " + clock(j.elapsed) if j.started else ""]
                msg = "   ·   ".join(filter(None, fields))
                pct = re.search(r"(\d+)%", j.stage)
            if j.engine or j.metrics:
                actions=("设备详情",)+actions
                msg=(j.metrics.get("actual") or j.engine)+" · "+msg
            if j.hint and j.hint != "字幕结构检查通过" and j.hint != msg:
                msg=j.hint+" · "+msg
            if j.fallback:msg=j.fallback+" · "+msg
        self.detail.config(text=msg, fg=color)
        if pct:
            self.progress.configure(value=int(pct[1]))
            self.progress.place(relwidth=1, height=4, y=3)
        else:
            self.progress.place_forget()
        key = (j.uid if j else None, actions)
        if key != self.visible_actions:
            self.visible_actions = key
            for btn in self.buttons.values():
                btn.pack_forget()
            self.notice.pack_forget()
            self.notice.config(text="")
            for name in reversed(actions):
                self.buttons[name].pack(side="right", padx=(7, 0))
            if actions:
                self.notice.pack(side="left")

    def tick(self):
        job = self.selected()
        if job and not job.done:
            self.detail_update()
        if not self.closing:
            self.root.after(1000, self.tick)

    def default_action(self, event):
        if event.type == tk.EventType.ButtonPress and not self.tree.identify_row(event.y):
            return
        j = self.selected()
        if not j:
            return
        if j.path:
            self.read()
        elif j.stage == "失败":
            self.retry()
        elif j.stage=="需要模型":self.model_action()
        elif j.stage=="保存失败，结果暂存":self.resave()
        elif j.stage in ("需要选择","覆盖存疑"):self.edit_item()
        elif j.trial:trial_result(self,j)

    def read(self):
        j = self.selected()
        if j and j.body:
            Reader(self.root, j)

    def open_saved(self, event=None):
        if self.page is not None: return "break"
        selected = filedialog.askopenfilename(parent=self.root, title="选择 VideoScribe 导出的文稿",
            initialdir=str(self.folder if self.folder.is_dir() else HOME),
            filetypes=[("Markdown 文稿", "*.md")])
        if not selected:
            return
        path = Path(selected)
        try:
            video, body, original = read_export(path)
        except Problem as exc:
            messagebox.showerror("无法阅读", str(exc))
            return
        except (OSError, UnicodeError):
            messagebox.showerror("无法阅读", "请检查文件权限，或确认文件为 UTF-8 文稿。")
            return
        draft = Job(0, video.link.url, path.parent, {}, video=video, body=body, title=video.title,
                    platform=video.link.platform, origin="本地文稿", path=path)
        Reader(self.root, draft, original)
        return "break"

    def example(self):
        example = Job(0, "", self.folder, {}, title="如何把一次访谈整理成可读的文稿",
                      platform="阅读示例", origin="示例文本")
        example.body = (
            "主持人：如果一场访谈有 90 分钟，你会先做什么？\n\n"
            "林老师：我会先记下标题、作者、发布日期和原始链接。过几个月再看这份文稿，还能回到原视频核对上下文。\n\n"
            "主持人：说话时夹着英文术语，或者提到具体时间，这些也会留下来吗？\n\n"
            "林老师：会。比如我们约的是下午 3:30，讨论的是 Python 里的 API，不是 AI。这些细节都很重要。\n\n"
            "主持人：那我下次可以直接查找 API，定位到这一段。")
        Reader(self.root, example)

    def copy_body(self):
        j = self.selected()
        if not j or not j.body:
            return

        def done():
            self.notice.config(text="正文已复制")
            if self.notice_timer:
                self.root.after_cancel(self.notice_timer)
            self.notice_timer = self.root.after(2000, lambda: self.notice.config(text=""))

        copy_text(self.root, j.body, done)

    def open_file(self, folder=False):
        j = self.selected()
        if j and j.path:
            try:
                os.startfile(str(j.path.parent if folder else j.path))
            except OSError:
                if not folder and j.path.is_file():
                    self.read()
                else:
                    messagebox.showerror("打开失败", "文件或目录已移动。本次窗口仍可阅读并复制文稿。")

    def poll(self):
        updates = {}
        while True:
            try:
                job = self.scheduler.changes.get_nowait()
                if self.jobs.get(job.uid) is job:
                    updates[job.uid] = job
            except queue.Empty:
                break
        for j in updates.values():
            self.draw(j)
            if j.uid == self.install_id and j.done:
                self.install_id = None
                self.inspect()
                if j.stage=="已完成" and not self.closing:
                    for item in list(self.jobs.values()):
                        if item.stage=="需要模型" and item.token in j.config.get("resume",[]):
                            self.requeue(item)
            if j.done and j.metrics and not getattr(j,"recorded",False):
                j.recorded=True
                try:change(last=j.metrics,fallback=j.fallback)
                except OSError:pass
        if updates:
            self.refresh()
        if self.closing and not self.scheduler.thread.is_alive() and not self.scheduler.installer.is_alive():
            self.root.destroy()
        else:
            self.root.after(140, self.poll)

    def close(self):
        if self.closing:
            return
        pending=sum(not j.done for j in self.jobs.values())
        unsaved=sum(j.stage=="保存失败，结果暂存" for j in self.jobs.values())
        if (pending or unsaved) and not messagebox.askyesno("确认关闭",f"将取消 {pending} 个任务，丢弃 {unsaved} 份尚未保存的文稿。确定退出吗？",default="no",parent=self.root):
            return
        if self.appearance.prefs["remember"] and self.root.state() in ("normal", "zoomed"):
            geometry = dict(maximized=self.root.state() == "zoomed")
            if not geometry["maximized"]:
                geometry.update(width=self.root.winfo_width(), height=self.root.winfo_height())
            if any(self.appearance.prefs.get(k) != v for k, v in geometry.items()):
                try:
                    self.appearance.update(**geometry)
                except OSError:
                    pass
        self.closing = True
        self.root.withdraw()
        for job in self.jobs.values():
            if not job.done:
                job.cancel.set()
        self.scheduler.pending.put(None)


def main():
    if sys.platform == "win32":
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    try:
        initialize_data()
    except (OSError, ValueError, RuntimeError):
        messagebox.showerror("数据目录不可用", "请检查程序旁的 data 目录、写入权限及旧配置。请勿删除已有文稿和模型。")
        return
    App(tk.Tk()).root.mainloop()


if __name__ == "__main__":
    main()

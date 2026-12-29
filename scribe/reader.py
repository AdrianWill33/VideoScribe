"""只读查看本次会话的文稿。仅在用户点击复制时写入剪贴板。"""
import tkinter as tk
from tkinter import ttk

from .document import line, render
from .theme import FONT, colors as c, SPACING
from .widgets import button, copy_text, label, row


class Reader:
    def __init__(self, parent, job, original=None):
        self.job = job
        self.original = original
        self.appearance = parent.appearance
        self.font_size = self.appearance.prefs["size"]
        self.term = None
        self.match = None
        win = self.win = tk.Toplevel(parent, bg=c.PAPER)
        win.title("阅读文稿  ·  VideoScribe")
        scale = parent.winfo_fpixels("1i") / 96
        width = min(round(830 * scale), parent.winfo_screenwidth() - 60)
        height = min(round(760 * scale), parent.winfo_screenheight() - 100)
        win.geometry(f"{width}x{height}")
        win.minsize(min(width, round(640*scale)), min(height, round(420*scale)))
        win.bind("<Escape>", lambda e: win.destroy())
        win.bind("<Control-f>", self.focus_search)
        win.bind("<Control-equal>", lambda e: self.resize(1))
        win.bind("<Control-minus>", lambda e: self.resize(-1))
        video = job.video
        top = tk.Frame(win, bg=c.PAPER, padx=28, pady=16)
        top.pack(fill="x")
        bar = row(top)
        label(bar, "  /  ".join(filter(None, [job.platform, job.origin])), 9, c.TEAL, True).pack(side="left")
        if video:
            button(bar, "复制 Markdown", lambda: self.copy(True), small=True, flat=True).pack(side="right")
        self.copy_btn = button(bar, "复制正文", self.copy, primary=True, small=True)
        self.copy_btn.pack(side="right", padx=6)
        title = label(top, line(job.title), 16, c.INK, True, wraplength=width-90, justify="left", height=2)
        title.pack(fill="x", pady=(7, 3))
        title.bind("<Configure>", lambda e: e.widget.configure(wraplength=max(e.width-6, 250)))
        author = (video.author or "作者未提供") if video else "自建示例，不会保存到归档目录"
        self.info = "    ·    ".join(filter(None, [author, video.date if video else "", f"{len(job.body):,} 字符"]))
        self.meta = label(top, self.info, 9, c.MUTED)
        self.meta.pack(fill="x")
        self.alert = None

        find = tk.Frame(win, bg=c.BG, padx=28, pady=8)
        find.pack(fill="x")
        label(find, "查找  ", 10, c.MUTED).pack(side="left")
        self.search = tk.Entry(find, bg=c.PAPER, fg=c.INK, font=(FONT, 11), width=15, relief="flat", highlightthickness=1,
                               highlightbackground=c.EDGE, highlightcolor=c.TEAL)
        self.search.pack(side="left", fill="x", expand=True, ipady=3)
        self.search.bind("<Return>", lambda e: self.find())
        self.search.bind("<Shift-Return>", lambda e: self.find(True))
        self.search.bind("<KeyRelease>", self.reset_if_changed)
        self.status = label(find, "", 9, c.MUTED, width=8, justify="center")
        self.status.pack(side="left", padx=5)
        for caption, action in [("上一处", lambda: self.find(True)), ("下一处", self.find),
                              ("A−", lambda: self.resize(-1)), ("A+", lambda: self.resize(1))]:
            button(find, caption, action, small=True, flat=True).pack(side="left")
        panel = tk.Frame(win, bg=c.PAPER)
        panel.pack(fill="both", expand=True)
        text = self.text = tk.Text(panel, wrap="char", bg=c.PAPER, fg=c.INK, bd=0, padx=30, pady=18, spacing2=7,
                                   spacing3=3, highlightthickness=0, font=(FONT, self.font_size), cursor="xterm")
        scroll = ttk.Scrollbar(panel, command=text.yview)
        scroll.pack(side="right", fill="y")
        text.configure(yscrollcommand=scroll.set)
        text.pack(fill="both", expand=True)
        text.insert("1.0", job.body)
        text.tag_configure("match", background=c.MATCH, foreground=c.INK)
        text.config(state="disabled")
        text.bind("<Control-a>", self.select_all)
        text.focus_set()
        self.layout = None
        text.bind("<Control-MouseWheel>", self.zoom)
        win.bind("<<AppearanceChanged>>", self.apply_preferences)
        self.apply_preferences()

    def apply_preferences(self, event=None):
        prefs = self.appearance.prefs
        layout = prefs["size"], prefs["spacing"]
        if layout == self.layout:
            return
        first = self.text.index("@0,0")
        self.layout = layout
        self.font_size = prefs["size"]
        self.text.configure(font=(FONT, self.font_size), spacing2=SPACING[prefs["spacing"]],
                            spacing3=SPACING[prefs["spacing"]] // 2)
        self.text.yview(first)

    def zoom(self, event):
        self.resize(1 if event.delta > 0 else -1)
        return "break"

    def resize(self, direction):
        size = max(9, min(23, self.font_size + direction))
        try:
            self.appearance.update(size=size)
        except OSError:
            self.meta.config(text="字号未保存，请检查配置目录权限。", fg=c.WARN)
        self.apply_preferences()

    def focus_search(self, event):
        self.search.focus_set()
        self.search.selection_range(0, "end")
        return "break"

    def select_all(self, event):
        self.text.tag_add("sel", "1.0", "end-1c")
        return "break"

    def reset_if_changed(self, event=None):
        term = self.search.get()
        if term != self.term:
            self.term = term
            self.match = None
            self.text.tag_remove("match", "1.0", "end")
            self.status.config(text="")

    def find(self, backwards=False):
        self.reset_if_changed()
        self.search.focus_set()
        if not self.term:
            return
        start = self.match[0 if backwards else 1] if self.match else ("end" if backwards else "1.0")
        count = tk.IntVar()
        hit = self.text.search(self.term, start, backwards=backwards, nocase=True, exact=True, count=count)
        if not hit:
            self.status.config(text="未找到")
            return
        end = self.text.index(f"{hit}+{count.get()}c")
        self.match = hit, end
        self.text.tag_remove("match", "1.0", "end")
        self.text.tag_add("match", hit, end)
        self.text.see(hit)
        self.status.config(text=f"第 {hit.split('.')[0]} 行")

    def copy(self, markdown=False):
        content = self.job.body
        if markdown:
            content = self.original or render(self.job.video, self.job.body.split("\n\n"))

        def done(failed=False):
            if self.alert:
                self.win.after_cancel(self.alert)
            text = "已复制含出处的 Markdown" if markdown else "已复制正文"
            self.meta.config(text="剪贴板正被占用，请稍后重试。" if failed else text,
                             fg=c.WARN if failed else c.MUTED)
            self.alert = self.win.after(2000, lambda: self.meta.config(text=self.info, fg=c.MUTED))
        copy_text(self.win, content, done, on_error=lambda: done(True))

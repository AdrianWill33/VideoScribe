"""仅由 Tk 主线程应用的配色和显示偏好。"""
import ctypes
import sys
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace

from .model import settings, change

FONT = "Microsoft YaHei UI"
THEMES = ("跟随系统", "浅色", "深色")
DEFAULTS = dict(theme=THEMES[0], fold=False)
PAIRS = {
    "BG": ("#f4f6f8", "#171a1e"), "PAPER": ("#ffffff", "#22262b"),
    "INK": ("#192835", "#e9eef2"), "MUTED": ("#536574", "#afbdc8"),
    "EDGE": ("#dce3e8", "#424b54"), "FIELD": ("#f7f9fb", "#1c2024"),
    "SOFT": ("#ebeff3", "#323940"), "TINT": ("#daf1ec", "#164641"),
    "TEAL": ("#006f64", "#73dfc9"), "ACTION": ("#007467", "#64d5bf"),
    "HOVER": ("#005e56", "#89e8d5"), "ON": ("#fbffff", "#072e28"),
    "WARN": ("#a43326", "#ffab9c"), "BAD": ("#fce7e2", "#542d29"),
    "AMBER": ("#905009", "#ffc17a"), "MATCH": ("#ffe49b", "#795718"),
    "DISABLED": ("#657481", "#a9b5c0"),
}
colors = SimpleNamespace(**{k: pair[0] for k, pair in PAIRS.items()})


def preferences():
    raw = settings().get("ui")
    result = DEFAULTS.copy()
    if not isinstance(raw, dict):
        return result
    if raw.get("theme") in THEMES:
        result["theme"] = raw["theme"]
    if type(raw.get("fold")) is bool:
        result["fold"] = raw["fold"]
    return result


def native_frame(window, dark):
    """Tk 客户区由应用配色，标题栏和外框交给 Windows 桌面合成器。"""
    if sys.platform != "win32" or not window.winfo_exists():
        return
    try:
        user = ctypes.windll.user32
        ancestor = user.GetAncestor
        ancestor.restype = ctypes.c_void_p
        handle = ctypes.c_void_p(ancestor(ctypes.c_void_p(window.winfo_id()), 2))
        if not handle.value:
            return
        def apply(attribute, value):
            data = ctypes.c_uint32(value)
            return ctypes.windll.dwmapi.DwmSetWindowAttribute(
                handle, attribute, ctypes.byref(data), ctypes.sizeof(data))
        if apply(20, int(dark)) != 0:
            apply(19, int(dark))
        if sys.getwindowsversion().build >= 22000:
            for attr, color in ((34, colors.BG), (35, colors.BG), (36, colors.INK)):
                apply(attr, int.from_bytes(bytes.fromhex(color[1:]), "little"))
        # Windows 10 可能已接受暗色属性，却要等标题栏活动状态变化才重新绘制。
        # WM_NCACTIVATE 只重画非客户区，不移动窗口，也不切换键盘焦点。
        user.GetActiveWindow.restype = ctypes.c_void_p
        active = user.GetActiveWindow() == handle.value
        user.SendMessageW(handle, 0x0086, int(not active), 0)
        user.SendMessageW(handle, 0x0086, int(active), 0)
    except (AttributeError, OSError, tk.TclError):
        pass


def dark_mode(choice):
    if choice != THEMES[0]:
        return choice == "深色"
    try:
        import winreg
        path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except (ImportError, OSError):
        return False


def recolor(widget, mapping):
    # 已打开的窗口原地更新，保留输入、焦点、滚动位置与当前任务。
    if not isinstance(widget, ttk.Widget):
        keys = widget.keys()
        options = {}
        for key in ("background", "foreground", "activebackground", "activeforeground",
                    "disabledforeground", "highlightbackground", "highlightcolor",
                    "readonlybackground", "selectcolor", "selectbackground",
                    "selectforeground", "insertbackground"):
            if key in keys:
                old = str(widget.cget(key))
                if old in mapping:
                    options[key] = mapping[old]
        if options:
            widget.configure(**options)
    if isinstance(widget, tk.Text):
        for tag in ("bad", "dup", "match"):
            if tag in widget.tag_names():
                for key in ("background", "foreground"):
                    old = widget.tag_cget(tag, key)
                    if old in mapping:
                        widget.tag_configure(tag, **{key: mapping[old]})
    for child in widget.winfo_children():
        recolor(child, mapping)


class Appearance:
    def __init__(self, root, scale):
        self.root, self.scale = root, scale
        self.prefs = preferences()
        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        self.dark = None
        root.bind_all("<Map>", self.mapped, add="+")
        self.apply()
        root.after(2500, self.watch)

    def mapped(self, event):
        window = event.widget
        if isinstance(window, (tk.Tk, tk.Toplevel)):
            window.after_idle(lambda: native_frame(window, self.dark))

    def watch(self):
        if self.prefs["theme"] == THEMES[0] and self.dark != dark_mode(THEMES[0]):
            self.apply()
        self.root.after(2500, self.watch)

    def update(self, **changes):
        prefs = dict(self.prefs, **changes)
        change(ui=prefs)
        self.prefs = prefs
        if "theme" in changes:
            self.apply()
        else:
            self.notify()

    def apply(self):
        self.dark = dark_mode(self.prefs["theme"])
        old = vars(colors).copy()
        for name, pair in PAIRS.items():
            setattr(colors, name, pair[self.dark])
        c, style = colors, self.style
        style.configure(".", background=c.PAPER, foreground=c.INK, fieldbackground=c.FIELD,
                        bordercolor=c.EDGE, lightcolor=c.EDGE, darkcolor=c.EDGE,
                        arrowcolor=c.INK, focuscolor=c.TEAL, font=(FONT, 10))
        style.map(".", background=[("active", c.SOFT)], foreground=[("disabled", c.DISABLED)])
        style.configure("Treeview", rowheight=round(self.scale * 38),
                        background=c.PAPER, fieldbackground=c.PAPER, borderwidth=0,
                        foreground=c.INK, font=(FONT, 10))
        style.configure("Treeview.Heading", background=c.FIELD, relief="flat", padding=6,
                        foreground=c.MUTED, font=(FONT, 9))
        style.map("Treeview", background=[("selected", c.TINT)], foreground=[("selected", c.INK)])
        style.configure("Horizontal.TProgressbar", troughcolor=c.EDGE, background=c.TEAL,
                        borderwidth=0, lightcolor=c.TEAL, darkcolor=c.TEAL, thickness=4)
        style.configure("Vertical.TScrollbar", troughcolor=c.FIELD, background=c.SOFT,
                        bordercolor=c.FIELD, lightcolor=c.SOFT, darkcolor=c.SOFT)
        style.map("Vertical.TScrollbar", background=[("active", c.EDGE)])
        for name in ("TCombobox", "TEntry"):
            style.configure(name, padding=4, insertcolor=c.INK, selectbackground=c.TINT,
                            selectforeground=c.INK)
            style.map(name, fieldbackground=[("disabled", c.SOFT), ("readonly", c.FIELD)],
                      foreground=[("disabled", c.DISABLED), ("readonly", c.INK)],
                      background=[("active", c.SOFT), ("readonly", c.FIELD)],
                      bordercolor=[("focus", c.TEAL)])
        for key, value in (("background", c.PAPER), ("foreground", c.INK),
                           ("selectBackground", c.TINT), ("selectForeground", c.INK)):
            self.root.option_add("*TCombobox*Listbox." + key, value)
        for key, value in (("insertBackground", c.INK), ("selectBackground", c.TINT),
                           ("selectForeground", c.INK)):
            self.root.option_add("*" + key, value)
        if old != vars(c):
            recolor(self.root, {value: getattr(c, key) for key, value in old.items()})
        for window in (self.root, *self.root.winfo_children()):
            if isinstance(window, (tk.Tk, tk.Toplevel)) and window.winfo_ismapped():
                native_frame(window, self.dark)
        self.notify()

    def notify(self):
        self.root.event_generate("<<AppearanceChanged>>", when="tail")
        for child in self.root.winfo_children():
            if isinstance(child, tk.Toplevel):
                child.event_generate("<<AppearanceChanged>>", when="tail")

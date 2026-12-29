import tkinter as tk
from tkinter import messagebox, ttk

from .theme import FONT, colors as c

def enable_copy(root):
    """为 Tk 静态文字、只读结果和表格共用一个菜单，保留编辑框自己的选择行为。"""
    menu = tk.Menu(root, tearoff=False)

    def contents(widget, event=None):
        if isinstance(widget, ttk.Treeview):
            if event:
                item = widget.identify_row(event.y)
                if not item:
                    return []
                widget.selection_set(item)
                widget.focus(item)
            if not widget.selection():
                return []
            values = list(map(str, widget.item(widget.selection()[0], "values")))
            options = [("复制整行", "\t".join(values))]
            if event:
                column = widget.identify_column(event.x)
                if column and 0 < int(column[1:]) <= len(values):
                    options.insert(0, ("复制单元格", values[int(column[1:])-1]))
            return options
        if isinstance(widget, tk.Text):
            if widget.tag_ranges("sel"):
                return [("复制所选文字", widget.get("sel.first", "sel.last"))]
            return [("复制全文", widget.get("1.0", "end-1c"))]
        if isinstance(widget, (tk.Entry, ttk.Entry)):
            if widget.selection_present():
                return [("复制所选文字", widget.get()[widget.index("sel.first"):widget.index("sel.last")])]
            return [("复制", widget.get())]
        return [("复制文字", str(widget.cget("text")))]

    def copy(widget, text):
        if text:
            copy_text(widget, text, lambda: None)
        return "break"

    def popup(event):
        widget = event.widget
        options = contents(widget, event)
        menu.delete(0, "end")
        for name, text in options:
            if text:
                menu.add_command(label=name, command=lambda value=text: copy(widget, value))
        if isinstance(widget, (tk.Entry, ttk.Entry, tk.Text)) and str(widget["state"]) == "normal":
            menu.add_command(label="粘贴", command=lambda: widget.event_generate("<<Paste>>"))
        if menu.index("end") is not None:
            menu.tk_popup(event.x_root, event.y_root)
        return "break"

    def selected(event):
        options = contents(event.widget)
        if options:
            return copy(event.widget, options[0][1])

    for name in ("Label", "Treeview", "Text", "Entry", "TEntry", "TCombobox",
                 "Button", "Checkbutton", "Radiobutton"):
        root.bind_class(name, "<Button-3>", popup)
    for name in ("Label", "Treeview"):
        root.bind_class(name, "<<Copy>>", selected)
    def focus_label(event):
        widget = event.widget
        if widget.winfo_exists() and not widget.bind("<Button-1>"):
            widget.focus_set()
    root.bind_class("Label", "<Button-1>", focus_label)


def label(parent, text="", size=10, color=None, bold=False, **kw):
    return tk.Label(parent, text=text, bg=parent["bg"], fg=color or c.INK, anchor="w",
                    font=(FONT, size, "bold" if bold else "normal"), **kw)


def button(parent, text, command, primary=False, flat=False, small=False):
    bg, fg = (c.ACTION, c.ON) if primary else (parent["bg"] if flat else c.SOFT, c.TEAL if flat else c.INK)
    highlight = c.HOVER if primary else c.TINT
    widget = tk.Button(parent, text=text, command=command, font=(FONT, 9 if small else 10, "bold" if primary else "normal"),
                       bg=bg, fg=fg, bd=0, relief="flat", padx=9 if small else 14, pady=4 if small else 7,
                       activebackground=highlight, activeforeground=fg, cursor="hand2",
                       highlightthickness=0, disabledforeground=c.DISABLED)
    widget.bind("<Enter>", lambda e: widget.configure(bg=widget["activebackground"]) if widget["state"] != "disabled" else None)
    widget.bind("<Leave>", lambda e: widget.configure(bg=c.ACTION if primary else parent["bg"] if flat else c.SOFT)
                if widget["state"] != "disabled" else None)
    return widget


def row(parent, **kw):
    frame = tk.Frame(parent, bg=parent["bg"])
    frame.pack(fill="x", **kw)
    return frame


def clock(seconds):
    seconds = int(seconds)
    h, m = divmod(seconds // 60, 60)
    return (f"{h}:" if h else "") + f"{m:02d}:{seconds % 60:02d}"


def copy_text(root, content, notify, on_error=None):
    try:
        root.clipboard_clear()
        root.clipboard_append(content)
        notify()
    except tk.TclError:
        if on_error:
            on_error()
        else:
            messagebox.showerror("无法复制", "剪贴板正被占用，请稍后重试。", parent=root)


def theme_preview(parent, name, scale):
    """用固定的深浅配色预览选项，随系统的预览各占一半。"""
    from .theme import PAIRS
    w, h = round(108 * scale), round(58 * scale)
    icon = tk.PhotoImage(master=parent, width=w, height=h)
    for index in (0, 1):
        left = w // 2 if name == "跟随系统" and index else 0
        right = w // 2 if name == "跟随系统" and not index else w
        if name == ("深色", "浅色")[index]:
            continue

        def rect(color, x, y, x2, y2):
            start, stop = max(left, round(x*scale)), min(right, round(x2*scale))
            if start < stop:
                icon.put(PAIRS[color][index], to=(start, round(y*scale), stop, round(y2*scale)))
        rect("EDGE", 0, 0, 108, 58)
        rect("BG", 1, 1, 107, 57)
        rect("PAPER", 1, 1, 107, 12)
        rect("ACTION", 6, 4, 12, 10)
        rect("PAPER", 26, 17, 102, 52)
        rect("MUTED", 32, 23, 63, 26)
        rect("EDGE", 32, 30, 95, 33)
        rect("ACTION", 72, 39, 95, 46)
    return icon


def brand(parent, scale):
    size = max(28, int(scale * 34))
    icon = tk.PhotoImage(width=size, height=size)
    icon.put("#007467", to=(0, 0, size, size))
    for i, h in enumerate((.22, .46, .68, .38, .22)):
        x = round(size * (.17 + i * .145))
        y = round(size * (1 - h) / 2)
        icon.put("#c2f7e7" if i == 2 else "#ffffff", to=(x, y, x + max(2, int(size * .083)), size-y))
    parent.winfo_toplevel().iconphoto(True, icon)
    widget = tk.Label(parent, image=icon, bg=parent["bg"], bd=0)
    widget.image = icon
    widget.pack(side="left", padx=(0, 10))

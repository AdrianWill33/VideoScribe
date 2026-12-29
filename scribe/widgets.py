import tkinter as tk
from tkinter import messagebox

from .theme import FONT, colors as c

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

"""Shared Tk widgets and palette."""

import re
import sys
import tkinter as tk

NAV = "#18213b"
NAV_ON = "#303d62"
PAPER = "#f4f6fb"
WHITE = "#ffffff"
INK = "#17213d"
DIM = "#596682"
PURPLE = "#5648cd"
PALE = "#e9e7ff"
MINT = "#5eded1"
BORDER = "#dce1ef"
FONT = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"
def font(size=11, bold=False):
    return FONT, -round(size * 1.4), "bold" if bold else "normal"


def panel(parent, color=PAPER, **kw):
    return tk.Frame(parent, bg=color, **kw)


def label(parent, text, size=11, fg=INK, bold=False, **kw):
    return tk.Label(parent, text=text, font=font(size, bold), bg=parent["bg"],
                    fg=fg, bd=0, anchor="w", **kw)


def button(parent, text, action, bg=WHITE, fg=INK, **kw):
    active = {PURPLE: "#4436b7", NAV: NAV_ON, NAV_ON: "#415075"}.get(bg, "#dedcfb")
    return tk.Button(parent, text=text, command=action, bg=bg, fg=fg, bd=0,
                     activebackground=active, activeforeground=fg, cursor="hand2",
                     relief="flat", font=font(10, True), padx=13, pady=8,
                     highlightthickness=0, **kw)


def textbox(parent, **kw):
    box = tk.Text(parent, font=font(), wrap="word", bd=0, relief="flat", bg=WHITE,
                   fg=INK, insertbackground=PURPLE, selectbackground=PURPLE,
                   selectforeground=WHITE, padx=14, pady=10, spacing2=3, **kw)
    box.tag_configure("strong", font=font(11, True))
    return box


def insert_answer(box, text):
    """Apply simple bold spans only to ordinary prose. Leave code intact."""
    offset = 0
    if "`" not in text:
        for span in re.finditer(r"\*\*([^*\n]+)\*\*", text):
            box.insert("end", text[offset:span.start()], ())
            box.insert("end", span[1], "strong")
            offset = span.end()
    box.insert("end", text[offset:], ())


def wave(parent, scale=1, color=MINT):
    canvas = tk.Canvas(parent, width=48*scale, height=42*scale,
                       bg=parent["bg"], highlightthickness=0)
    for i, size in enumerate((5, 12, 8, 18, 12, 6, 10)):
        x = (5 + i*6) * scale
        canvas.create_line(x, (21-size)*scale, x, (21+size)*scale,
                           capstyle="round", width=4*scale, fill=color)
    return canvas

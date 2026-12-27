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
MONO = "Consolas" if sys.platform == "win32" else "DejaVu Sans Mono"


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
                     highlightthickness=0, disabledforeground="#7b849c", **kw)


def textbox(parent, **kw):
    box = tk.Text(parent, font=font(), wrap="word", bd=0, relief="flat", bg=WHITE, highlightthickness=0,
                   fg=INK, insertbackground=PURPLE, selectbackground=PURPLE,
                   selectforeground=WHITE, padx=14, pady=10, spacing2=3, **kw)
    box.tag_configure("strong", font=font(11, True))
    box.tag_configure("heading", font=font(12, True), foreground=INK, spacing1=5, spacing3=3)
    box.tag_configure("inline", font=(MONO, -15), foreground="#40349d", background="#f1effe")
    box.tag_configure("code", font=(MONO, -14), background="#eff2f8", lmargin1=9, lmargin2=9,
                      spacing1=2, spacing3=2)
    box.tag_configure("list", lmargin1=4, lmargin2=20, spacing3=2)
    return box


INLINE = re.compile(r"`([^`\n]+)`|\*\*([^*\n]+)\*\*")


def insert_answer(box, text):
    """Render a small Markdown subset as plain Tk tags. Never interpret links or HTML."""
    code = False
    for line in text.splitlines(keepends=True):
        if re.fullmatch(r"[ ]{0,3}```[\w.+#-]*\s*", line):
            code = not code
            continue
        if code:
            box.insert("end", line, "code")
            continue
        tags = ()
        if head := re.match(r"^#{1,4}\s+(?=\S)", line):
            tags, line = ("heading",), line[head.end():]
        elif point := re.match(r"^[-*]\s+(?=\S)", line):
            tags, line = ("list",), "•  " + line[point.end():]
        offset = 0
        for span in INLINE.finditer(line):
            box.insert("end", line[offset:span.start()], tags)
            kind = "inline" if span[1] else "strong"
            box.insert("end", span[1] or span[2], (*tags, kind))
            offset = span.end()
        box.insert("end", line[offset:], tags)


def wave(parent, scale=1, color=MINT):
    canvas = tk.Canvas(parent, width=48*scale, height=42*scale,
                       bg=parent["bg"], highlightthickness=0)
    for i, size in enumerate((5, 12, 8, 18, 12, 6, 10)):
        x = (5 + i*6) * scale
        canvas.create_line(x, (21-size)*scale, x, (21+size)*scale,
                           capstyle="round", width=4*scale, fill=color)
    return canvas

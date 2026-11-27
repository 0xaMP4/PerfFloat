"""The dark widgets of the settings window (DESIGN.md).

Purpose: the field, flat button, tick box and radio buttons, kept out of settings_window.py.
"""

import tkinter as tk
from collections.abc import Callable
from tkinter import font

from perffloat import settings
from perffloat.ui.views import ACTIVE, BACKGROUND, BORDER, GRAPH_BG, TEXT


def entry(
    parent: tk.Misc, label_font: font.Font, chars: int, take: Callable[..., None]
) -> tk.Entry:
    """A dark number or name field `chars` wide calling `take` on Enter and on focus loss."""
    field = tk.Entry(
        parent,
        width=chars,
        font=label_font,
        justify="right",
        fg=TEXT,
        bg=GRAPH_BG,
        insertbackground=TEXT,
        relief="flat",
        highlightthickness=1,
        highlightbackground=BORDER,
        highlightcolor=ACTIVE,
    )
    field.bind("<Return>", take)
    field.bind("<FocusOut>", take)
    return field


def cap(field: tk.Entry, original: str) -> None:
    """Cut a name field as text comes in, typed or pasted (R24, `settings.cut_name`)."""
    text = tk.StringVar(field)
    text.trace_add("write", lambda *_: text.set(settings.cut_name(text.get(), original)))
    field.configure(textvariable=text)


def button(parent: tk.Misc, command: Callable[[], None], **look: object) -> tk.Button:
    """A flat button with a focus ring, so it works from the keyboard too."""
    options: dict[str, object] = {
        "relief": "flat",
        "borderwidth": 0,
        "highlightthickness": 1,
        "highlightbackground": BACKGROUND,
        "highlightcolor": ACTIVE,
    }
    return tk.Button(parent, options | look, command=command)


def _choice_look(label_font: font.Font) -> dict[str, object]:
    """What tick boxes and radio buttons share: dark, with a focus ring."""
    return {
        "font": label_font,
        "fg": TEXT,
        "bg": BACKGROUND,
        "selectcolor": GRAPH_BG,
        "activebackground": BACKGROUND,
        "activeforeground": TEXT,
        "highlightthickness": 1,
        "highlightbackground": BACKGROUND,
        "highlightcolor": ACTIVE,
    }


def check(
    parent: tk.Misc,
    label_font: font.Font,
    text: str,
    var: tk.BooleanVar,
    command: Callable[[], None],
) -> tk.Checkbutton:
    """A dark tick box with its text, calling `command` when it is ticked or unticked."""
    look = _choice_look(label_font)
    return tk.Checkbutton(parent, look, text=text, variable=var, command=command)


def choices(
    parent: tk.Misc,
    label_font: font.Font,
    shown: dict[str, str],
    var: tk.StringVar,
    command: Callable[[], None],
) -> dict[str, tk.Radiobutton]:
    """Dark radio buttons side by side in `parent`, one per value of `shown` (value: text),
    each setting `var` to its value, then calling `command`."""
    look = _choice_look(label_font)
    buttons = {}
    for value, text in shown.items():
        buttons[value] = tk.Radiobutton(
            parent, look, text=text, variable=var, value=value, command=command
        )
        buttons[value].pack(side="left")
    return buttons

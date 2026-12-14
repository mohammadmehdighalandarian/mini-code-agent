"""Shared Tkinter screen base class."""

from __future__ import annotations

import tkinter as tk


class BaseScreen(tk.Frame):
    """A Tkinter frame that knows how to ask the app to change screens."""

    def __init__(self, master: tk.Widget, app):
        super().__init__(master)
        self.app = app

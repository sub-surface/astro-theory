"""Images in the deck: the line-API image widget, the full-screen viewer and the gallery of exports."""
from __future__ import annotations

import json
import random
import time
import webbrowser
from pathlib import Path
from typing import Callable, Dict, List, Optional

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.command import Hit, Hits, Provider
from textual.system_commands import SystemCommandsProvider
from textual.theme import Theme
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import Footer, Input, OptionList, Static
from textual.widgets.option_list import Option

from . import chime, model, splash
from .braille import plot, sparkline
from .export import PALETTES
from .fmt import countdown, pm
from .wire import TCRB, Binary
from .ui import save_settings  # noqa: F401


# ===================================================================================================== images
MODE_NOTE = {"dither": "braille dither in theme ink", "tone": "half-blocks toned to the theme",
             "true": "half-blocks, true colour"}


class ImageView(Widget):
    """An image drawn with Textual's line API. Each row is built as a Strip of Segments in a worker thread, so the UI
    thread only copies finished lines: no Rich Text measuring and no layout pass per frame. Renders are cached in
    imageview; a new path or size keeps the previous frame on screen until the next one is ready."""

    DEFAULT_CSS = "ImageView { height: 1fr; }"

    def __init__(self, **kw):
        super().__init__(**kw)
        self.path: Optional[Path] = None
        self.fit = "contain"
        self.mode: Optional[str] = None          # None: the gallery preview setting
        self._gen = 0
        self._strips: List[Strip] = []

    def show(self, path, fit: Optional[str] = None) -> None:
        self.path = Path(path) if path else None
        if fit:
            self.fit = fit
        self.redraw()

    def message(self, text: str) -> None:
        from rich.segment import Segment
        from rich.style import Style
        self.path = None
        self._strips = [Strip([Segment(text, Style.parse(self.app.pal["dim"]))])]
        self.refresh()

    def on_resize(self) -> None:
        self.redraw()

    def redraw(self) -> None:
        w, h = self.content_size.width, self.content_size.height
        if not self.path or w < 4 or h < 2:
            return
        self._gen += 1
        name = self.app.settings.get("theme", "ink")
        self._job(self._gen, self.path, w, h, self.mode or self.app.settings.get("image_mode", "dither"),
                  dict(PALETTES[name]), self.fit)

    @work(thread=True, exclusive=True, group="image")
    def _job(self, gen, path, w, h, mode, pal, fit) -> None:
        from rich.segment import Segment
        from rich.style import Style
        from . import imageview
        try:
            rows = imageview.render(path, w, h, mode, pal, fit)
            strips = [Strip([Segment(s, Style.parse(c)) for s, c in row]) for row in rows]
        except Exception as e:  # noqa: BLE001
            strips = [Strip([Segment(f"cannot show {Path(path).name}: {type(e).__name__}: {e}",
                                     Style.parse(self.app.pal["dim"]))])]
        self.app.call_from_thread(self._done, gen, strips)

    def _done(self, gen, strips) -> None:
        if gen == self._gen:                     # a newer request superseded this one
            self._strips = strips
            self.refresh()

    def render_line(self, y: int) -> Strip:
        if 0 <= y < len(self._strips):
            return self._strips[y]
        return Strip.blank(self.size.width)


def _cycle_mode(app) -> str:
    from . import imageview
    cur = app.settings.get("image_mode", "dither")
    nxt = imageview.MODES[(imageview.MODES.index(cur) + 1) % len(imageview.MODES)] if cur in imageview.MODES \
        else "dither"
    app.settings["image_mode"] = nxt
    save_settings(app.settings)
    return nxt


def _open_external(path: Path) -> None:
    import os
    try:
        os.startfile(str(path))                          # Windows
    except AttributeError:
        webbrowser.open(Path(path).as_uri())


class ImageScreen(Screen):
    """One image, full screen, in true colour. c fills or fits; enter opens the original file."""
    BINDINGS = [Binding("escape,q", "app.pop_screen", "back"), Binding("c", "toggle_fit", "fill / fit"),
                Binding("enter", "external", "open original")]

    def __init__(self, path):
        super().__init__()
        self.path = Path(path)
        self.fit = "contain"

    def compose(self) -> ComposeResult:
        yield ImageView(id="img")
        yield Footer()

    def on_mount(self) -> None:
        self._titles()
        v = self.query_one("#img", ImageView)
        v.mode = "true"
        v.show(self.path, self.fit)

    def _titles(self) -> None:
        from . import imageview
        w = self.query_one("#img")
        w.border_title = f"{self.path.name} · {imageview.size_info(self.path) or ''}"
        w.border_subtitle = "half-block preview, contrast-stretched · enter opens the full image"

    def action_toggle_fit(self) -> None:
        self.fit = "cover" if self.fit == "contain" else "contain"
        self.query_one("#img", ImageView).show(self.path, self.fit)

    def action_external(self) -> None:
        _open_external(self.path)

    def repaint(self) -> None:
        self._titles()
        self.query_one("#img", ImageView).redraw()


class Gallery(Screen):
    BINDINGS = [Binding("escape,q", "app.pop_screen", "back"), Binding("enter", "view", "view"),
                Binding("d", "mode", "preview style"), Binding("o", "external", "open original"),
                Binding("w", "paint", "new wallpaper"), Binding("r", "reload", "reload")]

    def compose(self) -> ComposeResult:
        with Horizontal(id="g-main"):
            yield OptionList(id="g-list")
            yield ImageView(id="g-preview")
        yield Footer()

    def on_mount(self) -> None:
        self.files: List[Path] = []
        self._timer = None
        self.action_reload()
        self.query_one("#g-list").focus()
        self._warm()

    @work(thread=True, group="warm")
    def _warm(self) -> None:
        from . import imageview
        imageview.warm(list(self.files))

    def action_reload(self) -> None:
        from . import imageview
        pal = self.app.pal
        self.files = imageview.gallery()
        ol = self.query_one("#g-list", OptionList)
        keep = ol.highlighted
        ol.clear_options()
        day = None
        for p in self.files:
            t = Text()
            kind = imageview.describe(p)
            parts = p.stem.split("-")
            stamp = parts[-2:] if len(parts) >= 3 and parts[-2].isdigit() else [p.stem]
            what = parts[1] if kind in ("wallpaper",) and len(parts) > 3 else \
                " ".join(parts[1:-2]) if len(parts) > 3 else ""
            when = f"{stamp[0][6:8]}/{stamp[0][4:6]} {stamp[1][:2]}:{stamp[1][2:4]}" if len(stamp) == 2 else stamp[0]
            t.append(" ▪ " if kind == "wallpaper" else " ◦ ", style=pal["accent"] if kind == "wallpaper" else pal["dim"])
            t.append(f"{kind:<13}", style=pal["ink"])
            t.append(f"{what[:12]:<13}", style=pal["accent2"] if "accent2" in pal else pal["dim"])
            t.append(when, style=pal["dim"])
            ol.add_option(Option(t))
        self.query_one("#g-list").border_title = f"exports · {len(self.files)}"
        self.query_one("#g-list").border_subtitle = "data/deck/exports"
        self._subtitle()
        if self.files:
            ol.highlighted = min(keep or 0, len(self.files) - 1)
            self._show_now(ol.highlighted)
        else:
            self.query_one("#g-preview", ImageView).message("nothing exported yet: w paints a wallpaper")

    def _subtitle(self) -> None:
        self.query_one("#g-preview").border_subtitle = \
            f"preview: {MODE_NOTE[self.app.settings.get('image_mode', 'dither')]} · enter opens it in true colour"

    def _show_now(self, i: int) -> None:
        from . import imageview
        if not (0 <= i < len(self.files)):
            return
        p = self.files[i]
        w = self.query_one("#g-preview", ImageView)
        w.border_title = f"{p.name} · {imageview.size_info(p) or ''}"
        w.show(p)

    @on(OptionList.OptionHighlighted, "#g-list")
    def _hl(self, ev) -> None:
        # debounce: holding an arrow key should not queue a render per row
        if self._timer is not None:
            self._timer.stop()
        i = ev.option_index
        self._timer = self.set_timer(0.09, lambda: self._show_now(i))

    @on(OptionList.OptionSelected, "#g-list")
    def _sel(self, ev) -> None:
        self.action_view()

    def _cur(self) -> Optional[Path]:
        i = self.query_one("#g-list", OptionList).highlighted
        return self.files[i] if i is not None and 0 <= i < len(self.files) else None

    def action_view(self) -> None:
        if self._cur():
            self.app.push_screen(ImageScreen(self._cur()))

    def action_mode(self) -> None:
        _cycle_mode(self.app)
        self._subtitle()
        self.query_one("#g-preview", ImageView).redraw()

    def action_external(self) -> None:
        if self._cur():
            _open_external(self._cur())

    def action_paint(self) -> None:
        self.app.make_wallpaper(then=self.action_reload)

    def repaint(self) -> None:
        self.action_reload()

"""Agent mode: the deck as a tool for a program (or for Claude).

Two surfaces, both pure JSON:
  celestrium deck --json console            one view, printed once
  celestrium deck --json object "T CrB"
  celestrium deck --agent                   line protocol on stdin/stdout

Line protocol: one JSON object per line in, one per line out. Every reply has "ok" and echoes "id" if given.
  {"cmd": "help"}
  {"cmd": "console"}                                   the morning view (sky, streams, alerts, calendar, T CrB)
  {"cmd": "alerts", "days": 7, "act_only": true}
  {"cmd": "calendar"}
  {"cmd": "object", "name": "RS Oph", "parts": ["resolve", "gaia", "ztf", "visibility", "context"], "refresh": false}
Archive answers are cached under data/deck/cache (Gaia DR3 for good, ZTF 3 days, names 30 days; errors never).
  {"cmd": "table", "names": ["T CrB", "RS Oph"], "parts": ["resolve", "gaia"]}    one flat row per object
  {"cmd": "tonight", "min_alt": 30, "cls": "rn", "limit": 20}   programme targets up in the dark tonight
  {"cmd": "sky"}                                       site sky state (LST, Sun, Moon, dark window)
  {"cmd": "sky_at", "utc": "2026-12-01T02:00", "min_alt": 0}   alt/az of every target, Sun, Moon, dipoles
  {"cmd": "binary", "q": 0.69, "incl": 61, "phase": 0.38, "cols": 44, "rows": 14}   wireframe as text lines
  {"cmd": "export", "kind": "lightcurve|finding|binary|wallpaper", "name": "...", "palette": "ink"}
  {"cmd": "quit"}
Errors are values ({"ok": false, "error": "..."}), never stack traces, so the caller can keep the session.
"""
from __future__ import annotations

import json
import sys
from typing import Dict

from . import model

PARTS = ("resolve", "gaia", "ztf", "visibility", "context")


def _object(name: str, parts=PARTS, refresh: bool = False) -> Dict:
    return model.object_view(name, parts, refresh)


def handle(req: Dict) -> Dict:
    cmd = req.get("cmd", "")
    if cmd == "health":
        return model.health(int(req.get("days", 7)))
    if cmd == "help":
        return {"commands": ["help", "console", "alerts", "calendar", "object", "table", "tonight", "sky", "sky_at", "binary",
                             "health",
                             "export", "quit"],
                "doc": __doc__}
    if cmd == "console":
        return model.console()
    if cmd == "alerts":
        a = model.alerts(days=int(req.get("days", 7)), limit=int(req.get("limit", 60)))
        if req.get("act_only"):
            a["items"] = [i for i in a["items"] if i["act"]]
        return a
    if cmd == "calendar":
        return model.calendar(int(req.get("horizon_days", 400)))
    if cmd == "sky":
        from . import sky
        return sky.now()
    if cmd == "sky_at":
        from datetime import datetime, timezone
        w = datetime.fromisoformat(req["utc"]).replace(tzinfo=timezone.utc) if req.get("utc") else None
        return model.sky_at(w, float(req.get("min_alt", 0)))
    if cmd == "object":
        return _object(req["name"], req.get("parts", PARTS), bool(req.get("refresh")))
    if cmd == "table":
        return model.table(list(req["names"]), tuple(req.get("parts", ("resolve", "gaia"))))
    if cmd == "tonight":
        return model.tonight(float(req.get("min_alt", 30)), req.get("cls"), int(req.get("limit", 40)))
    if cmd == "binary":
        from .wire import Binary
        b = Binary(q=float(req.get("q", 0.69)), incl_deg=float(req.get("incl", 61)), phase=float(req.get("phase", 0)))
        return {"model": True, "lines": b.draw(int(req.get("cols", 44)), int(req.get("rows", 14))).lines()}
    if cmd == "export":
        from . import export
        kind = req.get("kind")
        if kind == "wallpaper":
            p = export.wallpaper(palette=req.get("palette"), width=int(req.get("width", 3840)),
                                 height=int(req.get("height", 2160)), seed=req.get("seed"))
        elif kind == "binary":
            from .wire import _BUILTIN_HINTS
            hint = _BUILTIN_HINTS.get(str(req.get("name", "tcrb")).replace(" ", "").lower())
            if hint is None:
                hint = {"q": float(req["q"]), "incl_deg": float(req["incl"])}
            p = export.binary(hint, float(req.get("phase", model.tcrb()["phase"])), req.get("name", "T CrB"),
                              palette=req.get("palette") or "ink")
        elif kind in ("lightcurve", "finding"):
            v = _object(req["name"], ("resolve", "gaia", "ztf") if kind == "lightcurve" else ("resolve", "gaia"))
            if "error" in v["resolve"]:
                return {"ok": False, "error": v["resolve"]["error"]}
            p = export.lightcurve(v) if kind == "lightcurve" else export.finding(v, fov_arcmin=float(req.get("fov", 6)))
        else:
            return {"ok": False, "error": f"unknown export kind {kind!r}"}
        return {"path": str(p)}
    return {"ok": False, "error": f"unknown cmd {cmd!r}; try {{\"cmd\": \"help\"}}"}


def _dump(obj) -> str:
    return json.dumps(obj, default=lambda o: o.item() if hasattr(o, "item") else str(o), ensure_ascii=False)


def serve(stdin=None, stdout=None) -> None:
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    stdout.write(_dump({"ok": True, "hello": "celestrium deck agent", "protocol": 1}) + "\n"); stdout.flush()
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError as e:
            stdout.write(_dump({"ok": False, "error": f"bad json: {e}"}) + "\n"); stdout.flush()
            continue
        if req.get("cmd") == "quit":
            stdout.write(_dump({"ok": True, "bye": True, "id": req.get("id")}) + "\n"); stdout.flush()
            return
        try:
            out = handle(req)
            out = out if isinstance(out, dict) else {"result": out}
            out.setdefault("ok", "error" not in out or out.get("ok", True))
        except Exception as e:  # noqa: BLE001 - errors are values
            out = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        if "id" in req:
            out["id"] = req["id"]
        stdout.write(_dump(out) + "\n"); stdout.flush()


def once(view: str, arg: str = "") -> str:
    if view == "console":
        return _dump(model.console())
    if view == "object":
        return _dump(_object(arg))
    return _dump(handle({"cmd": view, "name": arg}))

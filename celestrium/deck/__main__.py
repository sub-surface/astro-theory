"""python -m celestrium.deck [console|object NAME] [--json VIEW [ARG]] [--agent] [--selftest] [--version]"""
import sys


def selftest() -> int:
    """Offline checks an installed deck can run anywhere: where it reads and writes, and that the views build."""
    import json
    from . import __version__, model, paths, sky
    out = {"version": __version__, "mode": paths.MODE, "read_root": str(paths.ROOT), "state": str(paths.STATE),
           "cache": str(paths.CACHE), "site_set": sky.site() is not None}
    ok = True
    for name, fn in (("calendar", model.calendar), ("tcrb", model.tcrb), ("sky", sky.now), ("repo", model.repo)):
        d = model._guard(fn)
        good = isinstance(d, dict) and "error" not in d
        ok &= good
        out[name] = "ok" if good else d.get("error", "bad")
    sys.stdout.write(json.dumps(out, indent=1) + chr(10))
    return 0 if ok else 1


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--version" in argv:
        from . import __version__
        sys.stdout.write(f"celestrium-deck {__version__}" + chr(10)); return
    if "--selftest" in argv:
        raise SystemExit(selftest())
    if "--agent" in argv:
        from .agent import serve
        serve(); return
    if "--json" in argv:
        i = argv.index("--json")
        view = argv[i + 1] if len(argv) > i + 1 else "console"
        arg = " ".join(argv[i + 2:])
        from .agent import once
        sys.stdout.write(once(view, arg) + chr(10)); return
    start = argv[0] if argv else ""
    from .app import run
    run(start=start, obj=" ".join(argv[1:]))


if __name__ == "__main__":
    main()

"""python -m celestrium.deck [console|object NAME] [--json VIEW [ARG]] [--agent]"""
import sys


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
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

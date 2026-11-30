"""Build the public `celestrium-deck` wheel and sdist from this checkout.

The wheel holds the deck and the few modules it imports (net, alerts, archives.resolvers, archives.cutouts),
plus the snapshot (scripts/infra/deck_snapshot.py), staged into a fresh build/deck-<stamp>/ folder with its own
pyproject. Nothing outside that list ships: no ledger, no data/, no .env, no other programme code.

    python scripts/infra/build_deck.py            # -> dist/deck/celestrium_deck-<ver>-py3-none-any.whl + sdist
    python scripts/infra/build_deck.py --check    # also install into a fresh venv and run --selftest there
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / "celestrium"
SHIP = ["net.py", "alerts.py", "archives/__init__.py", "archives/resolvers.py", "archives/cutouts.py"]
DIST = ROOT / "dist" / "deck"
DEPS = ["numpy>=1.24", "astropy>=6.0", "astroquery>=0.4.10", "pyvo>=1.5", "requests>=2.28", "rich>=13.0",
        "textual>=8.0", "pillow>=10.0", "matplotlib>=3.7", "platformdirs>=3.0"]
FORBIDDEN = [r"\.env$", r"^(?!celestrium/deck/snapshot/)(.*/)?data/", r"ledger\.md$", r"settings\.json$",
             r"health\.jsonl$", r"\.(npz|fits|db|sqlite)$"]   # data/ only inside the snapshot


def version() -> str:
    m = re.search(r'__version__ = "([^"]+)"', (PKG / "deck" / "__init__.py").read_text(encoding="utf-8"))
    return m.group(1)


PYPROJECT = """[build-system]
requires = ["setuptools>=61.0"]
build-backend = "setuptools.build_meta"

[project]
name = "celestrium-deck"
version = "{ver}"
description = "A terminal instrument for the night sky: what's up tonight, any object by name, live archives, Braille plots."
readme = "README.md"
requires-python = ">=3.10"
license = {{text = "MIT"}}
dependencies = {deps}
keywords = ["astronomy", "terminal", "tui", "textual", "observing", "sky"]
classifiers = [
    "Environment :: Console",
    "Intended Audience :: Science/Research",
    "License :: OSI Approved :: MIT License",
    "Programming Language :: Python :: 3",
    "Topic :: Scientific/Engineering :: Astronomy",
]

[project.optional-dependencies]
env = ["python-dotenv>=1.0"]

[project.urls]
Homepage = "https://astro.subsurfaces.net"

[project.scripts]
celestrium-deck = "celestrium.deck.__main__:main"

[tool.setuptools]
include-package-data = true

[tool.setuptools.packages.find]
where = ["."]
include = ["celestrium*"]

[tool.setuptools.package-data]
"celestrium.deck" = ["snapshot/**/*"]
"""

INIT = '"""Celestrium: the deck and the archive helpers it uses. Run `celestrium-deck`."""\n'


def stage() -> Path:
    out = ROOT / "build" / f"deck-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
    dst = out / "celestrium"
    dst.mkdir(parents=True)
    (dst / "__init__.py").write_text(INIT, encoding="utf-8")
    for rel in SHIP:
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PKG / rel, dst / rel)
    shutil.copytree(PKG / "deck", dst / "deck", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copyfile(ROOT / "packaging" / "deck" / "README.md", out / "README.md")
    shutil.copyfile(ROOT / "packaging" / "deck" / "LICENSE", out / "LICENSE")
    deps = "[\n" + "".join(f'    "{d}",\n' for d in DEPS) + "]"
    (out / "pyproject.toml").write_text(PYPROJECT.format(ver=version(), deps=deps), encoding="utf-8")
    bad = [str(p.relative_to(out)).replace("\\", "/") for p in out.rglob("*") if p.is_file()
           if any(re.search(f, str(p.relative_to(out)).replace("\\", "/")) for f in FORBIDDEN)]
    if bad:
        raise SystemExit(f"refusing to build, private-looking files staged: {bad}")
    return out


def check(wheel: Path) -> None:
    env = ROOT / "build" / f"venv-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
    subprocess.run(["uv", "venv", str(env), "--python", "3.12", "-q"], check=True)
    py = env / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    subprocess.run(["uv", "pip", "install", "-q", "--python", str(py), str(wheel)], check=True)
    exe = env / ("Scripts/celestrium-deck.exe" if sys.platform == "win32" else "bin/celestrium-deck")
    tmp = env / "cwd"
    tmp.mkdir()                                       # run from an empty folder, far from the checkout
    subprocess.run([str(exe), "--version"], check=True, cwd=tmp)
    subprocess.run([str(exe), "--selftest"], check=True, cwd=tmp)
    print(f"ok: installed and self-tested in {env}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    import json
    npm = ROOT / "packaging" / "npm"
    pj = json.loads((npm / "package.json").read_text(encoding="utf-8"))
    if pj["pythonVersion"] != version():
        raise SystemExit(f"packaging/npm/package.json pythonVersion {pj['pythonVersion']} != deck {version()}: "
                         "bump both together")
    for f in ("README.md", "LICENSE"):                # the npm page shows the same readme as PyPI
        shutil.copyfile(ROOT / "packaging" / "deck" / f, npm / f)
    subprocess.run([sys.executable, str(ROOT / "scripts" / "infra" / "deck_snapshot.py")], check=True)
    out = stage()
    DIST.mkdir(parents=True, exist_ok=True)
    subprocess.run(["uv", "build", "--out-dir", str(DIST), str(out)], check=True)
    wheel = DIST / f"celestrium_deck-{version()}-py3-none-any.whl"
    print(f"built {wheel.relative_to(ROOT)} from {out.relative_to(ROOT)}")
    if a.check:
        check(wheel)


if __name__ == "__main__":
    main()

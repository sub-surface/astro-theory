"""Run the `hist` stage of cms2012_dimuon.py on Modal: download the 2.2 GB file in a data-centre container,
histogram it there, return the npz bytes. Same code path (celestrium/particles/dimuon.py and the script are mounted).

    PYTHONIOENCODING=utf-8 PYTHONUTF8=1 modal run scripts/particles/modal_dimuon_hist.py
"""
from __future__ import annotations

from pathlib import Path

import modal

_P = Path(__file__).resolve().parents
ROOT = _P[2] if len(_P) > 2 else Path("/root")  # inside the Modal container the file sits at /root/
image = (modal.Image.debian_slim(python_version="3.12").apt_install("curl")
         .pip_install("numpy", "scipy", "uproot", "awkward")
         .add_local_dir(ROOT / "celestrium" / "particles", "/root/celestrium/particles")
         .add_local_file(ROOT / "scripts" / "particles" / "cms2012_dimuon.py", "/root/cms2012_dimuon.py"))
app = modal.App("celestrium-dimuon-hist", image=image)
URL = ("https://opendata.cern.ch/eos/opendata/cms/derived-data/AOD2NanoAODOutreachTool/"
       "Run2012BC_DoubleMuParked_Muons.root")


@app.function(cpu=4.0, memory=8192, timeout=3600)
def hist() -> bytes:
    import subprocess, sys, types
    subprocess.run(["curl", "-sSL", "--retry", "5", "-o", "/tmp/mu.root", URL], check=True)
    pkg = types.ModuleType("celestrium"); pkg.__path__ = ["/root/celestrium"]; sys.modules["celestrium"] = pkg
    sys.path.insert(0, "/root")
    import cms2012_dimuon as S
    from pathlib import Path as P
    S.DATA = P("/tmp/out"); S.HIST = S.DATA / "dimuon_hist.npz"
    S.stage_hist("/tmp/mu.root")
    return S.HIST.read_bytes()


@app.local_entrypoint()
def main():
    b = hist.remote()
    out = ROOT / "data" / "collider" / "cms2012" / "dimuon_hist.npz"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(b)
    print("wrote", out, len(b), "bytes")

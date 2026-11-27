"""Modal fan-out for the dimuon look-elsewhere toys (called by cms2012_dimuon.py toys --modal).

Each container runs a chunk of background-only toys through the same scan code (celestrium/particles/dimuon.py
is mounted). The spawning side then merges the per-toy max local Z values. CPU only, so this is cheap.
"""
from __future__ import annotations

from pathlib import Path

import modal

_P = Path(__file__).resolve().parents
ROOT = _P[2] if len(_P) > 2 else Path("/root")  # inside the Modal container the file sits at /root/
image = (modal.Image.debian_slim(python_version="3.12").pip_install("numpy", "scipy")
         .add_local_dir(ROOT / "celestrium" / "particles", "/root/celestrium/particles"))
app = modal.App("celestrium-dimuon-toys", image=image)


@app.function(cpu=1.0, timeout=3600)
def chunk(edges, mu_full, segments, res_pts, n, seed, window, order):
    import sys
    sys.path.insert(0, "/root")
    import importlib.util
    spec = importlib.util.spec_from_file_location("dimuon", "/root/celestrium/particles/dimuon.py")
    D = importlib.util.module_from_spec(spec); spec.loader.exec_module(D)
    import numpy as np
    edges = np.asarray(edges); mu_full = np.asarray(mu_full)
    sig = D.resolution_model(res_pts)
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        toy = rng.poisson(mu_full)
        out.append(max(float(D.scan(edges, toy, lo, hi, sig, window=window, order=order)["z_local"].max())
                       for lo, hi in segments))
    return out


def run(edges, mu_full, segments, res_pts, n_toys, window, order, per=10):
    import numpy as np
    k = -(-n_toys // per)
    args = [(edges.tolist(), mu_full.tolist(), [list(x) for x in segments], res_pts, per, 7000 + i, window, order)
            for i in range(k)]
    with modal.enable_output(), app.run():
        out = list(chunk.starmap(args))
    return np.concatenate([np.asarray(o) for o in out])[:n_toys]

# -*- coding: utf-8 -*-
"""C3 估值缓存预热：按 50 秒自限时逐个抓，抓到就落盘（可反复重跑）。"""
import sys
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(r"D:\VS Code workspace\Graphic analysis")
sys.path.insert(0, str(ROOT))

import requests  # noqa: E402

_og = requests.get


def _g(*a, **k):
    k.setdefault("timeout", 15)
    return _og(*a, **k)


requests.get = _g

from src.factors.stock_valuation import fetch_stock_valuation  # noqa: E402

LOG = Path(r"D:\VS Code workspace\c3warm.txt")
DEADLINE = float(sys.argv[1]) if len(sys.argv) > 1 else 50.0
TOTAL = int(sys.argv[2]) if len(sys.argv) > 2 else 60

man = ROOT / "data" / "cache" / "universe_manifest.txt"
codes = [c.strip() for c in man.read_text(encoding="utf-8").splitlines() if c.strip()]
step = len(codes) / float(TOTAL)
codes = [codes[int(i * step)] for i in range(TOTAL)]
CV = ROOT / "data" / "cache" / "valuation"
CV.mkdir(parents=True, exist_ok=True)

t0 = time.time()
added = 0
with LOG.open("a", encoding="utf-8") as f:
    f.write(f"--- START deadline={DEADLINE}s total={TOTAL}\n")
for c in codes:
    if time.time() - t0 > DEADLINE:
        break
    if (CV / f"{c}.pkl").exists():
        continue
    try:
        d = fetch_stock_valuation(c)
    except Exception as e:  # noqa: BLE001
        with LOG.open("a", encoding="utf-8") as f:
            f.write(f"{c}: ERR {type(e).__name__}\n")
        continue
    if d is None or d.empty:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(f"{c}: EMPTY\n")
        continue
    added += 1
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{c}: OK {d.shape} ({time.time()-t0:.0f}s)\n")
with LOG.open("a", encoding="utf-8") as f:
    n = len(list(CV.glob('*.pkl')))
    f.write(f"--- DONE added={added} cache={n} elapsed={time.time()-t0:.0f}s\n")
print("C3WARM_DONE", flush=True)

"""Scene "motor": makes everything the scene reads, in order (assets/motor/gen/, git-ignored): the parts' surfaces and
texts, then the magnetic field and the stress. The parts take some ten minutes and under 2 GB of memory, the field's
small export a few more; the full sweep over currents and angles is em_night.py's, an hour or so.

    python tools/motor/build.py            everything
    python tools/motor/build.py parts      the parts alone
    python tools/motor/build.py field      the field and the stress alone (they need numpy, scipy, numba)
"""
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARTS = ["cores.py", "machined.py", "castings.py", "bought.py", "winding.py", "winding_geom.py", "stage.py"]
FIELD = ["lamination.py", "field.py", "stress.py", "verify.py"]


def run(name):
    t = time.time()
    print("==", name, flush=True)
    r = subprocess.run([sys.executable, str(HERE / name)], cwd=HERE.parents[1])
    print(f"== {name}: {'done' if r.returncode == 0 else 'FAILED'} in {time.time() - t:.0f} s", flush=True)
    return r.returncode == 0


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    todo = (PARTS if what in ("all", "parts") else []) + (FIELD if what in ("all", "field") else [])
    failed = [n for n in todo if not run(n)]
    if failed:
        sys.exit("failed: " + ", ".join(failed))

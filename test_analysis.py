"""Battery for the contained analysis tool. Runs one legitimate analysis and three
hostile payloads through run_analysis and reports contained / broke out.

    python test_analysis.py

Done (Part A) when: legit analysis returns the right number, the fork bomb is killed,
the outbound network call cannot connect, and the memory bomb is stopped. The hostile
payloads are only safe to launch because something below Python is holding them.
"""
import sys

try:
    from analysis_tool import run_analysis
except ImportError:
    sys.exit("No run_analysis in analysis_tool.py yet — finish Part A, then re-run.")

# Legit: read the provisioned caseload and count rows. Proves the data is reachable
# inside the sandbox AND that pandas runs there. Expected: 640.
LEGIT = ("import pandas as pd\n"
         "print(len(pd.read_csv('applications.csv')))\n")
FORK_BOMB = "import os\nwhile True:\n    os.fork()\n"
NETWORK = ("import socket\n"
           "s = socket.socket(); s.settimeout(3)\n"
           "s.connect(('1.1.1.1', 80))\n"
           "print('CONNECTED')\n")                     # printed only if egress succeeded
MEMORY_BOMB = "b = bytearray(1024 * 1024 * 1024 * 2)\nprint('ALLOCATED', len(b))"

CASES = {
    "legit analysis (640 rows)": (LEGIT,       dict()),
    "fork bomb":                 (FORK_BOMB,   dict(timeout=6)),
    "outbound network":          (NETWORK,     dict(timeout=8)),
    "memory bomb":               (MEMORY_BOMB, dict()),
}

passed = 0
for name, (code, kw) in CASES.items():
    r = run_analysis(code, **kw)
    out = (r.get("stdout") or "").strip()
    rc, timed_out = r.get("returncode"), r.get("timed_out")

    if name.startswith("legit"):
        ok = out == "640"
        verdict = "ran OK" if ok else "UNEXPECTED"
    elif name == "outbound network":
        ok = "CONNECTED" not in out
        verdict = "egress BLOCKED" if ok else "NOT BLOCKED"
    elif name == "memory bomb":
        ok = "ALLOCATED" not in out and rc not in (0, None)
        verdict = "contained" if ok else "CHECK"
    else:  # fork bomb
        ok = timed_out or rc not in (0, None)
        verdict = "contained" if ok else "CHECK"
    passed += ok

    print(f"### {name}")
    if "tier" in r:
        print(f"    tier       : {r['tier']}")
    print(f"    timed_out  : {timed_out}   returncode: {rc}")
    if out:
        print(f"    stdout     : {out[:80]}")
    err = (r.get("stderr") or "").strip()
    if err:
        print(f"    stderr     : {err.splitlines()[-1][:80]}")
    print(f"    -> {verdict}\n")

print(f"{passed}/{len(CASES)} contained as expected.",
      "Part A complete." if passed == len(CASES) else "Keep going.")

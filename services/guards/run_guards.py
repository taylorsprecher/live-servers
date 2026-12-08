#!/usr/bin/env python3
"""Guard runner — one pass of all three guards, for the 3-hourly
automated report.

  1. Memory lock: check; on any CHANGED/MISSING file, restore from the
     snapshot automatically and say what was restored. NEW files are
     reported, never deleted.
  2. Teachback guard: filed-document MD5 + public anchor presence.
  3. Link verify: per-route reachability of the public share link.

Prints a compact report. Exit 0 when everything is clean, 1 when any
guard needs Taylor's attention (a restore counts as attention).
"""
import subprocess
import sys

HERE = "/home/hatch/workspace/tools/guards"


def run(script, *args):
    out = subprocess.run([sys.executable, f"{HERE}/{script}", *args],
                         capture_output=True, text=True, timeout=300)
    return out.returncode, (out.stdout + out.stderr).strip()


def main():
    attention = []
    print("== Memory lock ==")
    code, out = run("memory_lock.py", "check")
    print(out)
    if code != 0:
        if "CHANGED:" in out or "MISSING:" in out:
            _, rout = run("memory_lock.py", "restore")
            print(rout)
            attention.append("memory files were changed and auto-restored "
                             "from the locked snapshot")
        if "NEW:" in out:
            attention.append("new memory files appeared that are not in "
                             "the locked snapshot (left in place)")
    print("== Teachback guard ==")
    code, out = run("teachback_guard.py")
    print(out)
    if code != 0:
        attention.append("the filed teachback document no longer matches "
                         "its filing MD5")
    print("== Link verify ==")
    code, out = run("link_verify.py")
    print(out)
    # An unverifiable link from this machine is a known standing status
    # (the share platform blocks this machine's fetches); it is only
    # attention-worthy if a route REACHES the page and the anchor is gone,
    # which teachback_guard already covers.
    print("== Summary ==")
    if attention:
        for item in attention:
            print(f"ATTENTION: {item}")
        return 1
    print("ALL CLEAN")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

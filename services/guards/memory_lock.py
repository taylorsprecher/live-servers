#!/usr/bin/env python3
"""Memory lock — snapshot Taylor's memory files, detect any change,
and restore changed or missing files from the verified snapshot.

Scope: ~/MEMORY.md and every .md under ~/memory/, EXCLUDING the
runtime-managed ~/memory/bank/ and ~/memory/index/ trees (the runtime
regenerates those; they are never locked, read for restore, or touched).

Modes:
  snapshot  Record sha256 + a full copy of every in-scope file.
  check     Compare the live files against the snapshot; print
            CHANGED / MISSING / NEW lists. Exit 1 if any differ.
  restore   Copy back every CHANGED or MISSING file from the snapshot.
            NEW files are reported but never deleted.

A change is only ever "accepted" by running snapshot again, which is
the deliberate re-baseline step.

Usage:
  memory_lock.py snapshot|check|restore [--root DIR] [--state DIR]
Defaults: --root ~ (files resolved as ~/MEMORY.md and ~/memory/**),
--state ~/workspace/tools/guards/state/memory_lock
"""
import argparse
import hashlib
import json
import os
import shutil
import sys

EXCLUDED_DIRS = {"bank", "index"}


def collect(root):
    """Return {relative_path: absolute_path} for every in-scope file."""
    found = {}
    top = os.path.join(root, "MEMORY.md")
    if os.path.isfile(top):
        found["MEMORY.md"] = top
    memdir = os.path.join(root, "memory")
    for dirpath, dirnames, filenames in os.walk(memdir):
        rel_dir = os.path.relpath(dirpath, memdir)
        parts = [] if rel_dir == "." else rel_dir.split(os.sep)
        if parts and parts[0] in EXCLUDED_DIRS:
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS]
        for name in filenames:
            if name.endswith(".md"):
                rel = os.path.join("memory", rel_dir, name) if rel_dir != "." \
                    else os.path.join("memory", name)
                found[rel] = os.path.join(dirpath, name)
    return found


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_baseline(state):
    with open(os.path.join(state, "baseline.json")) as fh:
        return json.load(fh)


def cmd_snapshot(root, state):
    files = collect(root)
    os.makedirs(os.path.join(state, "files"), exist_ok=True)
    baseline = {}
    for rel, path in sorted(files.items()):
        dest = os.path.join(state, "files", rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(path, dest)
        baseline[rel] = {"sha256": sha256(path),
                         "size": os.path.getsize(path)}
    with open(os.path.join(state, "baseline.json"), "w") as fh:
        json.dump(baseline, fh, indent=1, sort_keys=True)
    print(f"SNAPSHOT OK: {len(baseline)} files locked")
    return 0


def diff(root, state):
    baseline = load_baseline(state)
    live = collect(root)
    changed, missing, new = [], [], []
    for rel, meta in baseline.items():
        if rel not in live:
            missing.append(rel)
        elif sha256(live[rel]) != meta["sha256"]:
            changed.append(rel)
    for rel in live:
        if rel not in baseline:
            new.append(rel)
    return baseline, changed, missing, new


def cmd_check(root, state):
    _, changed, missing, new = diff(root, state)
    for rel in changed:
        print(f"CHANGED: {rel}")
    for rel in missing:
        print(f"MISSING: {rel}")
    for rel in new:
        print(f"NEW: {rel}")
    if not (changed or missing or new):
        print("CHECK OK: all locked files match the snapshot")
        return 0
    print(f"CHECK: {len(changed)} changed, {len(missing)} missing, "
          f"{len(new)} new")
    return 1


def cmd_restore(root, state):
    baseline, changed, missing, new = diff(root, state)
    restored = 0
    for rel in changed + missing:
        src = os.path.join(state, "files", rel)
        dest = os.path.join(root, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(src, dest)
        ok = sha256(dest) == baseline[rel]["sha256"]
        print(f"RESTORED: {rel} (verified={ok})")
        restored += 1
    for rel in new:
        print(f"NEW (left in place, not in snapshot): {rel}")
    print(f"RESTORE DONE: {restored} files restored")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["snapshot", "check", "restore"])
    ap.add_argument("--root", default=os.path.expanduser("~"))
    ap.add_argument("--state", default=os.path.expanduser(
        "~/workspace/tools/guards/state/memory_lock"))
    args = ap.parse_args()
    if args.mode == "snapshot":
        return cmd_snapshot(args.root, args.state)
    if not os.path.isfile(os.path.join(args.state, "baseline.json")):
        print("NO SNAPSHOT: run snapshot first")
        return 2
    if args.mode == "check":
        return cmd_check(args.root, args.state)
    return cmd_restore(args.root, args.state)


if __name__ == "__main__":
    sys.exit(main())

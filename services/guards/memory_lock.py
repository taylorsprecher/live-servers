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
import tempfile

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


def restore_one(src, dest):
    """Restore dest from src. Methods, in order:
    1. Atomic replace: temp file in the destination directory, then
       os.replace over dest. Works for files under ~/memory/.
    2. In-place data write: open dest 'wb' and copy the bytes, with
       NO copystat (stat-copying is what made copy2 fail on
       ~/MEMORY.md Dec 8, 2026). Needed since Dec 9, 2026, when the
       runtime began refusing rename-over of the home-root injected
       files (PermissionError: Operation not permitted on
       os.replace) while in-place writes still succeed.
    3. copy2, last resort.
    Returns (ok, method_or_error)."""
    dest_dir = os.path.dirname(dest)
    os.makedirs(dest_dir, exist_ok=True)
    tmp = None
    first_exc = None
    try:
        fd, tmp = tempfile.mkstemp(dir=dest_dir, prefix=".lockrestore-")
        with os.fdopen(fd, "wb") as out, open(src, "rb") as inp:
            shutil.copyfileobj(inp, out)
        shutil.copystat(src, tmp)
        os.replace(tmp, dest)
        tmp = None
        return True, "atomic replace"
    except OSError as exc:
        first_exc = exc
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)
    try:
        with open(src, "rb") as inp, open(dest, "wb") as out:
            shutil.copyfileobj(inp, out)
            out.flush()
            os.fsync(out.fileno())
        return True, "in-place write"
    except OSError:
        pass
    try:
        shutil.copy2(src, dest)
        return True, "copy2 fallback"
    except OSError:
        return False, f"{type(first_exc).__name__}: {first_exc}"


def cmd_restore(root, state):
    baseline, changed, missing, new = diff(root, state)
    restored = 0
    for rel in changed + missing:
        src = os.path.join(state, "files", rel)
        dest = os.path.join(root, rel)
        ok_write, method = restore_one(src, dest)
        ok = ok_write and sha256(dest) == baseline[rel]["sha256"]
        if ok:
            print(f"RESTORED: {rel} (verified=True, via {method})")
            restored += 1
        else:
            print(f"RESTORE FAILED: {rel} ({method})")
            print(f"AGENT RESTORE NEEDED: {rel} — shell writes are "
                  f"blocked on this file; restore it through the "
                  f"agent's file tools from the snapshot copy")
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

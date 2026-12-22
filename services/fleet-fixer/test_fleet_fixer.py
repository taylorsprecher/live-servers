#!/usr/bin/env python3
"""Simulated-failure tests for fleet_fixer.py.

No Docker daemon and no network: a FakeDocker with scripted
container states and a scripted health function drive one_pass()
through the fix patterns and the anti-flap caps. Run:

    python3 test_fleet_fixer.py
"""
import copy
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fleet_fixer as fx  # noqa: E402


class FakeDocker:
    """states: {name: {"running": bool} or None for missing}.
    start/restart flip the container to running (unless the name
    is in stay_down) and are recorded."""

    def __init__(self, states, stay_down=()):
        self.states = {k: (None if v is None else dict(v))
                       for k, v in states.items()}
        self.stay_down = set(stay_down)
        self.writes = []  # (verb, name)

    def inspect(self, name):
        st = self.states.get(name)
        if st is None:
            return None
        return {"State": {"Running": st["running"],
                          "Status": "running" if st["running"] else "exited"}}

    def start(self, name):
        self._write("start", name)

    def restart(self, name):
        self._write("restart", name)

    def _write(self, verb, name):
        assert name in fx.ALLOWLIST, f"write to non-allowlisted {name}"
        self.writes.append((verb, name))
        if name not in self.stay_down:
            self.states[name] = {"running": True}


class ScriptedHealth:
    """Per-URL queue of ok flags; the last value repeats."""

    def __init__(self, plan):
        self.plan = {u: list(v) for u, v in plan.items()}
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        seq = self.plan.get(url, [True])
        ok = seq.pop(0) if len(seq) > 1 else seq[0]
        return {"ok": ok, "http": 200 if ok else 503,
                "detail": "ok" if ok else "simulated failure"}


def all_up_states():
    return {container: {"running": True} for _k, container, _u in fx.SERVICES}


def health_plan(default=True, **overrides):
    plan = {url: [default] for _k, _c, url in fx.SERVICES if url}
    for key, seq in overrides.items():
        url = dict((k, u) for k, _c, u in fx.SERVICES)[key]
        plan[url] = list(seq)
    return plan


def run_pass(docker, health, state, now, tmp):
    return fx.one_pass(docker=docker, http_get=health, state=state,
                       now=now, sleep=lambda _s: None,
                       log_path=os.path.join(tmp, "log.jsonl"),
                       state_path=os.path.join(tmp, "state.json"))


def fresh_state():
    return {"services": {}}


def main():
    tmp = tempfile.mkdtemp()
    failures = []

    def check(name, cond):
        print(("PASS " if cond else "FAIL ") + name)
        if not cond:
            failures.append(name)

    # 1. Everything healthy: no writes, all_ok.
    docker, health = FakeDocker(all_up_states()), ScriptedHealth(health_plan())
    rec = run_pass(docker, health, fresh_state(), 1_000_000, tmp)
    check("healthy fleet: all_ok, no fixes, no docker writes",
          rec["fleet"]["all_ok"] and not rec["fleet"]["fixes"]
          and docker.writes == [])

    # 2. Container down -> start, verified running.
    states = all_up_states(); states["live-cport"] = {"running": False}
    docker = FakeDocker(states)
    rec = run_pass(docker, ScriptedHealth(health_plan()), fresh_state(),
                   1_000_100, tmp)
    fix = rec["fleet"]["fixes"][0]
    check("down container: started once and verified",
          docker.writes == [("start", "live-cport")]
          and fix["action"] == "start" and fix["verified"]
          and rec["fleet"]["all_ok"])

    # 3. Missing container -> start attempted (docker creates via
    #    compose normally; here start on a missing name is recorded
    #    by the fake as a write and stays unresolved if it cannot
    #    come up: use stay_down to model a container that will not
    #    start).
    states = all_up_states(); states["live-vpn"] = {"running": False}
    docker = FakeDocker(states, stay_down={"live-vpn"})
    rec = run_pass(docker, ScriptedHealth(health_plan()), fresh_state(),
                   1_000_200, tmp)
    check("vpn down and won't start: fix attempted, unresolved, reported",
          docker.writes == [("start", "live-vpn")]
          and rec["fleet"]["fixes"][0]["verified"] is False
          and rec["fleet"]["unresolved"] == ["vpn"]
          and not rec["fleet"]["all_ok"])

    # 4. Health failing: pass 1 no restart (needs 2 consecutive),
    #    pass 2 one restart, health recovers -> verified.
    state = fresh_state()
    docker = FakeDocker(all_up_states())
    health = ScriptedHealth(health_plan(members=[False, False, True]))
    rec1 = run_pass(docker, health, state, 1_001_000, tmp)
    rec2 = run_pass(docker, health, state, 1_001_300, tmp)
    check("health fail x2: no restart on pass 1, one restart on pass 2",
          docker.writes == [("restart", "live-members")]
          and rec1["fleet"]["unresolved"] == ["members"]
          and rec2["fleet"]["fixes"][0]["verified"]
          and rec2["fleet"]["all_ok"])

    # 5. Restart does not cure it: next pass inside the cooldown
    #    is suppressed — no second restart.
    state = fresh_state()
    docker = FakeDocker(all_up_states())
    health = ScriptedHealth(health_plan(maclan=[False]))  # always failing
    run_pass(docker, health, state, 1_002_000, tmp)       # fail 1
    rec = run_pass(docker, health, state, 1_002_300, tmp)  # fail 2 -> restart
    rec = run_pass(docker, health, state, 1_002_600, tmp)  # fail 3, cooldown
    check("uncured failure: one restart, then cooldown suppresses",
          docker.writes == [("restart", "live-maclan")]
          and rec["fleet"]["fixes"][0]["suppressed"] == "cooldown"
          and rec["fleet"]["unresolved"] == ["maclan"])

    # 6. Daily cap: 3 restarts in 24h, the 4th is suppressed.
    state = fresh_state()
    svc = state["services"].setdefault(
        "zillion", {"consecutive_failures": 1, "last_restart": None,
                    "restarts": [1_003_000 - 3600, 1_003_000 - 7200,
                                 1_003_000 - 10800]})
    state["services"]["zillion"] = svc
    docker = FakeDocker(all_up_states())
    health = ScriptedHealth(health_plan(zillion=[False]))
    rec = run_pass(docker, health, state, 1_003_000, tmp)
    check("daily cap: 4th restart in 24h suppressed",
          docker.writes == []
          and rec["fleet"]["fixes"][0]["suppressed"] == "daily_cap")

    # 7. Fix disabled (FLEET_FIX_ENABLED=0): detection only.
    states = all_up_states(); states["live-usb"] = {"running": False}
    docker = FakeDocker(states)
    rec = fx.one_pass(docker=docker,
                      http_get=ScriptedHealth(health_plan()),
                      state=fresh_state(), now=1_004_000,
                      sleep=lambda _s: None,
                      log_path=os.path.join(tmp, "log.jsonl"),
                      state_path=os.path.join(tmp, "state.json"),
                      enabled=False)
    check("fix disabled: down container logged, never started",
          docker.writes == []
          and rec["fleet"]["fixes"][0]["suppressed"] == "fix_disabled"
          and rec["fleet"]["unresolved"] == ["usb"])

    # 8. The DockerClient itself refuses non-allowlisted writes.
    client = fx.DockerClient.__new__(fx.DockerClient)
    try:
        client._write("live-gateway", "restart")
        refused = False
    except ValueError:
        refused = True
    check("docker client refuses non-allowlisted container", refused)

    # 9. State survives a save/load round trip (caps persist).
    st = fresh_state()
    st["services"]["members"] = {"consecutive_failures": 0,
                                 "last_restart": 123, "restarts": [123]}
    path = os.path.join(tmp, "roundtrip.json")
    fx.save_state(st, path)
    check("state round trip", fx.load_state(path) == st)

    print()
    if failures:
        print(f"{len(failures)} FAILURES: {failures}")
        return 1
    print("ALL TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())

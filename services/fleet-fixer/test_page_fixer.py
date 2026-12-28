#!/usr/bin/env python3
"""Simulated-failure tests for page_fixer.py.

No network and no Docker daemon: a scripted HTTP world (whose
pages break and heal on cue), a FakeDocker whose restart can
heal the world, and a FakeRecreate drive one_pass() through the
checks and the fix ladder. Run:

    python3 test_page_fixer.py
"""
import json
import os
import sys
import tempfile
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import page_fixer as pf  # noqa: E402

NOW = datetime(2026, 12, 25, 20, 0, tzinfo=timezone.utc).timestamp()
TODAY = pf.expected_data_date(
    datetime(2026, 12, 25, 20, 0, tzinfo=timezone.utc)).isoformat()

BUY_OK = ("<h2>Card payment is live</h2>"
          "<h2>Or pay by card — right here</h2>")
ADDON_OK = "<h2>Price: $5 as an add-on to the EMS Package</h2>"
LEDGER_OK = json.dumps({
    "status": "ok", "db": True,
    "authnet": {"enabled": True, "configured": True,
                "env": "production"}})


def R(status, body="", location=None):
    return {"status": status, "location": location, "body": body}


class World:
    """The whole public surface, driven by flags the fakes flip."""

    def __init__(self):
        self.card_ok = True
        self.proto_500 = False
        self.redirect_ok = True
        self.callback_ok = True
        self.ledger_ok = True
        self.data_stale = False
        self.gallery = None  # None = not installed; else a status

    def __call__(self, url, follow=True):
        if "/ledger/health" in url:
            if self.ledger_ok:
                return R(200, LEDGER_OK)
            bad = json.dumps({"status": "ok", "authnet": {
                "enabled": True, "configured": True, "env": "sandbox"}})
            return R(200, bad)
        if url == pf.APEX + "/buy" or any(
                url == f"{pf.APEX}/buy/{k}" for k in pf.BUY_KEYS):
            body = BUY_OK if self.card_ok else "<h2>Cash App only</h2>"
            return R(200, body)
        if url == pf.APEX + "/buy/phonolium":
            return R(200, ADDON_OK)
        if url.startswith(pf.MEMBERS + "/members/buy"):
            if not self.redirect_ok:
                return R(200, BUY_OK)
            target = pf.APEX + "/buy" + url[len(pf.MEMBERS + "/members/buy"):]
            return R(301, "", location=target)
        if url.endswith("/members/teachbacks"):
            return R(303, "", location="/members/")
        if "/members/prototypes/" in url:
            return R(500, "boom") if self.proto_500 else R(200, "page")
        if url.endswith("/members/apps"):
            return R(200, "Member Desk Upload MacLAN")
        if url.endswith("/members/attack-watch") or \
                url.endswith("/members/aws-feed"):
            # Member-gated: the standing answer is the 303 gate;
            # the data date is read from the container file by
            # FakeFiles below.
            return R(303, "", location="/members/")
        if any(url == pf.MEMBERS + c for c in pf.GALLERY_CANDIDATES):
            if self.gallery is None:
                return R(404, "nope")
            return R(self.gallery, "gallery")
        raise AssertionError(f"unexpected URL {url}")


class FakeDocker:
    def __init__(self, world, heal_on_restart=False):
        self.world = world
        self.heal_on_restart = heal_on_restart
        self.writes = []

    def inspect(self, name):
        assert name == pf.MEMBERS_CONTAINER
        callback = (pf.EXPECTED_CALLBACK if self.world.callback_ok
                    else "https://members.911transedu.net"
                         "/members/auth0/callback")
        return {"Image": "sha256:good",
                "Config": {"Image": "live-servers-members",
                           "Env": [f"AUTH0_CALLBACK_URL={callback}",
                                   "PUBLIC_BASE_URL="
                                   "https://members.911transedu.net",
                                   "AUTH0_CLIENT_SECRET=never-logged"]}}

    def restart(self, name):
        assert name in pf.fx.ALLOWLIST
        self.writes.append(("restart", name))
        if self.heal_on_restart:
            self.world.card_ok = True
            self.world.proto_500 = False

    def start(self, name):
        self.writes.append(("start", name))


class FakeRecreate:
    def __init__(self, world, image_present=True):
        self.world = world
        self.image_present = image_present
        self.calls = []

    def image_exists(self, image_id):
        return self.image_present

    def recreate_from(self, name, image_id):
        assert name == pf.MEMBERS_CONTAINER
        self.calls.append((name, image_id))
        self.world.card_ok = True
        return "new-container-id"


class FakeFiles:
    """The Docker archive read: page files inside live-members."""

    def __init__(self, world):
        self.world = world

    def read_file(self, name, path):
        assert name == pf.MEMBERS_CONTAINER
        date = "2026-12-01" if self.world.data_stale else TODAY
        return f'<script>{{"updated": "{date}"}}</script>'


def fresh_state(tmp, last_good=True):
    state = pf.load_state(os.path.join(tmp, "no-such-state.json"))
    if last_good:
        state["last_good"] = {"image_id": "sha256:good",
                              "image_ref": "live-servers-members",
                              "ts": "2026-12-25T00:00:00+00:00"}
    return state


def run_pass(world, docker, recreate, state, tmp, enabled=True,
             fleet_state=None):
    return pf.one_pass(http=world, docker=docker, recreate=recreate,
                       archive=FakeFiles(world),
                       state=state, fleet_state=fleet_state or {},
                       now=NOW, sleep=lambda _s: None,
                       log_path=os.path.join(tmp, "log.jsonl"),
                       state_path=os.path.join(tmp, "state.json"),
                       enabled=enabled,
                       refresh_path=os.path.join(
                           tmp, "refresh-requests.jsonl"))


def main():
    tmp = tempfile.mkdtemp()
    failures = []

    def check(name, cond):
        print(("PASS " if cond else "FAIL ") + name)
        if not cond:
            failures.append(name)

    # 1. Everything healthy: all_ok, no writes, last_good kept.
    world = World()
    docker = FakeDocker(world)
    rec = run_pass(world, docker, FakeRecreate(world), fresh_state(tmp), tmp)
    check("healthy surface: all_ok, no fixes, no docker writes",
          rec["pages"]["all_ok"] and not rec["pages"]["fixes"]
          and docker.writes == [])
    check("healthy surface: gallery dormant counts as ok",
          rec["pages"]["checks"]["instagram_gallery"]["ok"]
          and rec["pages"]["checks"]["instagram_gallery"]
          .get("dormant") is True)

    # 2. Card section missing -> re-check -> restart -> healed.
    world = World(); world.card_ok = False
    docker = FakeDocker(world, heal_on_restart=True)
    rec = run_pass(world, docker, FakeRecreate(world), fresh_state(tmp), tmp)
    fix = rec["pages"]["fixes"][0]
    check("missing card section: one restart, verified, resolved",
          docker.writes == [("restart", "live-members")]
          and fix["action"] == "restart" and fix["verified"]
          and rec["pages"]["all_ok"])

    # 3. Restart does not cure -> redeploy from last-good image.
    world = World(); world.card_ok = False
    docker = FakeDocker(world, heal_on_restart=False)
    recreate = FakeRecreate(world)
    rec = run_pass(world, docker, recreate, fresh_state(tmp), tmp)
    actions = [f["action"] for f in rec["pages"]["fixes"]]
    check("uncured by restart: redeploy recreates from last-good image",
          actions == ["restart", "redeploy"]
          and recreate.calls == [("live-members", "sha256:good")]
          and rec["pages"]["fixes"][1]["verified"]
          and rec["pages"]["all_ok"])

    # 4. Last-good image pruned -> redeploy suppressed, unresolved.
    world = World(); world.card_ok = False
    docker = FakeDocker(world)
    recreate = FakeRecreate(world, image_present=False)
    rec = run_pass(world, docker, recreate, fresh_state(tmp), tmp)
    check("last-good image gone: redeploy suppressed, still unresolved",
          rec["pages"]["fixes"][1]["suppressed"]
          == "last_good_image_missing"
          and recreate.calls == []
          and "buy_index" in rec["pages"]["unresolved"])

    # 5. Redirect regression: report-only — no restart, no redeploy.
    world = World(); world.redirect_ok = False
    docker = FakeDocker(world, heal_on_restart=True)
    recreate = FakeRecreate(world)
    rec = run_pass(world, docker, recreate, fresh_state(tmp), tmp)
    check("buy redirect regression: report-only, ladder never fires",
          docker.writes == [] and recreate.calls == []
          and not rec["pages"]["fixes"]
          and "members_buy_redirect" in rec["pages"]["unresolved"])

    # 6. Prototype 500 -> implicated -> restart heals it.
    world = World(); world.proto_500 = True
    docker = FakeDocker(world, heal_on_restart=True)
    rec = run_pass(world, docker, FakeRecreate(world), fresh_state(tmp), tmp)
    check("prototype 500: restart taken and verified",
          docker.writes == [("restart", "live-members")]
          and rec["pages"]["all_ok"])

    # 7. Auth0 callback reverted: report-only (a config value —
    #    no container action can change it).
    world = World(); world.callback_ok = False
    docker = FakeDocker(world, heal_on_restart=True)
    rec = run_pass(world, docker, FakeRecreate(world), fresh_state(tmp), tmp)
    check("auth0 callback wrong: report-only, no restart",
          docker.writes == [] and not rec["pages"]["fixes"]
          and rec["pages"]["unresolved"] == ["auth0_callback_config"])

    # 8. Stale data pages: the attack-watch pair draws the
    #    step-4 refresh request (no container action); the
    #    aws_feed pair stays report-only.
    world = World(); world.data_stale = True
    docker = FakeDocker(world, heal_on_restart=True)
    state = fresh_state(tmp)
    rec = run_pass(world, docker, FakeRecreate(world), state, tmp)
    fix = rec["pages"]["fixes"][0] if rec["pages"]["fixes"] else {}
    req_path = os.path.join(tmp, "refresh-requests.jsonl")
    requests = ([json.loads(ln) for ln in open(req_path)]
                if os.path.exists(req_path) else [])
    check("stale attack-watch date: refresh requested, no restart",
          docker.writes == []
          and len(rec["pages"]["fixes"]) == 1
          and fix.get("action") == "refresh"
          and fix.get("requested") is True
          and sorted(fix.get("reason", []))
              == ["attack_watch_apex", "attack_watch_members"]
          and len(requests) == 1
          and requests[0]["seen"] == {"attack_watch_apex": "2026-12-01",
                                      "attack_watch_members": "2026-12-01"}
          and requests[0]["want"] == TODAY
          and "attack_watch_apex" in rec["pages"]["unresolved"]
          and "aws_feed_apex" in rec["pages"]["unresolved"])

    # 8b. A second stale pass inside the cooldown: the refresh
    #     request is suppressed, and no second line is written.
    rec = run_pass(world, docker, FakeRecreate(world), state, tmp)
    check("stale again within cooldown: refresh suppressed",
          len(rec["pages"]["fixes"]) == 1
          and rec["pages"]["fixes"][0].get("suppressed") == "cooldown"
          and len([ln for ln in open(req_path) if ln.strip()]) == 1)

    # 8c. Fixes disabled + stale: refresh suppressed, no request.
    world = World(); world.data_stale = True
    req_path_c = os.path.join(tmp, "refresh-requests-c.jsonl")
    rec = pf.one_pass(http=world, docker=FakeDocker(world),
                      recreate=FakeRecreate(world),
                      archive=FakeFiles(world), state=fresh_state(tmp),
                      fleet_state={}, now=NOW, sleep=lambda _s: None,
                      log_path=os.path.join(tmp, "log.jsonl"),
                      state_path=os.path.join(tmp, "state.json"),
                      enabled=False, refresh_path=req_path_c)
    check("fix disabled + stale: refresh suppressed, nothing written",
          rec["pages"]["fixes"]
          and rec["pages"]["fixes"][-1].get("suppressed")
              == "fix_disabled"
          and not os.path.exists(req_path_c))

    # 8d. Daily cap reached (3 refreshes in the last 24h, the
    #     last one outside the cooldown): suppressed.
    world = World(); world.data_stale = True
    state = fresh_state(tmp)
    state["fixes"]["refreshes"] = [NOW - 7200, NOW - 7000, NOW - 6800]
    state["fixes"]["last_refresh"] = NOW - 6800
    req_path_d = os.path.join(tmp, "refresh-requests-d.jsonl")
    rec = pf.one_pass(http=world, docker=FakeDocker(world),
                      recreate=FakeRecreate(world),
                      archive=FakeFiles(world), state=state,
                      fleet_state={}, now=NOW, sleep=lambda _s: None,
                      log_path=os.path.join(tmp, "log.jsonl"),
                      state_path=os.path.join(tmp, "state.json"),
                      enabled=True, refresh_path=req_path_d)
    check("refresh daily cap: suppressed, nothing written",
          rec["pages"]["fixes"]
          and rec["pages"]["fixes"][-1].get("suppressed") == "daily_cap"
          and not os.path.exists(req_path_d))

    # 9. Ledger in the wrong env: report-only.
    world = World(); world.ledger_ok = False
    docker = FakeDocker(world, heal_on_restart=True)
    rec = run_pass(world, docker, FakeRecreate(world), fresh_state(tmp), tmp)
    check("ledger authnet env wrong: report-only, no restart",
          docker.writes == [] and not rec["pages"]["fixes"]
          and "ledger_health_apex" in rec["pages"]["unresolved"])

    # 10. Gallery lands (303 gate): discovered, ok, route stored.
    world = World(); world.gallery = 303
    state = fresh_state(tmp)
    rec = run_pass(world, FakeDocker(world), FakeRecreate(world), state, tmp)
    check("gallery appears: route discovered and check ok",
          rec["pages"]["checks"]["instagram_gallery"]["ok"]
          and state["gallery_route"] == "/members/instagram")

    # 11. Gallery 500 after discovery: implicated, ladder fires.
    world = World(); world.gallery = 500
    state = fresh_state(tmp); state["gallery_route"] = "/members/instagram"
    docker = FakeDocker(world, heal_on_restart=True)
    rec = run_pass(world, docker, FakeRecreate(world), state, tmp)
    check("gallery 500: implicated failure is recorded unresolved "
          "when restart cannot heal the world flag",
          "instagram_gallery" in rec["pages"]["unresolved"]
          and docker.writes == [("restart", "live-members")])

    # 12. Fixes disabled: detection only.
    world = World(); world.card_ok = False
    docker = FakeDocker(world, heal_on_restart=True)
    rec = run_pass(world, docker, FakeRecreate(world), fresh_state(tmp),
                   tmp, enabled=False)
    check("fix disabled: failure logged, nothing restarted",
          docker.writes == []
          and rec["pages"]["fixes"][0]["suppressed"] == "fix_disabled"
          and "buy_index" in rec["pages"]["unresolved"])

    # 13. Shared cooldown: the fleet fixer restarted members two
    #     minutes ago -> page restart suppressed; redeploy rung
    #     still available and heals.
    world = World(); world.card_ok = False
    docker = FakeDocker(world)
    recreate = FakeRecreate(world)
    fleet_state = {"services": {"members": {"last_restart": NOW - 120}}}
    rec = run_pass(world, docker, recreate, fresh_state(tmp), tmp,
                   fleet_state=fleet_state)
    check("fleet cooldown: restart suppressed, redeploy still heals",
          docker.writes == []
          and rec["pages"]["fixes"][0]["suppressed"] == "cooldown"
          and rec["pages"]["fixes"][1]["action"] == "redeploy"
          and rec["pages"]["all_ok"])

    # 14. Recreate client refuses any container but live-members.
    client = pf.RecreateClient.__new__(pf.RecreateClient)
    try:
        client._guard("live-gateway")
        refused = False
    except ValueError:
        refused = True
    check("recreate client refuses non-members container", refused)

    # 15. Signature changes with the failure set (report-once key).
    #     A report-only failure is used so the ladder cannot heal
    #     the world mid-pass and legitimately restore the green
    #     signature.
    world_a, world_b = World(), World()
    world_b.redirect_ok = False
    sig_a = run_pass(world_a, FakeDocker(world_a), FakeRecreate(world_a),
                     fresh_state(tmp), tmp)["pages"]["signature"]
    sig_b = run_pass(world_b, FakeDocker(world_b), FakeRecreate(world_b),
                     fresh_state(tmp), tmp)["pages"]["signature"]
    check("signature differs between green and failing surfaces",
          sig_a != sig_b)

    print()
    if failures:
        print(f"{len(failures)} FAILURES: {failures}")
        return 1
    print("ALL TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())

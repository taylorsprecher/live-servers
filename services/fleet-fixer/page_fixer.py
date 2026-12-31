#!/usr/bin/env python3
"""Page fixer — page/flow-level guard + fixer for Taylor's site
surface, the acting companion to fleet_fixer.py's service-level
checks.

Added 2026-12-25 at Taylor's direction: "Make all working.
Build automation to fix" — an extension of the 2026-12-22
standing rule ("Automate fixes" across his sites and services,
wrapped in 24-hour protection). The fleet guard/fixer watch
whether the fleet's SERVICES are up; this module watches whether
the PAGES AND FLOWS Taylor actually uses are right, on both
public hosts (members.911transedu.net and the training site
911transedu.net), and applies the established fix ladder when
they are not.

One pass (run.sh loops it right after fleet_fixer.py, every
${FLEET_FIX_INTERVAL_SECONDS:-300} seconds) runs the checks
below and appends ONE JSON line to /data/guards.log.jsonl —
the same log as every other guard — under a "pages" key, so
the read-only ops-guards-log export and the 24-hour protection
report carry these results with no new pipeline.

CHECKS (each returns ok / not-ok with a detail; a failure
anywhere is data in the line, never a crash):

  buy_index, buy_<key> (ccce, emspr, packet, emspackage):
      GET https://911transedu.net/buy[/<key>], redirects
      followed -> final HTTP 200 AND the card-payment section
      present (the signed-out teaser "Or pay by card" or the
      signed-in form marker id="card-pay" / Accept.dispatchData)
      AND the enforcement wording "Card payment is live".
  buy_phonolium: the combined-product pointer page — HTTP 200
      AND its "Included with the EMS Package" pointer text
      (since 2026-12-31 Phonolium comes with the EMS Package
      and is not sold on its own, so it has no card section of
      its own; the pointer standing is what can break).
  ledger_health (both hosts): GET /ledger/health -> JSON
      status "ok" AND authnet enabled AND configured AND
      env "production".
  members_buy_redirect (bare + the five keys): GET
      https://members.911transedu.net/members/buy[/<key>]
      WITHOUT following -> a 301 to exactly
      https://911transedu.net/buy[/<key>] (the member site
      stopped selling on 2026-12-25; the redirect is the
      standing behaviour).
  teachbacks_gate (both hosts): GET /members/teachbacks
      signed-out -> 303 (the sign-in gate).
  prototype_<slug> (glasslogin, glassui, reviveai, shopadmin,
      dbmonitor, myfinance): GET /members/prototypes/<slug>
      -> 200, or the owner-gate answer (401 / 403, or a 303
      to the sign-in/desk) — never a 5xx, never a 404.
  apps_hub (both hosts): GET /members/apps -> 200 AND no buy
      tiles ("Buy CCCE" / "Buy EMSPR" absent — buys live on
      the training site only since 2026-12-25).
  attack_watch, aws_feed (both hosts): the pages are
      member-gated, so signed-out they must answer the 303
      sign-in gate (a 200 would mean the gate fell open; the
      date is then read from that body instead). The data
      block's "updated" date itself is read from the page
      files inside the live-members container via the Docker
      archive API (a pure read — the gated page cannot show
      it to an anonymous probe) and must be fresh: today's
      America/Los_Angeles date, or yesterday's while the
      local time is before 09:30 (the refresh jobs land
      ~0858-0901 PST; a guard that demanded today's date at
      0600 would cry wolf every morning). A stale ATTACK-WATCH
      date is freshness-tagged and has the ladder's step-4
      refresh rung; a stale AWS-FEED date stays report-only
      (its own daily refresh job owns that page's date).
  auth0_callback_config: the Auth0 return must land members
      on the training site (Taylor, 2026-12-25). The flow's
      /authorize redirect is issued only after a member's
      password sign-in and proceeding would mint an email
      code, so this check NEVER starts a sign-in: it reads
      the value the app will use from the live-members
      container's own configuration (Docker inspect — only
      the AUTH0_CALLBACK_URL and PUBLIC_BASE_URL keys are
      read out of the environment; nothing else in the env
      is touched or logged) and mirrors config.py's own
      computation (env value, else PUBLIC_BASE_URL + BASE +
      "/auth0/callback"). Pass = the effective value is
      https://911transedu.net/members/auth0/callback.
  instagram_gallery: route-exists probe over the candidate
      paths (/members/instagram, /members/instagram-photos,
      /members/gallery, /members/photos on the members host —
      the member site answers unknown paths with a clean 404,
      so any other status means the route exists). While no
      candidate exists the check is DORMANT (ok, "not
      installed yet") — it activates by itself on the pass
      after the gallery page lands, and the discovered route
      is persisted in state. Once active: 200 or the 303
      sign-in gate, never a 5xx.

FIX LADDER for a check still failing after the re-check —
established safe fixes only, in this order:

  1. RE-CHECK once after a short delay. Transients self-clear
     silently (the pass records recovered_on_recheck).
  2. RESTART live-members through fleet_fixer.py's own
     DockerClient (allowlist-enforced), for the checks that
     implicate the members app (buy pages, teachbacks gate,
     prototypes, apps hub, the two data pages when they fail
     at the HTTP level). One restart per incident, however
     many checks are failing. Caps, persisted in
     /data/page-fixer-state.json and coordinated with the
     fleet fixer's own state file beside it: at most one
     restart per 30 minutes (either fixer's restart of
     members starts the shared cooldown), at most 3 restarts
     per rolling 24 hours from this module.
  3. REDEPLOY the last-good state: recreate live-members
     from the members image this module recorded the last
     time a full pass was green (image ID + the container's
     own inspected configuration, environment carried over
     verbatim — so the host .env switches, including the
     card-checkout switch, ride along untouched). At most
     one redeploy per rolling 24 hours, and only after a
     restart in the same incident failed to verify. Why not
     a literal `gh workflow run deploy-members`: the fleet
     host holds no GitHub credentials by design (the
     workflow is dispatched from outside and SSHes in), so
     no process on the host can dispatch it; recreating
     from the recorded last-good image is the on-host
     equivalent of redeploying the last-good state. If the
     recorded image has been pruned from the host, the step
     is suppressed and the failure is report-only.
  4. REFRESH the attack-watch page's data (added 2026-12-28,
     Taylor: "Set page guard to auto fix"). A stale
     attack-watch date is not an app failure — the page is
     fine, its daily refresh job missed — so no container
     action applies. The refresh itself (rebuild the day's
     figures, rewrite the page's data block, commit, push,
     dispatch deploy-members) runs off-host: the fleet host
     holds no GitHub credentials by design (step 3's note),
     so no process here can run it. The on-host rung is the
     request: this module appends one JSON line to
     /data/attack-watch-refresh-requests.jsonl in the shared
     guards-data volume naming the stale checks, the date
     seen and the date wanted, and records the fix in the
     pass line; the off-host consumer that tails the guards
     log (consume_page_guard_refresh.py, beside
     refresh_attack_watch.py) executes the refresh path and
     the page heals on a later pass, which is where the
     verification shows. Caps, persisted in the same state
     file: at most one refresh request per hour, at most 3
     per rolling 24 hours; a suppressed request is recorded
     with its reason (cooldown / daily_cap), never silent.
  5. REPORT-ONLY beyond the ladder: the ledger checks (a
     different service, not the members app), the members
     buy-redirect checks (gateway configuration — the
     gateway is never touched), the aws_feed page's freshness
     failures (its own daily refresh job's domain), and the
     Auth0 callback check (a configuration value — restarting
     or recreating the container cannot change it). Data
     problems, Auth0 tenant issues, and payment-processor
     problems are never improvised on: no fix here touches
     payments, grants, accounts, or any data.

Reporting follows the house pattern: the pass line carries
per-check results, the fixes taken (action, reason, verified),
the unresolved list, and a failure signature; the 24-hour
protection report surfaces a failure or a fix once, then
stays silent until the signature changes.

PAGE_FIX_ENABLED=0 (or FLEET_FIX_ENABLED=0) makes every pass
detection-only: checks + log, no restarts, no redeploys.

Python standard library only; HTTP via urllib, Docker via
fleet_fixer.py's client over the unix socket.
"""
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fleet_fixer as fx  # noqa: E402  (DockerClient, allowlist, caps kin)

LOG = os.environ.get("GUARDS_LOG", "/data/guards.log.jsonl")
STATE_PATH = os.environ.get("PAGE_FIXER_STATE", "/data/page-fixer-state.json")
# Ladder step 4's request channel: one JSON line per refresh
# request, in the same guards-data volume, tailed off-host by
# consume_page_guard_refresh.py (beside refresh_attack_watch.py).
REFRESH_REQUEST_PATH = os.environ.get(
    "PAGE_FIXER_REFRESH_REQUESTS",
    "/data/attack-watch-refresh-requests.jsonl")
FLEET_STATE_PATH = os.environ.get("FIXER_STATE", "/data/fixer-state.json")
ENABLED = (os.environ.get(
    "PAGE_FIX_ENABLED",
    os.environ.get("FLEET_FIX_ENABLED", "1")) == "1")

TIMEOUT = 20
RECHECK_DELAY = 15               # ladder step 1: transient window
SETTLE_SECONDS = 20              # after a restart (fleet fixer's value)
REDEPLOY_SETTLE_SECONDS = 30     # after a recreate
COOLDOWN_SECONDS = 1800          # >= 30 min between members restarts
RESTART_DAILY_CAP = 3            # restarts per rolling 24h (this module)
REDEPLOY_DAILY_CAP = 1           # redeploys per rolling 24h
REFRESH_COOLDOWN_SECONDS = 3600  # >= 1 h between refresh requests
REFRESH_DAILY_CAP = 3            # refresh requests per rolling 24h
DAY_SECONDS = 86400

APEX = "https://911transedu.net"
MEMBERS = "https://members.911transedu.net"
MEMBERS_CONTAINER = "live-members"

BUY_KEYS = ("ccce", "emspr", "packet", "emspackage")
CARD_WORDING = "Card payment is live"
CARD_MARKERS = ("Or pay by card", 'id="card-pay"', "Accept.dispatchData")
ADDON_MARKER = "Included with the EMS Package"
PROTOTYPE_SLUGS = ("glasslogin", "glassui", "reviveai",
                   "shopadmin", "dbmonitor", "myfinance")
GALLERY_CANDIDATES = ("/members/instagram", "/members/instagram-photos",
                      "/members/gallery", "/members/photos")
EXPECTED_CALLBACK = "https://911transedu.net/members/auth0/callback"
DEFAULT_PUBLIC_BASE = "https://members.911transedu.net"
APP_BASE = "/members"


# ------------------------------------------------------------------
# HTTP (stdlib only; follow or don't, both reduced to data)
# ------------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER_FOLLOW = urllib.request.build_opener()
_OPENER_NOFOLLOW = urllib.request.build_opener(_NoRedirect())


def fetch(url, follow=True):
    """One GET reduced to a dict: {status, location, body} or
    {status: None, error}. Never raises. Body capped at 4 MB —
    every marker these checks look for sits far inside that."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    opener = _OPENER_FOLLOW if follow else _OPENER_NOFOLLOW
    try:
        with opener.open(req, timeout=TIMEOUT) as resp:
            return {"status": resp.status,
                    "location": resp.headers.get("Location"),
                    "body": resp.read(4_000_000).decode("utf-8", "replace")}
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(4_000_000).decode("utf-8", "replace")
        except Exception:
            body = ""
        return {"status": exc.code,
                "location": exc.headers.get("Location") if exc.headers else None,
                "body": body}
    except Exception as exc:
        return {"status": None, "location": None, "body": "",
                "error": f"{type(exc).__name__}: {exc}"}


def _fail(detail, **extra):
    out = {"ok": False, "detail": detail}
    out.update(extra)
    return out


def _ok(detail="ok", **extra):
    out = {"ok": True, "detail": detail}
    out.update(extra)
    return out


# ------------------------------------------------------------------
# The checks. Each takes a fetcher (fetch-compatible) so tests can
# drive them with canned responses. Each returns a result dict:
# {ok, detail, http?, implicated} — implicated=True means the
# members app is the suspect and the ladder may act on it.
# ------------------------------------------------------------------

def check_buy_page(http, url, addon=False):
    r = http(url, follow=True)
    if r["status"] is None:
        return _fail(f"unreachable: {r.get('error')}", implicated=True)
    if r["status"] != 200:
        return _fail(f"HTTP {r['status']}", http=r["status"], implicated=True)
    body = r["body"]
    if addon:
        if ADDON_MARKER in body:
            return _ok(http=200)
        return _fail("combined-product pointer text missing", http=200, implicated=True)
    if CARD_WORDING not in body:
        return _fail("card enforcement wording missing", http=200,
                     implicated=True)
    if not any(m in body for m in CARD_MARKERS):
        return _fail("card payment section missing", http=200,
                     implicated=True)
    return _ok(http=200)


def check_ledger_health(http, host):
    r = http(host + "/ledger/health", follow=True)
    if r["status"] is None:
        return _fail(f"unreachable: {r.get('error')}")
    if r["status"] != 200:
        return _fail(f"HTTP {r['status']}", http=r["status"])
    try:
        data = json.loads(r["body"])
    except Exception:
        return _fail("health response is not JSON", http=200)
    authnet = data.get("authnet") or {}
    problems = []
    if data.get("status") != "ok":
        problems.append(f"status={data.get('status')!r}")
    if not authnet.get("enabled"):
        problems.append("authnet not enabled")
    if not authnet.get("configured"):
        problems.append("authnet not configured")
    if authnet.get("env") != "production":
        problems.append(f"authnet env={authnet.get('env')!r}")
    if problems:
        return _fail("; ".join(problems), http=200)
    return _ok(http=200)


def check_members_buy_redirect(http, path, expected_location):
    r = http(MEMBERS + path, follow=False)
    if r["status"] is None:
        return _fail(f"unreachable: {r.get('error')}")
    if r["status"] != 301:
        return _fail(f"HTTP {r['status']} (want 301)", http=r["status"])
    if r["location"] != expected_location:
        return _fail(f"redirects to {r['location']!r} "
                     f"(want {expected_location})", http=301)
    return _ok(http=301)


def check_teachbacks_gate(http, host):
    r = http(host + "/members/teachbacks", follow=False)
    if r["status"] is None:
        return _fail(f"unreachable: {r.get('error')}", implicated=True)
    if r["status"] == 303:
        return _ok(http=303)
    return _fail(f"HTTP {r['status']} (want 303 sign-in gate)",
                 http=r["status"], implicated=True)


def check_prototype(http, slug):
    r = http(f"{MEMBERS}/members/prototypes/{slug}", follow=False)
    if r["status"] is None:
        return _fail(f"unreachable: {r.get('error')}", implicated=True)
    if r["status"] == 200:
        return _ok(http=200)
    if r["status"] in (401, 403):
        return _ok(f"owner-gated (HTTP {r['status']})", http=r["status"])
    if r["status"] == 303:
        return _ok("owner-gated (303 to sign-in)", http=303)
    return _fail(f"HTTP {r['status']}", http=r["status"], implicated=True)


def check_apps_hub(http, host):
    r = http(host + "/members/apps", follow=True)
    if r["status"] is None:
        return _fail(f"unreachable: {r.get('error')}", implicated=True)
    if r["status"] != 200:
        return _fail(f"HTTP {r['status']}", http=r["status"], implicated=True)
    if "Buy CCCE" in r["body"] or "Buy EMSPR" in r["body"]:
        return _fail("a buy tile is back on the Apps Hub", http=200,
                     implicated=True)
    return _ok(http=200)


_UPDATED_RE = re.compile(r'"updated":\s*"(\d{4}-\d{2}-\d{2})"')


def _los_angeles_now(now_utc):
    """(date, seconds since local midnight) for America/Los_Angeles.
    zoneinfo when the image carries tzdata; otherwise the US
    Pacific rules computed by hand (PDT from the second Sunday of
    March to the first Sunday of November)."""
    try:
        from zoneinfo import ZoneInfo
        local = now_utc.astimezone(ZoneInfo("America/Los_Angeles"))
        return local.date(), local.hour * 3600 + local.minute * 60 + local.second
    except Exception:
        year = now_utc.year

        def nth_sunday(month, n):
            first = datetime(year, month, 1, tzinfo=timezone.utc)
            offset = (6 - first.weekday()) % 7  # weekday(): Mon=0..Sun=6
            return first + timedelta(days=offset + 7 * (n - 1))

        pdt_start = nth_sunday(3, 2) + timedelta(hours=10)   # 02:00 PST
        pdt_end = nth_sunday(11, 1) + timedelta(hours=9)     # 02:00 PDT
        offset_hours = -7 if pdt_start <= now_utc < pdt_end else -8
        local = now_utc + timedelta(hours=offset_hours)
        return local.date(), local.hour * 3600 + local.minute * 60 + local.second


def expected_data_date(now_utc):
    """The oldest acceptable "updated" date on the daily-refreshed
    pages: today (Los Angeles) once the ~0901 PST refresh has had
    its window, yesterday before 09:30 local."""
    local_date, local_secs = _los_angeles_now(now_utc)
    if local_secs >= 9 * 3600 + 30 * 60:
        return local_date
    return local_date - timedelta(days=1)


def check_data_page(http, host, path, file_path, file_of, now_utc):
    """Gate standing over HTTP + data-date freshness from the
    page file inside the members container (the pages are
    member-gated, so an anonymous probe never sees the data
    block). file_of: (container path) -> text, or None."""
    r = http(host + path, follow=False)
    if r["status"] is None:
        return _fail(f"unreachable: {r.get('error')}", implicated=True)
    body = None
    if r["status"] == 200:
        body = r["body"]  # gate unexpectedly open: date from here
    elif r["status"] != 303:
        return _fail(f"HTTP {r['status']} (want the 303 sign-in gate)",
                     http=r["status"], implicated=True)
    if body is None:
        try:
            body = file_of(file_path)
        except Exception as exc:
            return _fail(f"page file unreadable: "
                         f"{type(exc).__name__}: {exc}", http=303)
        if body is None:
            return _fail("page file not found in the container", http=303)
    m = _UPDATED_RE.search(body)
    if not m:
        return _fail("no updated date in the data block", http=r["status"])
    want = expected_data_date(now_utc).isoformat()
    if m.group(1) >= want:
        return _ok(http=r["status"], updated=m.group(1))
    # A gated page with a stale date is the refresh jobs'
    # problem, not the app's (implicated False) — but it is
    # tagged freshness=True so the ladder's step-4 refresh
    # rung can pick out the attack-watch failures (the
    # aws_feed failures stay report-only).
    return _fail(f"data date {m.group(1)} is stale (want >= {want})",
                 http=r["status"], updated=m.group(1), freshness=True)


def check_auth0_callback(env_of):
    """env_of: () -> {key: value} read from the live-members
    container's configuration (only the two keys this check
    needs), or None when the container cannot be inspected."""
    try:
        env = env_of()
    except Exception as exc:
        return _fail(f"container inspect failed: "
                     f"{type(exc).__name__}: {exc}")
    if env is None:
        return _fail("live-members container not found")
    effective = (env.get("AUTH0_CALLBACK_URL")
                 or (env.get("PUBLIC_BASE_URL") or DEFAULT_PUBLIC_BASE)
                 + APP_BASE + "/auth0/callback")
    if effective == EXPECTED_CALLBACK:
        return _ok(f"effective callback is the training site")
    return _fail(f"effective callback is {effective} "
                 f"(want {EXPECTED_CALLBACK})")


def check_gallery(http, state):
    """Route-exists probe, then the standing check once the
    gallery lands. state carries the discovered route."""
    route = state.get("gallery_route")
    if route is None:
        for candidate in GALLERY_CANDIDATES:
            r = http(MEMBERS + candidate, follow=False)
            if r["status"] is not None and r["status"] != 404:
                route = candidate
                state["gallery_route"] = route
                break
    if route is None:
        return _ok("not installed yet — check dormant", dormant=True)
    r = http(MEMBERS + route, follow=False)
    if r["status"] is None:
        return _fail(f"unreachable: {r.get('error')}", implicated=True,
                     route=route)
    if r["status"] in (200, 303, 401, 403):
        return _ok(http=r["status"], route=route)
    return _fail(f"HTTP {r['status']}", http=r["status"], implicated=True,
                 route=route)


def run_checks(http, env_of, file_of, state, now_utc):
    """Every check, as {name: result}. Never raises."""
    checks = {}

    def add(name, fn):
        try:
            checks[name] = fn()
        except Exception as exc:  # a check bug is data too
            checks[name] = _fail(f"check error: "
                                 f"{type(exc).__name__}: {exc}",
                                 implicated=True)

    add("buy_index", lambda: check_buy_page(http, APEX + "/buy"))
    for key in BUY_KEYS:
        add(f"buy_{key}",
            lambda k=key: check_buy_page(http, f"{APEX}/buy/{k}"))
    add("buy_phonolium",
        lambda: check_buy_page(http, APEX + "/buy/phonolium", addon=True))
    add("ledger_health_apex", lambda: check_ledger_health(http, APEX))
    add("ledger_health_members", lambda: check_ledger_health(http, MEMBERS))
    add("members_buy_redirect",
        lambda: check_members_buy_redirect(http, "/members/buy",
                                           APEX + "/buy"))
    for key in BUY_KEYS + ("phonolium",):
        add(f"members_buy_redirect_{key}",
            lambda k=key: check_members_buy_redirect(
                http, f"/members/buy/{k}", f"{APEX}/buy/{k}"))
    for label, host in (("apex", APEX), ("members", MEMBERS)):
        add(f"teachbacks_gate_{label}",
            lambda h=host: check_teachbacks_gate(http, h))
        add(f"apps_hub_{label}", lambda h=host: check_apps_hub(http, h))
        add(f"attack_watch_{label}",
            lambda h=host: check_data_page(http, h, "/members/attack-watch",
                                           "/app/attackwatch.html",
                                           file_of, now_utc))
        add(f"aws_feed_{label}",
            lambda h=host: check_data_page(http, h, "/members/aws-feed",
                                           "/app/awsfeed.html",
                                           file_of, now_utc))
    for slug in PROTOTYPE_SLUGS:
        add(f"prototype_{slug}", lambda s=slug: check_prototype(http, s))
    add("auth0_callback_config", lambda: check_auth0_callback(env_of))
    add("instagram_gallery", lambda: check_gallery(http, state))
    return checks


# ------------------------------------------------------------------
# Docker helpers beyond fleet_fixer's client: the container env
# read (two keys only) and the last-good recreate. Writes refuse
# any container but live-members, enforced here as well as in
# fleet_fixer's client.
# ------------------------------------------------------------------

def members_env(docker):
    """{AUTH0_CALLBACK_URL, PUBLIC_BASE_URL} from live-members'
    inspected configuration — the only two env keys this suite
    reads. None when the container does not exist."""
    info = docker.inspect(MEMBERS_CONTAINER)
    if info is None:
        return None
    env = {}
    for item in info.get("Config", {}).get("Env", []) or []:
        key, _, value = item.partition("=")
        if key in ("AUTH0_CALLBACK_URL", "PUBLIC_BASE_URL"):
            env[key] = value
    return env


def members_image(docker):
    """(image_id, image_ref) of the running members container,
    or (None, None)."""
    info = docker.inspect(MEMBERS_CONTAINER)
    if info is None:
        return None, None
    return info.get("Image"), info.get("Config", {}).get("Image")


class RecreateClient:
    """stop / remove / create / start for live-members ONLY —
    the redeploy rung. Talks to the same unix socket as
    fleet_fixer's client (its connection class is reused)."""

    def __init__(self, socket_path=fx.SOCKET_PATH):
        self._socket_path = socket_path

    def _request(self, method, path, payload=None):
        conn = fx._UnixHTTPConnection(self._socket_path)
        try:
            body = json.dumps(payload) if payload is not None else None
            headers = {"Content-Type": "application/json"} if body else {}
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            return resp.status, resp.read().decode("utf-8", "replace")
        finally:
            conn.close()

    def _guard(self, name):
        if name != MEMBERS_CONTAINER:
            raise ValueError(f"refusing to recreate non-members {name}")

    def image_exists(self, image_id):
        status, _ = self._request("GET", f"/images/{image_id}/json")
        return status == 200

    def recreate_from(self, name, image_id):
        """Recreate `name` from image_id with the container's own
        inspected configuration (env, mounts, networks, ports
        carried over verbatim). Returns the new container ID."""
        self._guard(name)
        status, body = self._request("GET", f"/containers/{name}/json")
        if status != 200:
            raise RuntimeError(f"inspect {name}: HTTP {status}")
        info = json.loads(body)
        config = dict(info.get("Config", {}))
        config["Image"] = image_id
        networks = {}
        for net, ep in (info.get("NetworkSettings", {})
                        .get("Networks", {}) or {}).items():
            entry = {}
            if ep.get("Aliases"):
                entry["Aliases"] = ep["Aliases"]
            if ep.get("IPAMConfig"):
                entry["IPAMConfig"] = ep["IPAMConfig"]
            networks[net] = entry
        payload = {
            "Image": image_id,
            "Env": config.get("Env"),
            "Cmd": config.get("Cmd"),
            "Entrypoint": config.get("Entrypoint"),
            "ExposedPorts": config.get("ExposedPorts"),
            "Volumes": config.get("Volumes"),
            "Labels": config.get("Labels"),
            "WorkingDir": config.get("WorkingDir"),
            "HostConfig": info.get("HostConfig"),
            "NetworkingConfig": {"EndpointsConfig": networks},
        }
        self._request("POST", f"/containers/{name}/stop?t=10")
        status, body = self._request("DELETE", f"/containers/{name}")
        if status not in (200, 204, 404):
            raise RuntimeError(f"remove {name}: HTTP {status}: {body[:200]}")
        status, body = self._request(
            "POST", f"/containers/create?name={name}", payload)
        if status not in (200, 201):
            raise RuntimeError(f"create {name}: HTTP {status}: {body[:200]}")
        new_id = json.loads(body).get("Id")
        status, body = self._request("POST", f"/containers/{name}/start")
        if status not in (200, 204, 304):
            raise RuntimeError(f"start {name}: HTTP {status}: {body[:200]}")
        return new_id


class ArchiveClient:
    """Read one file out of live-members via the Docker archive
    API (GET /containers/{name}/archive) — a pure read, used
    for the member-gated data pages' files, whose data block
    an anonymous probe cannot see. live-members only."""

    def __init__(self, socket_path=fx.SOCKET_PATH):
        self._socket_path = socket_path

    def read_file(self, name, path):
        if name != MEMBERS_CONTAINER:
            raise ValueError(f"refusing to read from non-members {name}")
        import io
        import tarfile
        import urllib.parse
        conn = fx._UnixHTTPConnection(self._socket_path)
        try:
            conn.request("GET", "/containers/" + name +
                         "/archive?path=" + urllib.parse.quote(path))
            resp = conn.getresponse()
            raw = resp.read()
            if resp.status != 200:
                raise RuntimeError(f"archive {path}: HTTP {resp.status}")
        finally:
            conn.close()
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            for member in tar.getmembers():
                if member.isfile():
                    fh = tar.extractfile(member)
                    if fh is not None:
                        return fh.read().decode("utf-8", "replace")
        return None


# ------------------------------------------------------------------
# State (beside the fleet fixer's, same volume, same pattern)
# ------------------------------------------------------------------

def load_state(path=STATE_PATH):
    try:
        with open(path) as fh:
            state = json.load(fh)
        if isinstance(state, dict) and isinstance(state.get("fixes"), dict):
            return state
    except Exception:
        pass
    return {"fixes": {"restarts": [], "last_restart": None,
                      "redeploys": [], "last_redeploy": None,
                      "refreshes": [], "last_refresh": None},
            "last_good": None, "gallery_route": None}


def save_state(state, path=STATE_PATH):
    # PID-unique tmp name, same reasoning as fleet_fixer.save_state:
    # concurrent writers (loop + a one-shot pass) must not share one
    # tmp path — os.replace on a renamed-away tmp is fatal.
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w") as fh:
        json.dump(state, fh, sort_keys=True)
    os.replace(tmp, path)


def load_fleet_state(path=FLEET_STATE_PATH):
    try:
        with open(path) as fh:
            return json.load(fh)
    except Exception:
        return {}


def _signature(checks):
    failing = sorted(f"{name}={c.get('detail', '')}"
                     for name, c in checks.items() if not c["ok"])
    return hashlib.sha256("|".join(failing).encode()).hexdigest()[:16]


# ------------------------------------------------------------------
# One pass: checks -> re-check -> restart -> redeploy -> log
# ------------------------------------------------------------------

def one_pass(http=None, docker=None, recreate=None, archive=None,
             state=None, fleet_state=None, now=None, sleep=None,
             log_path=LOG, state_path=STATE_PATH, enabled=ENABLED,
             refresh_path=REFRESH_REQUEST_PATH):
    """One check (+fix) pass. Returns the log record. All
    collaborators are injectable for the simulated-failure
    tests. A failure anywhere is recorded as data, never
    raised."""
    http = http if http is not None else fetch
    docker = docker if docker is not None else fx.DockerClient()
    recreate = recreate if recreate is not None else RecreateClient()
    archive = archive if archive is not None else ArchiveClient()
    state = state if state is not None else load_state(state_path)
    fleet_state = (fleet_state if fleet_state is not None
                   else load_fleet_state())
    now = time.time() if now is None else now
    sleep = sleep if sleep is not None else time.sleep
    now_utc = datetime.fromtimestamp(now, timezone.utc)
    fixes_state = state.setdefault(
        "fixes", {"restarts": [], "last_restart": None,
                  "redeploys": [], "last_redeploy": None,
                  "refreshes": [], "last_refresh": None})
    # States written before the step-4 refresh rung existed
    # lack its keys; fill them in rather than fail the pass.
    fixes_state.setdefault("refreshes", [])
    fixes_state.setdefault("last_refresh", None)

    def env_of():
        return members_env(docker)

    def file_of(path):
        return archive.read_file(MEMBERS_CONTAINER, path)

    checks = run_checks(http, env_of, file_of, state, now_utc)
    fixes = []

    def failing():
        return {n: c for n, c in checks.items() if not c["ok"]}

    # Ladder step 1: one re-check after a short delay.
    recovered = []
    if failing():
        sleep(RECHECK_DELAY)
        try:
            fresh = run_checks(http, env_of, file_of, state, now_utc)
            for name in list(failing()):
                checks[name] = fresh[name]
                if checks[name]["ok"]:
                    recovered.append(name)
        except Exception:
            pass  # the original failures stand as the record

    def recheck(names):
        fresh = run_checks(http, env_of, file_of, state, now_utc)
        for name in names:
            checks[name] = fresh[name]

    # Ladder steps 2-3 act on the members app, once per incident.
    implicated = [n for n, c in failing().items() if c.get("implicated")]
    if implicated and enabled:
        # Step 2: restart, under the shared cooldown + own caps.
        fleet_last = ((fleet_state.get("services", {}).get("members", {})
                       or {}).get("last_restart"))
        lasts = [t for t in (fixes_state.get("last_restart"), fleet_last)
                 if t is not None]
        recent = [t for t in fixes_state.get("restarts", [])
                  if now - t < DAY_SECONDS]
        if lasts and now - max(lasts) < COOLDOWN_SECONDS:
            restart_fix = {"action": "restart", "target": "members",
                           "reason": implicated, "suppressed": "cooldown"}
        elif len(recent) >= RESTART_DAILY_CAP:
            restart_fix = {"action": "restart", "target": "members",
                           "reason": implicated, "suppressed": "daily_cap"}
        else:
            restart_fix = {"action": "restart", "target": "members",
                           "reason": implicated}
            try:
                docker.restart(MEMBERS_CONTAINER)
                fixes_state["last_restart"] = now
                fixes_state["restarts"] = recent + [now]
                sleep(SETTLE_SECONDS)
                recheck(implicated)
                restart_fix["verified"] = not any(
                    n in failing() for n in implicated)
            except Exception as exc:
                restart_fix["verified"] = False
                restart_fix["error"] = f"{type(exc).__name__}: {exc}"
        fixes.append(restart_fix)

        # Step 3: redeploy the last-good state, only when the
        # restart rung did not cure the incident.
        still = [n for n, c in failing().items() if c.get("implicated")]
        if still:
            redeploys = [t for t in fixes_state.get("redeploys", [])
                         if now - t < DAY_SECONDS]
            last_good = state.get("last_good") or {}
            image_id = last_good.get("image_id")
            deploy_fix = {"action": "redeploy", "target": "members",
                          "reason": still}
            if len(redeploys) >= REDEPLOY_DAILY_CAP:
                deploy_fix["suppressed"] = "daily_cap"
            elif not image_id:
                deploy_fix["suppressed"] = "no_last_good_image"
            else:
                try:
                    if not recreate.image_exists(image_id):
                        deploy_fix["suppressed"] = "last_good_image_missing"
                    else:
                        deploy_fix["image"] = last_good.get("image_ref")
                        recreate.recreate_from(MEMBERS_CONTAINER, image_id)
                        fixes_state["redeploys"] = redeploys + [now]
                        fixes_state["last_redeploy"] = now
                        sleep(REDEPLOY_SETTLE_SECONDS)
                        recheck(still)
                        deploy_fix["verified"] = not any(
                            n in failing() for n in still)
                except Exception as exc:
                    deploy_fix["verified"] = False
                    deploy_fix["error"] = f"{type(exc).__name__}: {exc}"
            fixes.append(deploy_fix)
    elif implicated and not enabled:
        fixes.append({"action": "none", "target": "members",
                      "reason": implicated, "suppressed": "fix_disabled"})

    # Ladder step 4: attack-watch freshness. The page is fine,
    # its data is stale — the fix is the off-host refresh path
    # (rebuild figures -> rewrite data block -> commit/push ->
    # deploy-members), which no process on this host can run
    # (no GitHub credentials here by design). The rung's act
    # is the capped, recorded request the off-host consumer
    # executes; recovery shows in a later pass's checks.
    stale_watch = [n for n, c in failing().items()
                   if c.get("freshness") and n.startswith("attack_watch")]
    if stale_watch:
        refresh_fix = {"action": "refresh", "target": "attack_watch",
                       "reason": stale_watch}
        recent_refreshes = [t for t in fixes_state.get("refreshes", [])
                            if now - t < DAY_SECONDS]
        last_refresh = fixes_state.get("last_refresh")
        if not enabled:
            refresh_fix["suppressed"] = "fix_disabled"
        elif (last_refresh is not None
              and now - last_refresh < REFRESH_COOLDOWN_SECONDS):
            refresh_fix["suppressed"] = "cooldown"
        elif len(recent_refreshes) >= REFRESH_DAILY_CAP:
            refresh_fix["suppressed"] = "daily_cap"
        else:
            request = {
                "ts": now_utc.isoformat(),
                "checks": stale_watch,
                "seen": {n: checks[n].get("updated")
                         for n in stale_watch},
                "want": expected_data_date(now_utc).isoformat(),
            }
            try:
                with open(refresh_path, "a") as fh:
                    fh.write(json.dumps(request, sort_keys=True) + "\n")
                fixes_state["refreshes"] = recent_refreshes + [now]
                fixes_state["last_refresh"] = now
                refresh_fix["requested"] = True
                refresh_fix["seen"] = request["seen"]
                refresh_fix["want"] = request["want"]
            except Exception as exc:
                refresh_fix["requested"] = False
                refresh_fix["error"] = f"{type(exc).__name__}: {exc}"
        fixes.append(refresh_fix)

    # A fully green pass defines the last-good image.
    if not failing():
        try:
            image_id, image_ref = members_image(docker)
            if image_id and (state.get("last_good") or {}).get(
                    "image_id") != image_id:
                state["last_good"] = {
                    "image_id": image_id, "image_ref": image_ref,
                    "ts": datetime.fromtimestamp(
                        now, timezone.utc).isoformat()}
        except Exception:
            pass  # bookkeeping only; never fail a green pass over it

    unresolved = sorted(failing())
    record = {
        "ts": now_utc.isoformat(),
        "pages": {
            "checks": {n: {k: v for k, v in c.items() if k != "implicated"}
                       for n, c in sorted(checks.items())},
            "all_ok": not unresolved,
            "fixes": fixes,
            "unresolved": unresolved,
            "recovered_on_recheck": recovered,
            "signature": _signature(checks),
            "fix_enabled": enabled,
        },
    }
    line = json.dumps(record, sort_keys=True)
    print(line, flush=True)
    with open(log_path, "a") as fh:
        fh.write(line + "\n")
    save_state(state, state_path)
    return record


if __name__ == "__main__":
    one_pass()

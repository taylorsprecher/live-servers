"""HTML rendering — every page re-skinned onto the Fleet design system.
Body markup, copy, and logic are the monolith's, moved function-for-function;
the PAGE shell now links the vendored fleet.css and uses the Fleet
header/footer pattern."""
import html
import json
import os
import re
import time
import uuid

from .catalog import (
    ADDON,
    COLLECTIONS,
    COURSES,
    COURSE_BY_KEY,
    ORDER_KEY_NAMES,
    PROTOTYPES_MICROSITE_URL,
    STOREFRONT_COURSES,
    course_for_sale,
    price_line,
)
from .config import (
    ACCEPT_JS_URL,
    ACH_CHECKOUT_READY,
    AWS_IAM_LOGIN_URL,
    AUTHNET_API_LOGIN_ID,
    AUTHNET_CLIENT_KEY,
    CARD_CHECKOUT_READY,
    RENEWAL_OFFER_READY,
    BASE,
    BITCOIN_DEPOSIT_ADDRESS,
    CASHAPP_CASHTAG,
    CASHAPP_LIGHTNING_ADDRESS,
    CONTENT_DIR,
    MAX_UPLOAD_BYTES,
    MEMBER_UPLOAD_MAX_BYTES,
    OWNER_EMAIL,
    SSO_SAML_METADATA_URL,
)
from .store import (
    _db,
    _lock,
    air_answers_for,
    AIR_QUESTION_IDS,
    all_member_uploads,
    AUTO_PROCESSED_BY,
    BLOCK_AUTO_CRITERIA,
    block_submissions,
    btc_quote,
    collection_files,
    content_available,
    godaddy_link,
    has_content_access,
    ledger_sales,
    member_access,
    member_uploads,
    pending_manual_order_count,
    promo_all_access_active,
    processed_manual_orders,
    staged_files,
)


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<link rel="stylesheet" href="{base}/assets/fleet.css">
<style>
 .card {{ background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); box-shadow: var(--shadow); padding: 18px; margin: 14px 0; }}
 .btc-card {{ background: var(--warn-soft); border: 2px solid var(--warn); border-radius: var(--radius); box-shadow: var(--shadow); padding: 18px; margin: 14px 0; }}
 .btc-card h2 {{ font-size: 1.45rem; }}
 .btc-cashtag {{ font-size: 1.3rem; font-weight: 700; margin: 10px 0; }}
 label {{ display: block; margin: 10px 0 4px; font-weight: 600; font-size: .95rem; }}
 input, select {{ width: 100%; box-sizing: border-box; min-height: 44px; padding: 9px 12px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--surface); color: var(--text); font: inherit; }}
 button, .btn {{ display: inline-flex; align-items: center; justify-content: center; margin-top: 14px; min-height: 44px; padding: 10px 18px; border: 1px solid var(--accent); border-radius: var(--radius-sm); background: var(--accent); color: #fff; font: inherit; font-weight: 600; cursor: pointer; text-decoration: none; }}
 button:hover, .btn:hover {{ background: var(--accent-strong); color: #fff; }}
 button.secondary, .btn.secondary {{ background: var(--surface); border-color: var(--line); color: var(--text); }}
 button.secondary:hover, .btn.secondary:hover {{ border-color: var(--accent); color: var(--accent-strong); }}
 button:disabled {{ opacity: .55; cursor: not-allowed; }}
 .msg {{ border: 1px solid var(--line); border-left: 4px solid var(--warn); background: var(--warn-soft); color: var(--text); padding: 12px 14px; border-radius: var(--radius-sm); }}
 .msg.ok, .ok {{ border-left-color: var(--ok); background: var(--ok-soft); }}
 table {{ width: 100%; border-collapse: collapse; font-size: .94rem; }}
 td, th {{ padding: 9px 10px; border-bottom: 1px solid var(--line); text-align: left; vertical-align: top; }}
 .small {{ font-size: .85rem; color: var(--muted); }}
 code {{ font-family: var(--mono); word-break: break-all; }}
 form.inline {{ display: inline; }}
 form.inline button {{ margin-top: 0; min-height: 36px; padding: 5px 10px; font-size: .85rem; }}
 .showpw {{ display: flex; align-items: center; gap: 8px; margin: 6px 0 2px; font-weight: 400; font-size: .9rem; }}
 .showpw input {{ width: auto; min-height: 0; height: 20px; }}
</style></head><body>
<header class="fl-header"><div class="fl-header-inner">
<a class="fl-wordmark" href="{base}/">911TransEdu</a>
<span class="fl-service">Members</span>
<nav class="fl-nav"><a href="{base}/">Home</a><a href="{base}/preview">Preview</a><a href="{base}/apps">Apps Hub</a><a href="{base}/desk">Member Desk</a><a href="https://911transedu.net">911TransEdu — One Site</a><a href="https://ems.911transedu.net">Training</a></nav>
</div></header>
<main class="fl-main">
{body}
</main>
<footer class="fl-footer"><div class="fl-footer-inner">
<span>Taylor's Transgender Patient Awareness, LLC</span>
<a href="https://911transedu.net">911transedu.net</a>
</div></footer>
<script>
// Show-password toggles (Taylor, 2026-12-13: "Add option to see
// password typed"). Every password field on every page rendered
// through this template gets a "Show password" checkbox under it;
// ticking it switches that one field to plain text so a typed
// password can be checked before submitting.
document.querySelectorAll('input[type="password"]').forEach(function (pw) {{
  var lab = document.createElement('label');
  lab.className = 'showpw';
  var box = document.createElement('input');
  box.type = 'checkbox';
  box.addEventListener('change', function () {{
    pw.type = box.checked ? 'text' : 'password';
  }});
  lab.appendChild(box);
  lab.appendChild(document.createTextNode('Show password'));
  pw.insertAdjacentElement('afterend', lab);
}});
</script>
</body></html>"""


def esc(s):
    return html.escape(str(s), quote=True)


def catalog_cards():
    # Storefront listing: only products still sold on this site,
    # on their own. A retired product (prototypes — moved to its
    # own microsite, 2026-11-30) drops out of the cards entirely;
    # its owners reach it from their profile/desk, not from the
    # storefront. An add-on-only product (phonolium, 2026-12-11)
    # drops out the same way — it is bought from the EMS Package
    # buy page as a $5 add-on, not from a standalone card.
    out = ""
    for c in STOREFRONT_COURSES:
        out += (
            f'<div class="card"><strong>{esc(c["name"])}</strong><br>'
            f'<span class="small">{esc(price_line(c))}</span><br>'
            f'<a class="btn" href="{BASE}/buy/{c["key"]}">Buy — {esc(c["price"])}</a> '
            f'<a class="btn secondary" href="{BASE}/preview">Preview the course</a></div>'
        )
    return out


def connection_step_html():
    """Taylor's standing app standard (2026-11-08): account creation in
    Taylor's apps asks for Cellular, Wi-Fi (Local Network) and Bluetooth
    up front. This is a web app: it cannot raise iOS native permission
    prompts, so the flow presents the step as an explicit checklist
    naming all three, with live status only where the browser genuinely
    reports it (online state, connection type, Bluetooth availability).
    No fake system dialogs."""
    return """
<div class="card"><h2>Connection step — please allow all three</h2>
<p class="small">When you create an account, this training app asks for
the connections it uses up front. A web page cannot open your phone's
system permission dialogs, so when your phone or browser asks, please
allow all three:</p>
<table>
<tr><td><strong>Cellular</strong></td><td>keeps the site, downloads and
uploads working away from Wi-Fi</td></tr>
<tr><td><strong>Wi-Fi (Local Network)</strong></td><td>reaches the
training pages and files on your local network</td></tr>
<tr><td><strong>Bluetooth</strong></td><td>pairs training devices and
accessories</td></tr>
</table>
<p class="small" id="conn-status">Connection status: checking…</p>
<script>
(function () {
  var parts = [navigator.onLine ? "online" : "offline"];
  if (navigator.connection && navigator.connection.effectiveType) {
    parts.push("connection: " + navigator.connection.effectiveType);
  }
  var el = document.getElementById("conn-status");
  function done(bt) {
    if (bt !== null) { parts.push("Bluetooth: " + bt); }
    el.textContent = "Connection status (as reported by this browser): "
      + parts.join(" · ");
  }
  if (navigator.bluetooth && navigator.bluetooth.getAvailability) {
    navigator.bluetooth.getAvailability().then(function (a) {
      done(a ? "available" : "not available on this device/browser");
    }, function () { done(null); });
  } else { done(null); }
})();
</script></div>
"""


def home_page(message="", ok=False):
    msg = f'<p class="msg{" ok" if ok else ""}">{esc(message)}</p>' if message else ""
    # The GoDaddy Pay Link rail was removed from the buy pages
    # (Taylor, 2026-12-11: "Delete the GoDaddy Pay Link rail from
    # the buy pages" — the site runs on its built-in payment
    # options: on-site card, ACH, Cash App, Bitcoin/Lightning).
    pay_note = (
        "Or pay with Bitcoin inside Cash App — each course's buy "
        "page shows the exact Bitcoin amount to send to the same "
        "cashtag, with the same email note; access opens when "
        "the payment is confirmed."
    )
    body = f"""
<h1>Training Site — Member Sign-In</h1>
<p class="small">Taylor's Transgender Patient Awareness, LLC · 911transedu.net</p>
{msg}
<div class="card"><h2>Sign in</h2>
<form method="post" action="{BASE}/signin">
<label>Email</label><input type="email" name="email" required>
<label>Password</label><input type="password" name="password" required>
<button type="submit">Sign in</button></form>
<p class="small">Or use the AWS IAM login option:</p>
<p><a class="btn secondary" href="{esc(BASE + "/sso/login" if SSO_SAML_METADATA_URL else AWS_IAM_LOGIN_URL)}">Sign in with AWS IAM</a></p></div>
<div class="card"><h2>Create an account</h2>
<form method="post" action="{BASE}/signup">
<label>Full name</label><input type="text" name="name" required>
<label>Email</label><input type="email" name="email" required>
<label>Password (8+ characters)</label><input type="password" name="password" minlength="8" required>
<button type="submit">Create account</button></form></div>
{connection_step_html()}
<h2>Courses</h2>
{catalog_cards()}
<p><a class="btn secondary" href="{BASE}/apps">Member &amp; Server Apps — open the apps hub</a></p>
<p class="small">Sold only on this site. Card payment is live on
each product's buy page — it is the standing way to pay, and
access opens the moment the card payment is approved. You can
also buy with Cash App: send the price to {esc(CASHAPP_CASHTAG)}
and put your account email in the payment note — access opens
when that payment is confirmed.
{pay_note}</p>
"""
    return PAGE.format(base=BASE, title="Training Site — Members", body=body)


def owner_reset_page(token, message=""):
    """One-time owner password reset (Taylor, 2026-12-13: "Build
    the fix"). Reached only through the reset link minted by
    ops/owner_reset.py; the form posts the token back with the
    new password, and the route re-validates the token before
    anything changes. The account is fixed server-side to the
    owner — the page never asks which account to reset."""
    msg = f'<p class="msg">{esc(message)}</p>' if message else ""
    body = f"""
<h1>Owner Password Reset</h1>
<p class="small">Taylor's Transgender Patient Awareness, LLC · 911transedu.net</p>
{msg}
<div class="card"><h2>Set a new password for the owner account</h2>
<p class="small">This link works once and expires 24 hours after
it was created. Setting the password signs the owner account out
everywhere; sign in again with the new password.</p>
<form method="post" action="{BASE}/owner/reset-password">
<input type="hidden" name="token" value="{esc(token)}">
<label>New password (8+ characters)</label><input type="password" name="new_password" minlength="8" required>
<label>New password again</label><input type="password" name="confirm_password" minlength="8" required>
<button type="submit">Set password</button></form></div>
"""
    return PAGE.format(base=BASE, title="Owner Password Reset", body=body)


def preview_page():
    card_line = (
        "Card payment is live on each product's buy page — pay "
        "by card right on this site and access opens the moment "
        "the payment is approved."
    )
    body = f"""
<h1>Course Preview</h1>
<p class="small">Taylor's Transgender Patient Awareness, LLC</p>
<div class="card"><h2>Cultural Competence Continuing Education:
Transgender Emergency Medicine</h2>
<p><strong>Price: $15 USD — every two years, per provider</strong></p>
<p>OHA Cultural Competence Continuing Education (CCCE) approved course —
"Transgender Emergency Medicine", approved August 5, 2026 through
August 5, 2029.</p>
<p>The course covers all Oregon EMT renewal categories (OAR 333-265-0110
Appendix 1):</p>
<table>
<tr><th>Category</th><th>Hours</th></tr>
<tr><td>Trauma</td><td>3</td></tr>
<tr><td>Medical</td><td>3</td></tr>
<tr><td>Pediatric &amp; Obstetric</td><td>3</td></tr>
<tr><td>Airway / Breathing / Cardiology</td><td>4</td></tr>
<tr><td>Culture / Race / Gender / Ethnicity</td><td>2</td></tr>
<tr><td>Miscellaneous</td><td>9</td></tr>
<tr><td><strong>Total</strong></td><td><strong>24</strong></td></tr>
</table>
<p class="small">This preview shows the outline only. The full course
contents are released to member accounts after payment.</p>
<p><a class="btn" href="{BASE}/buy/ccce">Buy the CCCE Course — $15</a></p></div>
<div class="card"><h2>EMSPR Protocols</h2>
<p><strong>Price: $6,000 USD — every year</strong></p>
<p>The EMSPR protocol set for EMS agencies and training programs.
Full contents are released to member accounts after payment.</p>
<p><a class="btn" href="{BASE}/buy/emspr">Buy EMSPR Protocols — $6,000</a></p></div>
<div class="card"><h2>How to buy</h2>
<p>Both products are sold only on this site. Card payment is
live on each buy page — the standing way to pay. Or buy through
Cash App:</p>
<ol>
<li>Create your free member account with your email.</li>
<li>In Cash App, send the product price to
<strong><code>{esc(CASHAPP_CASHTAG)}</code></strong>.</li>
<li>Put <strong>your account email</strong> in the Cash App payment
note — that is how your payment is matched to your account.</li>
<li>Record your order — your access opens when the payment is
confirmed, and your download then appears on your Member Desk.</li>
</ol>
<p class="small">You can also pay with <strong>Bitcoin inside Cash
App</strong>: each product's buy page shows the exact Bitcoin amount
to send to the same cashtag, with the same account-email note;
access opens when the payment is confirmed.</p>
<p class="small">{card_line}</p></div>
<p><a class="btn" href="{BASE}/">Sign in / Create account</a></p>
"""
    return PAGE.format(base=BASE, title="Course Preview", body=body)


def apps_account_card(member):
    """User accounts on the Apps Hub (Taylor, 2026-11-15: "User
    accounts needs to be on the app" / "They need to be able to sign
    into their own profile on app"). Signed-out visitors get the
    sign-in and create-account forms (the site's existing endpoints);
    signed-in members get their own profile: name, email, course
    access, pending orders, and links to their desk and uploads."""
    if member is None:
        return f"""
      <section class="acct" aria-labelledby="acct-h">
        <div class="acct-card">
          <h2 id="acct-h">Your Account</h2>
          <p class="acct-note">Sign in to your own profile — your courses,
          downloads and orders — right here on the app.</p>
          <form method="post" action="{BASE}/signin">
            <label>Email</label>
            <input type="email" name="email" required autocomplete="email">
            <label>Password</label>
            <input type="password" name="password" required autocomplete="current-password">
            <button type="submit">Sign in</button>
          </form>
          <details>
            <summary>New here? Create your account</summary>
            <form method="post" action="{BASE}/signup">
              <label>Full name</label>
              <input type="text" name="name" required autocomplete="name">
              <label>Email</label>
              <input type="email" name="email" required autocomplete="email">
              <label>Password (8+ characters)</label>
              <input type="password" name="password" minlength="8" required autocomplete="new-password">
              <button type="submit">Create account</button>
            </form>
            <p class="acct-note">Account setup standard: when you create an
            account, this app asks for Cellular, Wi-Fi (Local Network) and
            Bluetooth up front — please allow all three when your phone asks.</p>
          </details>
        </div>
      </section>
"""
    granted = member_access(member["id"])
    with _lock:
        pending = _db.execute(
            "SELECT COUNT(*) AS n FROM manual_orders WHERE member_id = ? "
            "AND status = 'pending'",
            (member["id"],),
        ).fetchone()["n"]
    rows = ""
    for c in COURSES:
        if c["key"] in granted:
            if content_available(c):
                right = f'<a href="{BASE}/content/{c["key"]}">Download</a>'
            else:
                right = "<strong>Access granted</strong>"
        elif c.get("addon_only"):
            # Add-on only (phonolium, 2026-12-11): bought from
            # the EMS Package buy page as a $5 add-on.
            right = (
                f'<a href="{BASE}/buy/{ADDON["base_key"]}">'
                "Add-on — $5 with the EMS Package</a>"
            )
        elif course_for_sale(c):
            right = f'<a href="{BASE}/buy/{c["key"]}">Buy — {esc(c["price"])}</a>'
        else:
            # Retired from this storefront (prototypes, 2026-11-30):
            # the buy link goes to the product's own microsite.
            right = (
                f'<a href="{PROTOTYPES_MICROSITE_URL}">Buy — '
                f'{esc(c["price"])} (its own site)</a>'
            )
        rows += (
            f'<li><span>{esc(c["short"])}</span>{right}</li>'
        )
    pending_note = (
        f'<p class="acct-note">{pending} order(s) recorded — access '
        "opens when the payment is confirmed.</p>"
        if pending
        else ""
    )
    owner_link = (
        f'<a class="acct-btn ghost" href="{BASE}/owner/paylinks">Pay Links</a>'
        if member["email"].lower() == OWNER_EMAIL
        else ""
    )
    return f"""
      <section class="acct" aria-labelledby="acct-h">
        <div class="acct-card">
          <h2 id="acct-h">Your Profile</h2>
          <p class="acct-note">Signed in as <strong>{esc(member["name"])}</strong>
          · {esc(member["email"])}</p>
          <ul class="acct-courses">{rows}</ul>
          {pending_note}
          <div class="acct-actions">
            <a class="acct-btn" href="{BASE}/desk">Open my Member Desk</a>
            <a class="acct-btn ghost" href="{BASE}/upload">My uploads</a>
            {owner_link}
            <form method="post" action="{BASE}/signout">
              <button type="submit" class="ghost">Sign out</button>
            </form>
          </div>
        </div>
      </section>
"""


def apps_page(member=None):
    """Member & Server Apps hub — a standalone page (its own design;
    its live service checks run in the visitor's browser against the
    public service subdomains). Served from apps.html beside this
    file so the markup stays out of the code; the Dockerfile copies
    it into the image next to app.py. The ACCOUNT-CARD marker in the
    markup is replaced with the visitor's account/profile card, and
    the PAY-NOTE marker with the payment note (card payment is live
    on each buy page)."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "apps.html"),
            encoding="utf-8",
        ) as fh:
            page = fh.read()
    except OSError:
        return (
            "<h1>Apps hub unavailable</h1>"
            "<p>The apps page is missing on the server.</p>"
        )
    pay_note = (
        "Card payment is live on the training site's buy pages "
        "(911transedu.net/buy) — pay by card there and access "
        "opens at approval."
    )
    return page.replace(
        "<!-- ACCOUNT-CARD -->", apps_account_card(member)
    ).replace("<!-- PAY-NOTE -->", pay_note).replace(
        "<!-- FLEET-CSS -->",
        f'<link rel="stylesheet" href="{BASE}/assets/fleet.css">',
    )


def connectivity_page():
    """Connectivity — the phone app that keeps Cellular, Wi-Fi and
    Bluetooth in one place: a live reachability watch against this
    server's /health, guided radio tests, and a timestamped timeline
    kept on the phone. Served from connectivity.html beside this
    file, same pattern as apps_page; public like the buy pages so
    the phone can install it to the Home Screen without a login."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "connectivity.html"),
            encoding="utf-8",
        ) as fh:
            page = fh.read()
    except OSError:
        return (
            "<h1>Connectivity unavailable</h1>"
            "<p>The connectivity page is missing on the server.</p>"
        )
    return page.replace(
        "<!-- FLEET-CSS -->",
        f'<link rel="stylesheet" href="{BASE}/assets/fleet.css">',
    )


def ssk_page():
    """SSK Python — the phone app that finds the SSK portable cloud
    drive: a local-network sweep for the drive's web UI / FTP / SMB
    services plus the USB-C disk-alive steps, and the download for
    its BeeWare Briefcase project (built 2026-11-22 at Taylor's
    direction; the iOS packaging phases run on the Mac). Served
    from ssk.html beside this file, same pattern as
    connectivity_page; public like the buy pages."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ssk.html"),
            encoding="utf-8",
        ) as fh:
            page = fh.read()
    except OSError:
        return (
            "<h1>SSK Python unavailable</h1>"
            "<p>The SSK Python page is missing on the server.</p>"
        )
    return page.replace(
        "<!-- FLEET-CSS -->",
        f'<link rel="stylesheet" href="{BASE}/assets/fleet.css">',
    )


def cportlightning_page():
    """Cport-Lightening — Taylor's Python build set for all three
    readings of Cport-Lightening (serial-port firmware upgrade,
    PyTorch Lightning model pattern, Core Lightning node upgrades),
    pasted by Taylor 2026-11-26, reviewed, installed and verified the
    same day (serial transfer byte-identical over a PTY fake device,
    CLN helper checks 4/4 against stubs, PyTorch trained 5 epochs on
    CPU). Served from cportlightning.html beside this file, same
    pattern as ssk_page; public like the buy pages. The download is
    the five scripts + verification battery + README; neither CLN
    workflow's main() runs on this host — there is no lightningd node
    in the fleet, and this page changes nothing live."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cportlightning.html"),
            encoding="utf-8",
        ) as fh:
            page = fh.read()
    except OSError:
        return (
            "<h1>Cport-Lightening unavailable</h1>"
            "<p>The Cport-Lightening page is missing on the server.</p>"
        )
    return page.replace(
        "<!-- FLEET-CSS -->",
        f'<link rel="stylesheet" href="{BASE}/assets/fleet.css">',
    )


def emsapp_page():
    """EMS Protocol APP — decision support for ACS and Hyperkalemia
    built 2026-11-26 from Taylor's Drive spec "EMS Protocol APP.docx":
    both protocols as step lists with teach-backs, the safety-gate
    engine (app_pkg/ems.py — restricted actions stay locked until the
    patient state clears every prerequisite, blocking reasons named),
    and the .acs / .hyperkalemia ePCR smart-phrase generators. Served
    from emsapp.html beside this file, same pattern as ssk_page;
    public like the buy pages. The gate battery passes 12/12 against
    the standalone build of the same code."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "emsapp.html"),
            encoding="utf-8",
        ) as fh:
            page = fh.read()
    except OSError:
        return (
            "<h1>EMS Protocol APP unavailable</h1>"
            "<p>The EMS Protocol APP page is missing on the server.</p>"
        )
    return page.replace(
        "<!-- FLEET-CSS -->",
        f'<link rel="stylesheet" href="{BASE}/assets/fleet.css">',
    )


def bluetooth_page():
    """Bluetooth Check-in — download page for bluetooth_checkin.py,
    the tool for Taylor's sealed Bluetooth check-in log (built
    2026-11-26 with its dedicated Fernet key). ONLY the tool is
    published: the key is never in the bundle and is recorded
    nowhere, and the log + sealed copy stay in Taylor's files —
    without the key nothing seals or decodes, by design. Served
    from bluetooth.html beside this file, same pattern as
    ssk_page; public like the buy pages."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bluetooth.html"),
            encoding="utf-8",
        ) as fh:
            page = fh.read()
    except OSError:
        return (
            "<h1>Bluetooth Check-in unavailable</h1>"
            "<p>The Bluetooth Check-in page is missing on the server.</p>"
        )
    return page.replace(
        "<!-- FLEET-CSS -->",
        f'<link rel="stylesheet" href="{BASE}/assets/fleet.css">',
    )


def openscad_page():
    """OpenSCAD Projects — download page for Taylor's parametric
    OpenSCAD set (LAN housings, automotive switch inserts, chassis
    modules) on the shared PETG tolerance library, installed
    2026-11-28 from Taylor's Google Drive source documents with the
    code extracted verbatim. Served from openscad.html beside this
    file, same pattern as bluetooth_page; public like the buy
    pages."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "openscad.html"),
            encoding="utf-8",
        ) as fh:
            page = fh.read()
    except OSError:
        return (
            "<h1>OpenSCAD Projects unavailable</h1>"
            "<p>The OpenSCAD Projects page is missing on the server.</p>"
        )
    return page.replace(
        "<!-- FLEET-CSS -->",
        f'<link rel="stylesheet" href="{BASE}/assets/fleet.css">',
    )


def _bundle_page(html_name, title):
    """Shared loader for the Word-software bundle pages installed
    2026-11-29 (Taylor's 'Go live with all' direction): read the
    page HTML beside app.py and swap in the fleet stylesheet,
    exactly as bluetooth_page/openscad_page do."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), html_name),
            encoding="utf-8",
        ) as fh:
            page = fh.read()
    except OSError:
        return (
            f"<h1>{title} unavailable</h1>"
            f"<p>The {title} page is missing on the server.</p>"
        )
    return page.replace(
        "<!-- FLEET-CSS -->",
        f'<link rel="stylesheet" href="{BASE}/assets/fleet.css">',
    )


def pythoncloud_page():
    """Python Cloud 1Zillion TB — the multi-cloud storage fabric
    (payload-stream test tools, replication engine, MinIO->S3 sync
    worker; Terraform/Ansible/K8s ship as files, cloud legs need
    credentials and are not live). Installed + verified
    2026-11-29 from Taylor's Word document."""
    return _bundle_page("pythoncloud.html", "Python Cloud 1Zillion TB")


def appletvremote_page():
    """AppleTV Remote Python — the remote-control SIMULATION
    (SmartTV mock + remote; no real Apple TV control, by design).
    Installed + verified 2026-11-29 from Taylor's Word document."""
    return _bundle_page("appletvremote.html", "AppleTV Remote Python")


def xbox_page():
    """Xbox AWS S3 — cloud saves via an XSTS-validating Lambda and
    pre-signed S3 URLs. Unit-verified 2026-11-29; NOT production
    (needs a Microsoft partner XSTS setup; the document's token
    validation lacks audience/relying-party checks)."""
    return _bundle_page("xbox.html", "Xbox AWS S3")


def wyze_page():
    """WYZE APP — Wyze camera to S3 recording pipeline, spec-only
    scaffolding. Status on the page is honest: NOT CONFIGURED —
    every live leg is a stub until Wyze/AWS credentials, a bucket,
    and an encryption choice are supplied. Installed 2026-11-29."""
    return _bundle_page("wyze.html", "WYZE APP")


def wifi_page():
    """Python WiFi 1ZillTB — the wifi_master_suite package (WiFi
    models + roaming optimizer + PyQt6 UI; a Windows-desktop app,
    logic verified headless). Installed + verified 2026-11-29
    from Taylor's Word document."""
    return _bundle_page("wifi.html", "Python WiFi 1ZillTB")


def playstation_page():
    """1zilTB PlayStation Python — the PlayStation cloud backend
    (macros, AWS backends, anomaly/SLA suite, multi-region
    routing). Installed + verified 2026-11-29; console control is
    NOT live (the document assumes a pyremoteplay class that does
    not exist; adaptation + a physical console needed)."""
    return _bundle_page("playstation.html", "1zilTB PlayStation Python")


def linelock_page():
    """Linelock LAN — link-local (APIPA) LAN governance simulation
    + React/TS simulator + Node workers, as a page + bundle. The
    workers are NEVER run from here: they reconfigure real
    network interfaces via nmcli and belong on a test host only.
    Installed + verified 2026-11-29 from Taylor's Word document."""
    return _bundle_page("linelock.html", "Linelock LAN")


def vahealth_page():
    """VA HEALTH — the FHIR interoperability platform (FastAPI
    gateway, 40 routes, consent management), verified locally on
    synthetic data only. Ships as page + bundle with run
    instructions — NOT a hosted service here; live mode needs VA
    FHIR credentials. Installed + verified 2026-11-29."""
    return _bundle_page("vahealth.html", "VA HEALTH")


def flexlegal_page():
    """Flex Legal Record — Taylor's Nov 30, 2026 statement chain
    (1132-1141 PST, verbatim, unverified), the fraud /
    brand-integrity audit summary it refers to, the Paul Savas
    mark record, and the checked findings on the Clackamas
    County protocols file, all in one place at Taylor's
    direction ("Post to member site" -> "All in one place").
    Statements and verified document checks are kept in separate
    sections on the page, never merged. Tags: Flex, Lawyer.
    Posted 2026-11-30."""
    return _bundle_page("flexlegal.html", "Flex Legal Record")


def wrapper_page():
    """Members Wrapper — the BeeWare/Toga Python phone app that
    wraps the member site (built 2026-11-30 at Taylor's direction,
    SSK Python pattern): what it does, the Briefcase project
    download, and the honest status (iOS create/sign/TestFlight
    are Mac-side phases). Public like the SSK page."""
    return _bundle_page("wrapper.html", "Members Wrapper")


def gcloud_page():
    """Google Cloud — Taylor's "My First Project" brought live
    December 1, 2026: billing paid ($30 manual payment) and
    verified, the API set enabled (Cloud Run + Cloud Build new;
    Storage, Compute Engine, Resource Manager, Service Usage,
    IAM and Gemini confirmed), and the three November-blocked
    builds completed and verified (bucket
    taylorsprecher-org-storage, VM taylor-vm-1 running, Cloud
    Run hello healthy). Installed on the member site at Taylor's
    direction 2026-12-01 ("Install to website" -> "Both").
    Sign-in only, like the Cell Tower LAN page. The page links
    the live hello app on Cloud Run."""
    return _bundle_page("gcloud.html", "Google Cloud")


def appsync_page():
    """AWS AppSync — the starter GraphQL API 911transedu-sync,
    created in Taylor's AWS management account (us-west-2) on
    December 7, 2026 at Taylor's direction ("Enable app sync" ->
    management account) and verified live with a test query the
    same day. Installed on the member site at Taylor's direction
    2026-12-07 ("Install to members and training page"). Sign-in
    only, like the Google Cloud page. The page carries the API's
    public facts (name, ID, endpoint, schema, key expiry) — the
    API key value itself lives only in the AWS console and is
    never published here."""
    return _bundle_page("appsync.html", "AppSync")


def guards_page():
    """Python Guards — the guard suite built December 8, 2026 at
    Taylor's direction ("Build Python so no blocks or changes can
    come to memory" -> all three guards, automated reporting):
    memory_lock.py holds 152 memory files (~/MEMORY.md +
    ~/memory/**, excluding the runtime-owned bank/ and index/
    trees) to a verified snapshot with auto-restore, checked
    every 5 minutes; teachback_guard.py MD5-watches the filed
    Legal File Distribution teachback; link_verify.py probes the
    public training-site share link (pass = HTTP 200, per
    Taylor's Dec 8 redefinition). Installed on the member site at
    Taylor's direction 2026-12-08 ("Put on training and
    members"). Sign-in only, like the AppSync page. The suite
    has no credentials; the page carries its public record
    only."""
    return _bundle_page("guards.html", "Python Guards")


def privacy_page():
    """Privacy Policy — Taylor's Transgender Patient Awareness,
    LLC. Draft built 2026-11-30; approved by Taylor 2026-12-02
    ("Approve both — publish them") and published the same day.
    Public: buyers can read it before purchase, as Authorize.net
    expects. Text is the approved draft word for word."""
    return _bundle_page("privacy.html", "Privacy Policy")


def secure_checkout_page():
    """Secure Checkout — how payment works on the member site:
    details go from the buyer's browser straight to
    Authorize.net (Accept.js); card and bank numbers are never
    stored on or transmitted through the site. Draft built
    2026-11-30; approved by Taylor 2026-12-02 ("Approve both —
    publish them") and published the same day. Public."""
    return _bundle_page("securecheckout.html", "Secure Checkout")


def payments_page():
    """Payments wrapper — every payment rail on the member site in
    one place (Taylor, 2026-12-10: "Make wrapper also"), built
    alongside the Bitcoin Lightning addition to the buy pages:
    on-site card payment (the standing way to pay, linking to the
    buy pages), Cash App ($taylorsprecher2026), Bitcoin inside Cash
    App, and Bitcoin Lightning (taylorsprecher2026@cash.app), with
    the matching instruction — account email with a manual-rail
    payment, email or phone number for Lightning. Public, like the
    Secure Checkout page, so buyers can read it before purchase.
    Presentation only: the manual rails stay pending until the
    payment is confirmed; no order or grant logic lives here."""
    return _bundle_page("payments.html", "Payments")


def awsapi_page():
    """AWS API — the 911transedu-api record: the API Gateway +
    Lambda status API created in Taylor's AWS management account
    (us-west-2) on December 10, 2026 ("Create api for AWS console"
    -> "Both"), verified live the same day, then deployed and
    installed on the member site at Taylor's direction
    ("Deploy" / "Install"). The page carries the API's public
    facts (name, ID, endpoints, the JSON it returns) and the IAM
    user's masked key label — the secret key value lives only
    with Taylor. Sign-in only, like the AppSync page."""
    return _bundle_page("awsapi.html", "AWS API")


def fraud_page():
    """Fraud Tracker — Taylor's fraud tracking log for his address
    and his business (Taylor's Transgender Patient Awareness, LLC,
    911transedu.net, the member site, business accounts), opened
    December 9, 2026 at his direction ("Track Jaspers fraud with
    my address" / "And business") and installed on the member site
    December 11, 2026 ("Make wrapper to track fraud"). The page
    presents the log's entries verbatim: they are Taylor's recorded
    statements and directions — unverified statements, presented
    exactly as the log presents them, nothing expanded or added.
    The top entry is the Authorize.net settlement funds matter,
    marked for legal at Taylor's direction December 11, 2026.
    Sign-in only, like the AWS API page. Presentation only: no
    order, grant, or payment logic lives here."""
    return _bundle_page("fraud.html", "Fraud Tracker")


def melissa_page():
    """Melissa Morgan Protection — the protection record for
    Melissa Morgan, Taylor's ex-wife, opened December 11, 2026
    at his direction ("She needs protection", 0853 PST; wrapper
    page + CSV report directed the same morning). The page
    presents only the facts on record — Taylor's recorded
    statements and directions, kept as he gave them, nothing
    added or inferred — and the family protection standard that
    covers her: records held private, identifiers in source
    files only, nothing shared without Taylor's specific
    direction. Sign-in only, like the Fraud Tracker page.
    Presentation only: no order, grant, or payment logic lives
    here."""
    return _bundle_page("melissa.html", "Melissa Morgan Protection")


def ubereats_page():
    """Uber Eats — Order Status — the wrapper for Taylor's Uber
    Eats order, installed December 16, 2026 at his direction
    ("Build wrapper to see app"). The page carries the order's
    facts as placed (Jersey Mike's Subs, Molalla Ave, Oregon
    City; placed December 16, 2026 at 1703 PST; $85.27; delivery
    to 11324 Legato Dr; ETA 1736–1803; leave at my door) and a
    prominent link out to the live order page on ubereats.com —
    Uber blocks framing, so live status is read there, not
    embedded here. No Uber sign-in happens on this site.
    Sign-in only, like the Melissa page. Presentation only: no
    order, grant, or payment logic lives here."""
    return _bundle_page("ubereats.html", "Uber Eats — Order Status")


def dochub_page():
    """Protocols — DocHub — the wrapper for the Metro Regional EMS
    Consortium 2026 Patient Treatment Protocols document on
    Clackamas County DocHub, installed December 11, 2026 at
    Taylor's direction ("Wrap around protocol link at Dochub and
    add all comments"). The page wraps the DocHub link and carries
    every comment of Taylor's on record about the document,
    verbatim and dated — his recorded statements, unverified,
    presented exactly as recorded, nothing expanded or added —
    plus the neutral checked-facts note from the November 30, 2026
    check of the document text. Sign-in only, like the Fraud
    Tracker page. Presentation only: no order, grant, or payment
    logic lives here."""
    return _bundle_page("dochub.html", "Protocols — DocHub")


def funds_page():
    """Funds — the wrapper for the protocols offering's funds,
    installed December 11, 2026 at Taylor's direction ("Make
    wrapper and make sure funds get deposited to each agency").
    The page presents the protocols offering ($6,000 per year,
    first of its kind, in effect since January 6, 2020) with
    links to the EMSPR buy page and the public protocols
    teachback, a link to the payments wrapper, the standing
    payment rules, and a per-agency deposit ledger. The ledger
    records a deposit only when a payment is actually received
    and confirmed — it holds no entries until then, and the page
    says so plainly. Sign-in only, like the Fraud Tracker page.
    Presentation only: no order, grant, or payment logic lives
    here."""
    return _bundle_page("funds.html", "Funds")


def awsfeed_page():
    """AWS Feed — the wrapper for the two AWS console Feed items
    from Taylor's screenshot of December 11, 2026 (1234 PST),
    installed December 11, 2026 at Taylor's direction ("Make
    wrapper with those specs"). The page presents both items
    with their specs exactly as they appeared: the MEDIUM
    projected monthly cost increase (January 2027 forecast
    $550.35, up 14% from December's $480.85) with the same day's
    CloudShell forecast run for reference, and the LOW SSM agent
    polling spike on the 'jasmine' instance, whose window
    matches the CloudShell session run for Taylor at that time.
    At Taylor's direction the page also carries color graphs (a
    bar chart of the cost forecast, app figures vs the CloudShell
    run, labeled by source) and is kept current automatically:
    every number on the page lives in one marked data block in
    awsfeed.html (AWS-FEED-DATA:BEGIN/END, with a JSON data
    script, id="aws-feed-data") that a daily refresh job updates
    without touching the rest of the page. Sign-in only, like
    the Funds page. Presentation only: no order, grant, or
    payment logic lives here."""
    return _bundle_page("awsfeed.html", "AWS Feed")


def militaryrecords_page():
    """Military Records — Taylor's military records aligned in
    one place, installed December 11, 2026 at Taylor's direction
    ("Create page" / "Align Military records" / "Both" — this
    member-site page and a matching public training-site
    section). The page presents only the facts on record: U.S.
    Navy service October 17, 2001 to October 31, 2002, Honorable
    discharge, RTC Great Lakes; the SF 601 immunization record
    entries (both pages filed December 11, 2026, held in the
    bucket legal-sends folder for 2026-12-11); and the VA
    status on record (30% combined, $552.47 per month; IBS 30%
    and hemorrhoids 0% service-connected; restless leg
    syndrome, interstitial lung disease/asthma, and
    anal/perianal fistula not service-connected). At Taylor's
    direction the page also shows the two SF 601 photos
    themselves as the proof, served only through this page's
    authenticated image routes — the form carries printed
    identifiers (SSN, date of birth), so the photos stay on
    this signed-in member page only and are never posted on
    the public training site, whose matching section is text
    and reference only; no identifier value is transcribed
    into any text. Sign-in only, like the AWS Feed page.
    Presentation only: no order, grant, or payment logic lives
    here."""
    return _bundle_page("militaryrecords.html", "Military Records")


def plasmatv_page():
    """Plasma TV — Internal Diagram — the labeled internal
    diagram of a plasma TV (back panel removed) that Taylor
    sent December 21, 2026, installed the same day at his
    direction ("Install to tv" / "All 3" — this member-site
    page, the Jasmine TV space, and the Cave TV screen). The
    page shows the diagram full-width and lists every
    component label printed on it: power supply, Y-drive top
    and bottom, Y-sustainer, Z-sustainer, X left/right
    extensions, main board, tuner/audio, ATSC, control
    (signal input), both internal speakers, external speaker
    terminal, power SW, EMI filter + AC inlet, and the local
    key remote control receiver. The page also carries a
    gallery of seven more images Taylor installed the same
    day ("Install and build all"), each captioned with what
    it shows: a Dolby Atmos home theater, a Spatial OS /
    Apple Vision Pro spatial UI concept, speaker placement
    diagrams with angles, a Works with Apple HomeKit promo,
    a stereo vision geometry diagram, an OLED structure
    diagram, and a tower loudspeaker cutaway render. The
    images are served only through this page's authenticated
    image routes, exactly like the Military Records proof
    photos. Sign-in only, like the Military Records page.
    Presentation only: no order, grant, or payment logic
    lives here."""
    return _bundle_page("plasmatv.html", "Plasma TV — Internal Diagram")


def screenshots_page():
    """Screenshots — the browsable gallery of Taylor's own
    screenshots and screen recordings, installed December 12,
    2026 at Taylor's direction ("Yes build"). The set is the
    full Google Photos "Screenshots & recordings" album
    downloaded December 12, 2026 (859 files, 2019-2026): the
    grid page (screenshots.html, generated with the gallery)
    shows a thumbnail per file, newest first by the date
    recorded in each file itself, and every entry opens its
    item page. Images are served only through this page's
    authenticated media routes, exactly like the Military
    Records proof photos — anonymous requests get the sign-in
    redirect, never the image bytes. The repo carries web-sized
    copies only (thumbnails and 1000px views, plus the two MP4
    recordings); the originals stay in Taylor's files.
    Sign-in only. Presentation only: no order, grant, or
    payment logic lives here."""
    return _bundle_page("screenshots.html", "Screenshots")


def spiritconfirmed_page():
    """Spirit Confirmed — the photographed journal pages Taylor
    sent December 19, 2026, presented in reading alignment at
    Taylor's direction ("Add to member site as Spirit Confirmed
    with pages photographed to make that alignment. Add all
    dimensions and parallels"; the dark room photo was added
    last the same day at his "Yes you can"). Fourteen images:
    thirteen screenshots of the transcription of the handwritten
    journal entries in reading order, then the room photo.
    The page carries Taylor's scope line verbatim: "All
    dimensions and parallels". Images are served only through
    this page's authenticated image routes, exactly like the
    Military Records proof photos — anonymous requests get the
    sign-in redirect, never the image bytes. Sign-in only.
    Tag: Flex. Presentation only: no order, grant, or payment
    logic lives here."""
    return _bundle_page("spiritconfirmed.html", "Spirit Confirmed")


def screenshot_item_page(entry, prev_id, next_id):
    """One gallery entry's page: the larger view (or the video,
    or a no-preview note for a file that could not be
    converted), the original filename, the date recorded in
    the file, and prev/next navigation through the gallery.
    Built from app_pkg/screenshots_data.py (generated with the
    gallery). Sign-in only — the route checks the member
    before calling this."""
    name = esc(entry["name"])
    date_line = esc(entry["date_label"])
    if entry["date"]:
        date_line += " (as recorded in the file)"
    size_kb = max(1, round(entry["bytes"] / 1024))
    if entry["kind"] == "video":
        media = (
            f'<video controls preload="metadata" '
            f'poster="{BASE}/screenshots/thumb/{entry["id"]}.jpg" '
            f'style="max-width:100%;height:auto" '
            f'src="{BASE}/screenshots/view/{entry["id"]}.mp4"></video>'
        )
    elif entry["kind"] == "image":
        media = (
            f'<img src="{BASE}/screenshots/view/{entry["id"]}.jpg" '
            f'alt="{name}" style="max-width:100%;height:auto" />'
        )
    else:
        media = (
            "<p><strong>No preview could be made for this "
            "file.</strong> It is listed so nothing from the "
            "set is missing; the original is in Taylor's "
            "files.</p>"
        )
    nav = []
    if prev_id:
        nav.append(f'<a class="btn secondary" href="{BASE}/screenshots/item/{prev_id}">&larr; Newer</a>')
    nav.append(f'<a class="btn" href="{BASE}/screenshots">Gallery</a>')
    if next_id:
        nav.append(f'<a class="btn secondary" href="{BASE}/screenshots/item/{next_id}">Older &rarr;</a>')
    body = f"""
<h1>{name}</h1>
<div class="card">
{media}
<p class="small">Date: {date_line}<br>
Original format: {esc(entry["format"])} &middot; Original size: {size_kb:,} KB</p>
<p>{' '.join(nav)}</p>
</div>
"""
    return PAGE.format(base=BASE, title=f"Screenshots — {entry['name']}", body=body)


def instagram_page():
    """Instagram Photos — the gallery of Taylor's own Instagram
    photo posts (@taylor.sprecher), installed December 25, 2026
    at Taylor's direction ("Install all Instagram data in
    photos"). The full photo-post set harvested December 25,
    2026 with instagram-cli (514 posts: 316 single images and
    198 carousels, for which the connector exposes only the
    cover photo): the grid page (instagram.html, generated with
    the gallery) shows a thumbnail per post, newest first, and
    every entry opens its item page with the post's date,
    caption, location and description. Images are served only
    through this page's authenticated media routes, exactly
    like the Screenshots gallery — anonymous requests get the
    sign-in redirect, never the image bytes. The repo carries
    web-sized copies only (thumbnails and 1200px views); the
    originals stay in Taylor's files. Sign-in only.
    Presentation only: no order, grant, or payment logic lives
    here."""
    return _bundle_page("instagram.html", "Instagram Photos")


def instagram_item_page(entry, prev_id, next_id):
    """One Instagram Photos entry's page: the larger view, the
    post's date, caption, location, description, like/comment
    counts and the link back to the original Instagram post,
    with prev/next navigation through the gallery. Built from
    app_pkg/instagram_data.py (generated with the gallery).
    Sign-in only — the route checks the member before calling
    this."""
    date_line = esc(entry["date_label"])
    media = (
        f'<img src="{BASE}/instagram/view/{entry["id"]}.jpg" '
        f'alt="{esc(entry["caption"] or entry["date_label"])}" '
        f'style="max-width:100%;height:auto" />'
    )
    lines = [f"Date: {date_line}"]
    if entry["media_type"] == "carousel":
        lines.append("Carousel post — cover photo shown")
    if entry["location"]:
        lines.append(f"Location: {esc(entry['location'])}")
    lines.append(
        f"Likes: {entry['likes']} &middot; Comments: {entry['comments']}")
    caption_html = ""
    if entry["caption"]:
        caption_html = f"<p>{esc(entry['caption'])}</p>"
    desc_html = ""
    if entry["description"]:
        desc_html = f"<p>{esc(entry['description'])}</p>"
    orig_html = ""
    if entry["url"]:
        orig_html = (
            f'<p class="small">Original post: '
            f'<a href="{esc(entry["url"])}">{esc(entry["url"])}</a></p>')
    nav = []
    if prev_id:
        nav.append(f'<a class="btn secondary" href="{BASE}/instagram/item/{prev_id}">&larr; Newer</a>')
    nav.append(f'<a class="btn" href="{BASE}/instagram">Gallery</a>')
    if next_id:
        nav.append(f'<a class="btn secondary" href="{BASE}/instagram/item/{next_id}">Older &rarr;</a>')
    body = f"""
<h1>{esc(entry["date_label"])}</h1>
<div class="card">
{media}
{caption_html}
{desc_html}
<p class="small">{'<br>'.join(lines)}</p>
{orig_html}
<p>{' '.join(nav)}</p>
</div>
"""
    return PAGE.format(base=BASE, title=f"Instagram Photos — {entry['date_label']}", body=body)


def accountscenter_page():
    """Accounts Center — the wrapper for Taylor's Meta Accounts
    Center, installed December 11, 2026 at Taylor's direction
    ("Wrap accounts center"). The page presents what his
    Accounts Center screenshot of December 11, 2026 (1322 PST)
    showed: all five profiles in the one Accounts Center —
    Facebook (Taylor Sprecher), Instagram (@taylor.sprecher),
    Threads (@taylor.sprecher), WhatsApp (+1 (503) 939-1031,
    Taylor's own number, on record), and Muse (Jasmine) — the
    Facebook Page he manages (Taylor's Transgender Patient
    Awareness LLC), and the Facebook connection permissions on
    record that day: write actions set to Ask (Marketplace
    listings, Page comments, page posts, stories, profile
    posts), Allow for reactions, saved items, and background
    sync — with Taylor's direction noted, that these be set to
    Allow so nothing has to ask. The social profiles are linked
    (URLs on record). Sign-in only, like the Military Records
    page. Presentation only: no order, grant, or payment logic
    lives here."""
    return _bundle_page("accountscenter.html", "Accounts Center")


def vault_page():
    """Secure Vault — the wrapper for the Secure Vault rebuild
    manifest, installed December 11, 2026 at Taylor's direction
    ("Build script to rebuild the vault you had" / "Make
    wrapper" / "The Secure Vault logins (Instagram/Facebook)").
    The page presents the expected vault logins as a readable
    manifest: the saved logins by site with the masked labels
    the vault itself shows, the two December 11, 2026 status
    notes (Facebook rejected its saved login in the browser —
    the password needs verifying as current; the Instagram
    entry's username is the email form and Instagram rejected
    it — the correct username is the public handle
    taylor.sprecher, with a dot), and the plain statement that
    passwords live only in the Secure Vault and are never shown
    or scripted. NO credential value appears on this page —
    masked labels and public usernames only. Sign-in only, like
    the Accounts Center page. Presentation only: no order,
    grant, or payment logic lives here."""
    return _bundle_page("vault.html", "Secure Vault")


def attackwatch_page():
    """Attack Watch — the wrapper for the fleet's attack
    detection, installed December 12, 2026 at Taylor's direction
    ("Create wrapper to detect attacks using that method and
    show graph"). The page states the fleet log method plainly:
    the fleet's web traffic is pulled hourly into one master
    log, attacks are detected as probe requests in that log
    (credential sweeps, PHP-shell attempts, .git/WHM hunting,
    config and secret-file probes, scanner user-agents such as
    NemesIIS and BoaForm), measured by request counts, distinct
    IPs, and HTTP status — probes overwhelmingly return 404 or
    308 (failed), and a probe counts as succeeded only on a
    2xx; the daily check runs at 0804 and the graph rebuild at
    0901 on the same method. It carries the current numbers
    from the December 12, 2026 graph build (4,805 requests, 823
    IPs, 81.8% 404; the day's new activity: the NemesIIS sweep,
    the 82.118.29.* config/secret cluster, BoaForm at 248; no
    probe succeeded) and shows the fleet attacks graph itself,
    with the social media attacks graph below it — both PNGs
    served only through this page's authenticated image routes,
    like the Military Records proof photos. It also notes the
    standing pieces: the attack blocker (69 DROP rules, block
    only after an observed probe), the account-defense watch
    (every 3 hours), and the fleet guard (every 5 minutes).
    The numbers and graph are the build on file at install
    time; the daily graph rebuild keeps the source graph
    current. Sign-in only, like the Secure Vault page.
    Presentation only: no order, grant, or payment logic lives
    here."""
    return _bundle_page("attackwatch.html", "Attack Watch")


def records_page():
    """Records — the page carrying the records Taylor directed
    posted to the board on December 26, 2026 ("Post records to
    board" / "All 3" / "Build a records page on the member site
    and republish the Dash with both records"). Five records:
    (1) the county records baseline established December 26,
    2026 (first run of the Clackamas + Multnomah name check) —
    12 recordings, 8 Clackamas and 4 Multnomah, all under the
    former name "Sprecher, Jeannie (N)", dated 2006-2013, none
    under any Taylor name form in either county, none flagged
    fraudulent on this evidence — with the full 12-row table
    and the baseline chart; (2) the legal name change —
    Jeannie Nicole Sprecher to Taylor Jean Sprecher, on file
    with the County Clerk's Office (stated by Taylor November
    3, 2026; a text record, no image); (3) the death
    certificate of Thomas Wayne Sprecher (born June 26, 1952,
    Newberg, Oregon; died June 1, 2019, Legacy Hopewell House
    Hospice, Portland; cause interstitial lung disease,
    contributing adenocarcinoma of the lung metastatic to
    lymph nodes; manner natural; certifier Dr. Craig Tanner;
    certificate on file in Taylor's records — text only, no
    certificate image, no SSN, address, or file number); (4)
    the estate of Thomas Wayne Sprecher (Clackamas County
    Circuit Court, Probate Case No. 19PB04860; General
    Judgment approving the verified statement in lieu of final
    account and ordering final distribution — Daniel Erik
    Sprecher 33.33%, Taylor Jean Sprecher 33.34%, Lisa Marie
    Davis 33.33%; Personal Representative received the 2001
    Ford F-250 crew cab plus $5,030.00 compensation and
    attorney fees; attorney of record Wendell L. Belknap, OSB
    851476; estate closed — text only); and (5) the Navy
    Federal record of
    December 26, 2026, 1017 PST — Taylor's screenshot of the app
    signed in as MR TAYLOR SPRECHER showing "We're unable to
    complete your request. Please contact us or visit your
    nearest branch to discuss your accounts.", with the
    reactivation case at Member Resolution since December
    22-23, 2026, no reply yet, and the standing fact that the
    bank has never said the accounts are closed. Both images
    are served only through this page's authenticated image
    routes, like the Attack Watch graphs. Sign-in only, like
    the Attack Watch page. Presentation only: no order, grant,
    or payment logic lives here."""
    return _bundle_page("records.html", "Records")


def vaidme_page():
    """VA & ID.me — the link-out page for VA.gov sign-in with
    ID.me, installed December 26, 2026 at Taylor's direction.
    Verified against primary sources the same day: there is NO
    ID.me-hosted deep link for VA verification — per ID.me's
    own VA help article, verification happens inside VA.gov's
    sign-in flow. The page therefore explains that VA.gov
    accounts now sign in with Login.gov or ID.me, carries one
    prominent button ("Continue to VA.gov sign-in") to
    https://www.va.gov/sign-in/ (where the member selects
    ID.me), two help links (VA's creating-an-account resource
    and ID.me's VA sign-in walkthrough), and the plain
    statement that ID.me verification happens on VA.gov and
    this site does not receive the member's ID.me information.
    No ID.me OAuth integration and no ID.me developer account:
    production ID.me integration runs through ID.me's
    partner/consultant process, which Taylor has not started.
    Sign-in only, like the Records page. Presentation only:
    no order, grant, or payment logic lives here."""
    return _bundle_page("vaidme.html", "VA & ID.me")


def ziltbphone_page():
    """1ZilTB Phone & Air iOS — the wrapper for the 1ZilTB Phone
    project and the Air iOS material, installed December 11, 2026
    at Taylor's direction ("Install" / "Add to all 3"). The page
    presents the 1ZilTB Phone manufacturing DFM/DFT guide and
    product-launch document in summary (Grade 5 titanium /
    7000-series aluminum chassis at sub-5.3mm, 518-page document
    on file) with the standing statement that the phone is
    design and concept material — a project on the record, not
    a manufactured product; the Air iOS material from the
    BlackBerry LAN document (the Air platform — AirCore /
    AirBridge / AirShield — with its Air-on-iOS chapters on
    embedding Python in iOS apps and the BlackBerry Dynamics
    SDK for iOS), noting the fleet service built from that
    document runs live on this member site; and the December 11,
    2026 install record: both documents' full texts installed
    from Google Drive into the Google Cloud library (Cloud Run
    page, bucket, and the taylor-vm-1 VM — 623 mirrored
    documents) and into the offline wrappers package. Sign-in
    only, like the Secure Vault page. Presentation only: no
    order, grant, or payment logic lives here."""
    return _bundle_page("ziltbphone.html", "1ZilTB Phone & Air iOS")


def airecosystem_page():
    """Apple Air Ecosystem — the microsite for Taylor's Apple
    Air ecosystem, installed December 11, 2026 at Taylor's
    direction ("Make microsite"). The page presents the
    ecosystem and links four interactive prototype HTML files
    Taylor uploaded December 11, 2026 — the Ecosystem Showcase,
    the Air Watch prototype, the Air TV 47-inch prototype, and
    the Air TV prototype — each served byte-identical and
    sign-in only from airecosystem/ beside app.py by the
    /air-ecosystem/<slug> routes in routes.py, so a signed-in
    member can open each prototype full-page. The page carries
    the standing statement that the Air products are Taylor's
    concept and design material, not manufactured products.
    The same four files also appear in the Apple Air
    Prototypes set published November 29, 2026; this microsite
    is their ecosystem home. Sign-in only, like the 1ZilTB
    Phone page. Presentation only: no order, grant, or payment
    logic lives here."""
    return _bundle_page("airecosystem.html", "Apple Air Ecosystem")


def airecosystem_watch_page():
    """Apple Air Watch — the product page for the Air Watch
    inside the Apple Air Ecosystem microsite, added December
    11, 2026 at Taylor's direction ("Add Watch + Computer
    pages to the microsite first"). The page presents the
    Watch's specifications exactly as quoted in the Air
    Ecosystem Manufacturing Spec (built December 11, 2026 from
    the prototype file): 45mm & 49mm Ultra case sizes, the
    forged titanium + cellular foam-glass case, the 4K
    micro-laser holographic projection (4000 nits, 10M+
    micro-lasers), the A2 Spatial Neural Engine, the sensor
    set (non-invasive glucose, Zero-G ECG, atmospheric
    barometer), atmospheric kinetic power, and 100m water
    resistance. The weight is Taylor's settled figure —
    14.2g, decided December 11, 2026; the prototype's 14g
    hero figure is superseded and is not presented as open.
    The page carries the standing statement that the Watch is
    Taylor's concept and design material, not a manufactured
    product, and links the interactive prototype at
    /air-ecosystem/watch. Sign-in only, like the microsite
    index. Presentation only: no order, grant, or payment
    logic lives here."""
    return _bundle_page("airecosystemwatch.html", "Apple Air Watch")


def airecosystem_computer_page():
    """Apple Air Computer — the product page for the Air
    Computer (the machined titanium puck workstation core)
    inside the Apple Air Ecosystem microsite, added December
    11, 2026 at Taylor's direction ("Add Watch + Computer
    pages to the microsite first"). The page presents the
    Computer's specifications exactly as quoted in the Air
    Ecosystem Manufacturing Spec (built December 11, 2026
    from the Ecosystem Showcase prototype): precision-
    machined titanium puck, Apple M4 Max / Ultra, up to
    128GB LPDDR5X unified memory, passive vapor chamber
    (fanless), the 100 Gbps MagSafe Optical Bus with top &
    bottom optical magnetic contact rings, and the MagSafe
    power ring — with the prototype's silences stated as
    such (no dimensions or weight are given in the file).
    The page carries the standing statement that the
    Computer is Taylor's concept and design material, not a
    manufactured product, and links the Ecosystem Showcase
    at /air-ecosystem/showcase. Sign-in only, like the
    microsite index. Presentation only: no order, grant, or
    payment logic lives here."""
    return _bundle_page("airecosystemcomputer.html", "Apple Air Computer")


def airecosystem_questions_page(member=None, saved=False):
    """Questions to Answer — for Taylor: the 34 open
    decisions from the Air Ecosystem Gap Closure addendum
    (built December 11, 2026), added to the Apple Air
    Ecosystem microsite December 11, 2026 at Taylor's
    direction ("Add questions that have to be answered" /
    "For me"). The page lists every OPEN — DECISION REQUIRED
    item from the addendum, grouped by product with its
    number: Ecosystem E-1..E-10, Air Watch W-1..W-9, Air TV
    47-inch T-1..T-11, Air TV vOS V-1..V-3, and factory X-1.
    The two conflicts Taylor already decided December 11,
    2026 — the Watch weight (14.2g stands) and the TV edge
    (titanium stands) — are closed and are NOT listed as
    open. The page carries the standing statement that the
    Air products are Taylor's concept and design material,
    not manufactured products. Sign-in only, like the
    microsite index.

    Fillable (December 11, 2026, Taylor: "I can fill in my
    options"): when a member is passed, each question gets an
    answer field pre-filled with that member's own saved
    answer (air_answers, keyed by the member's account), and
    the question cards are wrapped in one form that POSTs
    back to the same route — one Save for the whole page.
    Answers are private to the account that wrote them. With
    no member the static listing renders unchanged.

    Auto-approved seed (December 11, 2026, Taylor: "Auto
    approve"): the owner's fields start pre-filled with the
    34 proposed answers (seed_owner_air_answers in the
    store; one-time, never overwriting), and the owner's
    page carries a one-line note saying so."""
    page = _bundle_page("airecosystemquestions.html",
                        "Questions to Answer — Apple Air Ecosystem")
    if member is None:
        return page
    answers = air_answers_for(member["id"])

    def _with_field(match):
        item = match.group(0)
        qm = re.search(
            r"<strong>((?:E|W|T|V)-\d+|X-1)\.", item)
        if not qm or qm.group(1) not in AIR_QUESTION_IDS:
            return item
        qid = qm.group(1)
        field = (
            f'<br><label class="ans-label" for="ans-{qid}">'
            f"Your answer — {qid}</label>"
            f'<textarea class="ans" id="ans-{qid}" '
            f'name="answer_{qid}" rows="2">'
            f"{esc(answers.get(qid, ''))}</textarea>"
        )
        return item[: -len("</li>")] + field + "</li>"

    page = re.sub(r"<li>.*?</li>", _with_field, page, flags=re.S)
    page = page.replace(
        '<div class="card">\n        <h2>Ecosystem',
        '<form method="post" action="'
        + BASE + '/air-ecosystem/questions">\n'
        '      <div class="card">\n        <h2>Ecosystem',
        1,
    )
    page = page.replace(
        "<footer>",
        '<div class="card"><h2>Save your answers</h2>'
        "<p>One save covers the whole page. Answers are stored "
        "on your account only — nobody else sees them. Leave a "
        "box empty to clear that answer.</p>"
        '<button class="savebtn" type="submit">Save my answers'
        "</button></div>\n      </form>\n      <footer>",
        1,
    )
    if member["email"].lower() == OWNER_EMAIL:
        page = page.replace(
            "</h1>",
            '</h1>\n      <p class="saved">Your answers below '
            "were auto-approved on December 11, 2026 — edit "
            "any of them and save to change one.</p>",
            1,
        )
    if saved:
        page = page.replace(
            "</h1>",
            '</h1>\n      <p class="saved">Saved — your answers '
            "are stored below, on your account only.</p>",
            1,
        )
    return page


def celltowerlan_page():
    """Encrypt Cell Tower LAN — the 599-page
    CellTowerTelemetryController design document (AI-conversation
    export), installed on the member site at Taylor's direction
    2026-11-30 ("Install"). Sign-in only. The PDF is served
    byte-identical from beside app.py."""
    return _bundle_page("celltowerlan.html", "Encrypt Cell Tower LAN")


def dossier_page():
    """Master Dossier — the three dossier documents Taylor
    provided 2026-11-30 (Master Dossier "Proving My Truth",
    Master Timeline Part III, T.E.C.T. Master Operations /
    Clinical Protocol / Historical Ledger), added and installed
    on the member site at Taylor's direction ("Add and jnstall"
    [install]). Sign-in only. The documents are served
    byte-identical from beside app.py as Word downloads."""
    return _bundle_page("dossier.html", "Master Dossier")


def npiprofiles_page():
    """NPI Profiles — two NPI registry profile captures from
    Taylor's files (Robert Vela, 248 pp.; Dr. Ritu Sahni whole-page
    capture, 146 pp.), uploaded to the member site at Taylor's
    direction 2026-11-30 ("Upload two new ones"), then opened for
    viewing without an account the same day ("Allow to view
    without making. An account") — page and PDFs are public.
    The PDFs are served byte-identical from beside app.py."""
    return _bundle_page("npiprofiles.html", "NPI Profiles")


def protocoltests_page():
    """Protocol Test Questions — three screen photos from the 2020
    AMR Clackamas County Protocol Review Evaluation Test (Questions
    #5, #9, and #13 of 20, photographed 2019-12-19), uploaded to the
    member site at Taylor's direction 2026-11-30 ("Upload the 3" ->
    member site) and noted for fraud the same day. Sign-in only.
    The PDFs are served byte-identical from beside app.py."""
    return _bundle_page("protocoltests.html", "Protocol Test Questions")


def optuna_page():
    """Optuna Study — optimization logging to SQLite with styled
    Excel exports. Verified end-to-end 2026-11-29 (a real 5-trial
    study ran; logs + 3 exports produced and checked)."""
    return _bundle_page("optuna.html", "Optuna Study")


def soullineage_page():
    """Soul Lineage Python — the integrated master script
    (Lifetime + SoulLineageNetwork model, FastAPI wrapper) plus
    the EMS Offline File & App Bridge. Smoke suite 22/22 at
    install 2026-11-29. Ships as page + bundle with run
    instructions — NOT a hosted service here."""
    return _bundle_page("soullineage.html", "Soul Lineage Python")


def bitkey_page():
    """Bitkey — the Bitkey + Cash App Bitcoin balance dashboard
    (mempool.space price leg verified live at install
    2026-11-29). No private key or seed anywhere in the bundle —
    only the document's truncated public placeholders."""
    return _bundle_page("bitkey.html", "Bitkey")


def phone_page(member):
    """Website Phone (Route B, 2026-11-30, Taylor: "Make phone
    through website keep obligation under phone to website" ->
    "Start with Route B"): member-to-member WebRTC calling through
    the site. Sign-in required (the route redirects anonymous
    visitors); the page carries the member's own identity, the
    call controls, their recent-calls list (filled by the
    /phone/api endpoints), and — for the owner only — the full
    obligation log section. Served from phone.html beside this
    file, same pattern as the other bundle pages."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "phone.html"),
            encoding="utf-8",
        ) as fh:
            page = fh.read()
    except OSError:
        return (
            "<h1>Website Phone unavailable</h1>"
            "<p>The Website Phone page is missing on the server.</p>"
        )
    owner_log = ""
    if member["email"].lower() == OWNER_EMAIL:
        owner_log = (
            '<div class="card"><h2>Obligation log — all calls '
            "(owner only)</h2>"
            '<div id="ownerLog"><p class="note">Loading…</p></div></div>'
        )
    # Route A dialer section (2026-11-30): rendered by the
    # PHONE_PSTN_READY gate — while the provider is not configured
    # the dialer shows its not-switched-on state and its controls
    # are disabled; only the boolean state is rendered here,
    # never any provider value.
    from .pstn import pstn_ready
    if pstn_ready():
        pstn_section = (
            '<div class="card"><h2>Call any phone number</h2>'
            '<p class="note">Dial any real number — the call '
            "leaves the website through the connected phone "
            "network, from the site's caller number. Any "
            "per-minute cost belongs to your account. Calls are "
            "never recorded.</p>"
            '<input type="tel" id="dialInput" '
            'placeholder="+1 503 555 0100" autocomplete="off" />'
            '<button class="btn" id="dialBtn">Call</button>'
            '<p class="note" id="dialStatus"></p></div>'
        )
    else:
        pstn_section = (
            '<div class="card"><h2>Call any phone number</h2>'
            '<p class="note"><strong>Website-to-any-number '
            "calling is not switched on yet.</strong> When the "
            "owner connects the phone-network provider, this is "
            "where you will dial any real number. For now, "
            "Website Phone reaches members who have this page "
            "open.</p>"
            '<input type="tel" id="dialInput" '
            'placeholder="+1 503 555 0100" disabled />'
            '<button class="btn" id="dialBtn" disabled>Call'
            "</button></div>"
        )
    return (
        page.replace(
            "<!-- FLEET-CSS -->",
            f'<link rel="stylesheet" href="{BASE}/assets/fleet.css">',
        )
        .replace("<!-- PSTN-SECTION -->", pstn_section)
        .replace("/*BASE*/", BASE)
        .replace("<!-- MEMBER-NAME -->", esc(member["name"]))
        .replace("<!-- MEMBER-EMAIL -->", esc(member["email"]))
        .replace("<!-- MEMBER-PHONE -->",
                 esc(member["phone_number"] or ""))
        .replace("<!-- MEMBER-EMAIL-JSON -->", json.dumps(member["email"]))
        .replace("<!-- OWNER-LOG -->", owner_log)
    )


def prototypes_page():
    """Apple Air Prototypes — index page for Taylor's seven
    interactive Apple Air prototype HTML files, published
    2026-11-29 at Taylor's direction ("Publish prototypes").
    The prototype files themselves are served byte-identical
    by the /prototypes/<slug> routes in routes.py. An eighth
    entry, the Solar System Explorer, was built in-house from
    Taylor's design image and added 2026-12-20 at his
    "Install" direction; it is linked from its own card on
    the index page and is not part of the Apple Air set. A
    further six UI Portfolio pages (glasslogin, glassui,
    reviveai, shopadmin, dbmonitor, myfinance) were built
    in-house from his Oct 8, 2026 Instagram portfolio
    carousel and added 2026-12-25 at his "Build to reality"
    direction, linked from their own card on the index —
    and rebuilt the same day at his "No demo only real"
    direction to render from real sources (see
    app_pkg/realpages.py); they are no longer static files."""
    return _bundle_page("prototypes.html", "Apple Air Prototypes")


def lanicloud_page():
    """LAN for iCloud — AirPlay Diagnostics: the diagnostic core
    of Taylor's LAN for iCloud guide as three stdlib-only Python
    tools (mDNS discovery probe, pcap analyzer, LAN readiness
    check). Installed + verified 2026-11-29 (pytest 15 passed,
    synthetic fixtures); published the same day at Taylor's
    direction ("Publish"). Runs on the user's own Mac on the
    home LAN — NOT a hosted service here."""
    return _bundle_page("lanicloud.html", "LAN for iCloud")


def emspackage_page():
    """EMS Package — Taylor's composite EMS document (Phonolium
    matrix analyses, the EMS/clinical training audit log, the
    legal/evidentiary audit bundle log, and the ACS + Cyanide
    word-matrix extractions), installed 2026-11-29 and sold as a
    $15 one-time product at Taylor's direction ("Install and add
    to $15"). The page is a summary only — the bundle itself is
    delivered through the purchase-gated /content/emspackage
    download, never free from this page."""
    return _bundle_page("emspackage.html", "EMS Package")


def phonolium_page():
    """Phonolium Package — Complete Reference and Study Guide:
    the complete reference and study guide for the Phonolium
    word-matrix system (structural evolution, full matrix
    flowchart, practice problem set, manual reference),
    installed 2026-11-29 and sold as a $15 one-time product at
    Taylor's direction ("Install and add to $15"). The page is a
    summary only — the bundle itself is delivered through the
    purchase-gated /content/phonolium download."""
    return _bundle_page("phonolium.html", "Phonolium Package")


def prototypes_store_page():
    """Apple Air Prototypes — the product's own purchase page
    (the microsite), served here as a standalone page tree
    outside the store catalog (2026-11-30). Taylor directed a
    standalone microsite at prototypes.911transedu.net; that
    subdomain's Route 53 record could not be created from the
    fleet's tooling (the only AWS credential in the pipeline,
    zillion-service-user, is denied route53:List and
    route53:Change on the zone), so the microsite ships on this
    path until the record exists. The fleet-side service,
    vhost, and TLS name for the subdomain are committed and
    ready (services/prototypes-site); when the DNS lands, this
    page's content moves there unchanged and
    catalog.PROTOTYPES_MICROSITE_URL flips to the subdomain.
    The page presents the product and the Cash App purchase
    steps; delivery stays the purchase-gated
    /content/prototypes download."""
    return _bundle_page("prototypes-store.html", "Apple Air Prototypes")


def bodypalace_shell():
    """Body Palace Tracker — the app shell for Taylor's recovered
    Replit project (pulled and deleted from Replit 2026-11-26 at
    Taylor's direction, then installed, built with Vite base
    /members/bodypalace/, and deployed here). The built files live
    in bodypalace/ beside this file; the asset route in routes.py
    streams them. The app is a client-side tracker (React); its
    data lives in the visitor's browser, nothing is stored
    server-side."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bodypalace", "index.html"),
            encoding="utf-8",
        ) as fh:
            return fh.read()
    except OSError:
        return (
            "<h1>Body Palace Tracker unavailable</h1>"
            "<p>The Body Palace Tracker build is missing on the server.</p>"
        )


def cport_page():
    """C-Port Python — the installable CPython package for the
    C-Port serial protocol (C extension cserialproto + pipeline),
    extracted from Taylor's C-Port_Python.docx and built, tested
    and installed 2026-11-22 at Taylor's direction. Served from
    cport.html beside this file, same pattern as ssk_page; public
    like the buy pages. The fleet cport service keeps running the
    pure-Python pipeline — this page changes nothing live."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cport.html"),
            encoding="utf-8",
        ) as fh:
            page = fh.read()
    except OSError:
        return (
            "<h1>C-Port Python unavailable</h1>"
            "<p>The C-Port Python page is missing on the server.</p>"
        )
    return page.replace(
        "<!-- FLEET-CSS -->",
        f'<link rel="stylesheet" href="{BASE}/assets/fleet.css">',
    )


def words_page():
    """Words Generator — the Python tool that drafts words from
    Taylor's own notes (order-2 Markov chain over the notes'
    vocabulary), built 2026-11-22 at Taylor's direction toward
    the 95,000-word Ulysses writing goal. Served from words.html
    beside this file, same pattern as ssk_page; public like the
    buy pages. The tool itself downloads at
    /members/words/words_generator.py."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "words.html"),
            encoding="utf-8",
        ) as fh:
            page = fh.read()
    except OSError:
        return (
            "<h1>Words Generator unavailable</h1>"
            "<p>The Words Generator page is missing on the server.</p>"
        )
    return page.replace(
        "<!-- FLEET-CSS -->",
        f'<link rel="stylesheet" href="{BASE}/assets/fleet.css">',
    )


def fsh_page():
    """FSH — Follicle Stinukating Hornone: the full pulled-in
    analysis of Taylor's word-matrix document (interlocking letter
    clusters — beams, hubs, anchors, latches — and the graph-theory
    reading: semantic networks, centrality, PageRank), installed
    2026-11-25 at Taylor's direction ("Install and deploy" / "New
    FSH page on the member site" / "With all pull ins"). Served
    from fsh.html beside this file, same pattern as words_page;
    public like the buy pages. Source document is Taylor's
    "Follicle Stinukating Hornone.docx" (OneDrive, linked on the
    page); the analysis text is an outside AI's read, pulled in in
    full at Taylor's direction."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fsh.html"),
            encoding="utf-8",
        ) as fh:
            page = fh.read()
    except OSError:
        return (
            "<h1>FSH unavailable</h1>"
            "<p>The FSH page is missing on the server.</p>"
        )
    return page.replace(
        "<!-- FLEET-CSS -->",
        f'<link rel="stylesheet" href="{BASE}/assets/fleet.css">',
    )


def root_page():
    """The one site's front door (2026-11-25 — Taylor: "Make all
    the same site" / "One site at 911transedu.net" / "Make the
    final move"). The gateway's apex server block proxies
    https://911transedu.net/ to this page; it presents 911TransEdu
    as one site with its two subdomain doors, Training
    (ems.911transedu.net) and Members (members.911transedu.net).
    Served from root.html beside this file, same pattern as
    ssk_page; public like the buy pages."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "root.html"),
            encoding="utf-8",
        ) as fh:
            page = fh.read()
    except OSError:
        return (
            "<h1>911TransEdu unavailable</h1>"
            "<p>The front page is missing on the server.</p>"
        )
    return page.replace(
        "<!-- FLEET-CSS -->",
        f'<link rel="stylesheet" href="{BASE}/assets/fleet.css">',
    )


def streamapp_page():
    """Stream Mic — the phone app: the Stream Mic rebuilt as a
    Python app for the phone (BeeWare Briefcase/Toga), built
    2026-11-25 at Taylor's direction ("Create python" — a Python
    app for the phone, like SSK Python), so Enable starts the
    stream with no Safari pop-out in the flow. The receiver stays
    on this server (the original /members/stream/upload protocol,
    open access). Served from streamapp.html beside this file,
    same pattern as ssk_page; public like the buy pages. The
    project downloads at /members/streamapp/streammic-briefcase.zip;
    the signed iOS build runs on the Mac."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "streamapp.html"),
            encoding="utf-8",
        ) as fh:
            page = fh.read()
    except OSError:
        return (
            "<h1>Stream Mic app unavailable</h1>"
            "<p>The Stream Mic app page is missing on the server.</p>"
        )
    return page.replace(
        "<!-- FLEET-CSS -->",
        f'<link rel="stylesheet" href="{BASE}/assets/fleet.css">',
    )


def stream_page():
    """Stream Mic — streams a phone microphone (or screen +
    microphone) to this server in 10-second chunks (built 2026-11-24
    at Taylor's direction: "Create a python to allow streaming").
    Served from stream.html beside this file, same pattern as
    words_page. OPEN ACCESS kept 2026-11-25 at Taylor's direction:
    the page and the upload route carry no sign-in gate. (A pasted
    open-access rebuild served for part of 2026-11-25; Taylor
    directed the code back to this original build the same day,
    keeping open access — the public session listing and chunk
    downloads from the pasted build are gone.) The standalone
    receiver downloads at /members/stream/stream_receiver.py."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "stream.html"),
            encoding="utf-8",
        ) as fh:
            page = fh.read()
    except OSError:
        return (
            "<h1>Stream Mic unavailable</h1>"
            "<p>The Stream Mic page is missing on the server.</p>"
        )
    return page.replace(
        "<!-- FLEET-CSS -->",
        f'<link rel="stylesheet" href="{BASE}/assets/fleet.css">',
    )


def appletv_page():
    """Apple TV wrapper — the 'Cave' launcher plus recording panel,
    wired into the real member-server flow 2026-12-06 at Taylor's
    direction ("Wire it in"). Served from appletv.html beside this
    file, same pattern as stream_page. The launcher tiles are the
    Psychic EMT linked services (Apple TV, Netflix, 44 Blue, USO,
    NCIS — roles only, no names). The recording panel runs the
    EXISTING Stream Mic session flow: Start opens a session and the
    browser POSTs 10-second microphone chunks to the same
    /members/stream/upload endpoint the Stream Mic page uses; the
    panel's chunk log is each chunk exactly as the server confirms
    it. Taylor's recording barriers hold exactly: no live feed (the
    panel never plays audio; the token-gated session/chunk read
    routes stay Jasmine's and are not used here), nothing records
    outside a started session, phone calls are never recorded, and
    there is no automatic transcription — transcription is only
    when Taylor asks, from the saved chunks. Signed-in members
    only (the route enforces it)."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "appletv.html"),
            encoding="utf-8",
        ) as fh:
            page = fh.read()
    except OSError:
        return (
            "<h1>Apple TV wrapper unavailable</h1>"
            "<p>The Apple TV page is missing on the server.</p>"
        )
    return page.replace(
        "<!-- FLEET-CSS -->",
        f'<link rel="stylesheet" href="{BASE}/assets/fleet.css">',
    )


def ares_page():
    """Oregon City ARES (OCARES) webpage — installed 2026-12-06 at
    Taylor's direction ("Install") from Taylor's own document
    All_of_the_above.docx. The HTML in ares.html is served EXACTLY
    as the document provided it — content, roster, and wording
    untouched (the roster's other names are placeholders as
    received). Same loader pattern as appletv_page/stream_page:
    read the file beside this package and run the FLEET-CSS
    replace (the document's page is fully self-styled, so the
    replace is a no-op and the bytes stay the document's own).
    Signed-in members only (the route enforces it)."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ares.html"),
            encoding="utf-8",
        ) as fh:
            page = fh.read()
    except OSError:
        return (
            "<h1>Oregon City ARES unavailable</h1>"
            "<p>The ARES page is missing on the server.</p>"
        )
    return page.replace(
        "<!-- FLEET-CSS -->",
        f'<link rel="stylesheet" href="{BASE}/assets/fleet.css">',
    )


def blocks_page():
    """Flex Blocks — Taylor's Amazon Flex blocks with per-block
    timestamped timelines and the email-confirmed pay record,
    rendered from the Flex earnings log + pay record as of
    2026-11-22 (added 2026-11-22 at Taylor's direction: 'A Blocks
    page in members — my Flex blocks, timeline and pay').
    Served from blocks.html beside this file, same pattern as
    ssk_page; public like the buy pages. Tag: Flex."""
    try:
        with open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "blocks.html"),
            encoding="utf-8",
        ) as fh:
            page = fh.read()
    except OSError:
        return (
            "<h1>Flex Blocks unavailable</h1>"
            "<p>The Flex Blocks page is missing on the server.</p>"
        )
    return page.replace(
        "<!-- FLEET-CSS -->",
        f'<link rel="stylesheet" href="{BASE}/assets/fleet.css">',
    ).replace(
        "<!-- COMMUNITY-BLOCKS -->",
        _community_blocks_html(),
    )


def _ach_section(course, member, amount, addon=None):
    """ACH (eCheck) section for the buy page — "" unless the
    checkout is configured (config.ACH_CHECKOUT_READY: the eCheck
    switch plus the Accept.js identifiers) — an
    exists-only-while-configured section.

    addon (the Phonolium add-on, Taylor, 2026-12-11): when the
    buy page offers the add-on checkbox, the section's amounts
    carry the .addon-amt marker the checkbox script rewrites,
    and the checkout posts the bundle product key instead of
    this product's key while the box is checked — the ledger
    charges its server-side price for whichever key is posted,
    so the buyer still never names an amount.

    The bank fields carry NO name attributes and sit outside any
    form: nothing on this page can submit them to our server. The
    inline script hands them to Accept.js (Accept.dispatchData
    with bankData), which exchanges them at Authorize.net for a
    one-time payment nonce; only the nonce, the product key, the
    member's account email, an idempotency key, and the
    authorization assertion are posted — to the payment ledger's
    public checkout route, which charges the server-side catalog
    amount. The pay button stays disabled until the WEB debit
    authorization box is checked.

    When config.RENEWAL_OFFER_READY holds (the renewal switch is on
    as well), the section also renders the optional auto-renew
    checkbox — the recurring debit authorization — and the script
    posts auto_renew=true with the checkout; the ledger enrolls the
    buyer from the completed charge and the result message shows
    the one-time cancel code."""
    if not ACH_CHECKOUT_READY:
        return ""
    if member is not None and course["key"] in member_access(member["id"]):
        return ""
    if member is None:
        return (
            '<div class="card"><h2>Or pay by bank account — ACH</h2>'
            '<p class="small">You can also pay by bank account (ACH) '
            "once you sign in — your account comes first, because "
            "your account email is how the payment is matched.</p></div>"
        )
    script = """<script>
(function () {
  var btn = document.getElementById("ach-pay");
  var auth = document.getElementById("ach-auth");
  var msg = document.getElementById("ach-msg");
  function show(text, ok) {
    msg.textContent = text;
    msg.className = ok ? "msg ok" : "msg";
    msg.style.display = "block";
  }
  auth.addEventListener("change", function () { btn.disabled = !auth.checked; });
  btn.addEventListener("click", function () {
    if (!auth.checked) { return; }
    btn.disabled = true;
    var bankData = {
      accountNumber: document.getElementById("ach-account").value,
      routingNumber: document.getElementById("ach-routing").value,
      nameOnAccount: document.getElementById("ach-name").value,
      accountType: document.getElementById("ach-type").value
    };
    var secureData = {
      authData: { apiLoginID: __LOGIN__, clientKey: __CLIENT_KEY__ },
      bankData: bankData
    };
    Accept.dispatchData(secureData, function (response) {
      if (response.messages.resultCode === "Error") {
        var parts = [];
        for (var i = 0; i < response.messages.message.length; i++) {
          parts.push(response.messages.message[i].text);
        }
        show("Your bank details were not accepted: " + parts.join(" "), false);
        btn.disabled = false;
        return;
      }
      document.getElementById("ach-account").value = "";
      document.getElementById("ach-routing").value = "";
      var payload = {
        product: __PRODUCT__,
        nonce: response.opaqueData.dataValue,
        descriptor: response.opaqueData.dataDescriptor,
        email: __EMAIL__,
        authorization: true,
        auto_renew: (document.getElementById("ach-renew") || {}).checked === true,
        account_type: bankData.accountType,
        idempotency_key: __IDEM__
      };
      fetch("/ledger/checkout/echeck", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      }).then(function (r) {
        return r.json().then(function (doc) { return { doc: doc }; });
      }).then(function (res) {
        var doc = res.doc || {};
        if (doc.error) { show(doc.error, false); btn.disabled = false; return; }
        var out = doc.echeck_checkout || {};
        if (out.approved) {
          var text = "Payment submitted — thank you. eCheck payments take " +
               "several business days to settle; your access unlocks " +
               "as soon as the payment is confirmed.";
          if (payload.auto_renew) {
            var rn = out.auto_renew || {};
            if (rn.enrolled && rn.cancel_token) {
              text += " Auto-renewal is ON. Your cancel code is " +
                rn.cancel_token + " — save it: with your account email " +
                "and this code you can cancel renewal anytime.";
            } else if (rn.enrolled) {
              text += " Auto-renewal is ON for this purchase.";
            } else {
              text += " Auto-renewal could not be set up — your purchase " +
                "is complete; email us to enable it.";
            }
          }
          show(text, true);
        } else if (out.deduplicated) {
          show(out.message || "This payment was already submitted.", true);
        } else {
          show(out.message || "The payment was not approved.", false);
          btn.disabled = false;
        }
      }).catch(function () {
        show("Something went wrong sending the payment. Please try " +
             "again, or use Cash App above.", false);
        btn.disabled = false;
      });
    });
  });
})();
</script>"""
    if addon:
        product_js = (
            '(document.getElementById("phonolium-addon") && '
            'document.getElementById("phonolium-addon").checked) '
            f'? {json.dumps(addon["alt_product"])} '
            f': {json.dumps(course["key"])}'
        )
        amt = f'<span class="addon-amt">{amount}</span>'
    else:
        product_js = json.dumps(course["key"])
        amt = amount
    script = (
        script.replace("__LOGIN__", json.dumps(AUTHNET_API_LOGIN_ID))
        .replace("__CLIENT_KEY__", json.dumps(AUTHNET_CLIENT_KEY))
        .replace("__PRODUCT__", product_js)
        .replace("__EMAIL__", json.dumps(member["email"]))
        .replace("__IDEM__", json.dumps(uuid.uuid4().hex))
    )
    renew_block = ""
    if RENEWAL_OFFER_READY and course.get("interval"):
        # The renew offer exists only for products with a billing
        # cadence (an "interval" in the catalog: CCCE, EMSPR).
        # One-time products (packet, prototypes, emspackage,
        # phonolium) never render it,
        # so their buyers are never asked to authorize a renewal
        # that does not exist.
        # The recurring WEB debit authorization — the payment
        # ledger's renewal.AUTHORIZATION_VERSION "recurring-web-v1";
        # wording changes must land in both places together.
        # Separate from, and optional beside, the one-time
        # authorization below: the ledger enrolls the buyer only
        # when the checkout posts auto_renew=true.
        renew_block = f"""
<label style="font-weight:400"><input id="ach-renew" type="checkbox" style="width:auto;min-height:0;margin-right:8px">Auto-renew: I also authorize Taylor's Transgender Patient Awareness, LLC to debit the same bank account {amount} {course['cadence']} to renew this purchase automatically, starting when the current term ends, until I cancel. I can cancel anytime before a renewal date — with the cancel code shown after checkout, or by emailing taylorsprecher@gmail.com.</label>"""
    return f"""
<div class="card"><h2>Or pay by bank account — ACH</h2>
<p>Pay {amt} straight from your bank account (eCheck). Your
routing and account numbers go only to Authorize.net, the payment
processor — never to this site: your browser exchanges them for a
one-time payment token, and that token is all this site ever sees.</p>
<label for="ach-name">Name on account</label>
<input id="ach-name" type="text" autocomplete="off" maxlength="22">
<label for="ach-routing">Routing number</label>
<input id="ach-routing" type="text" inputmode="numeric" autocomplete="off" maxlength="9">
<label for="ach-account">Account number</label>
<input id="ach-account" type="text" inputmode="numeric" autocomplete="off" maxlength="17">
<label for="ach-type">Account type</label>
<select id="ach-type"><option value="checking">Checking</option><option value="savings">Savings</option></select>
<label style="font-weight:400"><input id="ach-auth" type="checkbox" style="width:auto;min-height:0;margin-right:8px">I authorize Taylor's Transgender Patient Awareness, LLC to debit my bank account for this purchase — a one-time eCheck debit of {amt}.</label>{renew_block}
<p class="small">eCheck payments take several business days to
settle. Access unlocks as soon as the payment is confirmed.</p>
<button id="ach-pay" type="button" disabled>Pay {amt} by bank account</button>
<p id="ach-msg" style="display:none"></p>
</div>
<script src="{esc(ACCEPT_JS_URL)}" charset="utf-8"></script>
{script}"""


def _card_section(course, member, amount, addon=None):
    """Card section for the buy page — "" unless card checkout is
    configured (config.CARD_CHECKOUT_READY: the card switch plus
    the Accept.js identifiers), the same exists-only-while-
    configured pattern as the ACH section (Taylor, 2026-11-30:
    "Or Card ACH" — card purchases process and grant
    automatically, no confirmation, exactly like ACH).

    addon: the Phonolium add-on treatment, as in _ach_section —
    .addon-amt amount markers plus the bundle product key posted
    while the add-on checkbox is checked (Taylor, 2026-12-11).

    The card fields carry NO name attributes and sit outside any
    form: nothing on this page can submit them to our server. The
    inline script hands them to Accept.js (Accept.dispatchData
    with cardData), which exchanges them at Authorize.net for a
    one-time payment nonce; only the nonce, the product key, the
    member's account email, and an idempotency key are posted —
    to the payment ledger's public card checkout route, which
    charges the server-side catalog amount. An approved charge
    is captured at once and the buyer's access is granted by the
    same automatic pipeline that grants ACH purchases.

    No auto-renew checkbox here, deliberately: the renewal
    platform enrolls from, and charges as, eCheck debits only,
    so renewal opt-in lives on the ACH section alone (where it
    has always been). Card purchases are one-time, like the
    GoDaddy Pay Link card rail before them."""
    if not CARD_CHECKOUT_READY:
        return ""
    if member is not None and course["key"] in member_access(member["id"]):
        return ""
    if member is None:
        return (
            '<div class="card"><h2>Or pay by card — right here</h2>'
            '<p class="small">You can also pay by credit or debit '
            "card once you sign in — your account comes first, "
            "because your account email is how the payment is "
            "matched.</p></div>"
        )
    script = """<script>
(function () {
  var btn = document.getElementById("card-pay");
  var msg = document.getElementById("card-msg");
  function show(text, ok) {
    msg.textContent = text;
    msg.className = ok ? "msg ok" : "msg";
    msg.style.display = "block";
  }
  btn.addEventListener("click", function () {
    btn.disabled = true;
    var cardData = {
      cardNumber: document.getElementById("card-number").value.replace(/\\s+/g, ""),
      month: document.getElementById("card-month").value,
      year: document.getElementById("card-year").value,
      cardCode: document.getElementById("card-code").value,
      zip: document.getElementById("card-zip").value,
      fullName: document.getElementById("card-name").value
    };
    var secureData = {
      authData: { apiLoginID: __LOGIN__, clientKey: __CLIENT_KEY__ },
      cardData: cardData
    };
    Accept.dispatchData(secureData, function (response) {
      if (response.messages.resultCode === "Error") {
        var parts = [];
        for (var i = 0; i < response.messages.message.length; i++) {
          parts.push(response.messages.message[i].text);
        }
        show("Your card details were not accepted: " + parts.join(" "), false);
        btn.disabled = false;
        return;
      }
      document.getElementById("card-number").value = "";
      document.getElementById("card-code").value = "";
      var payload = {
        product: __PRODUCT__,
        nonce: response.opaqueData.dataValue,
        descriptor: response.opaqueData.dataDescriptor,
        email: __EMAIL__,
        idempotency_key: __IDEM__
      };
      fetch("/ledger/checkout/card", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      }).then(function (r) {
        return r.json().then(function (doc) { return { doc: doc }; });
      }).then(function (res) {
        var doc = res.doc || {};
        if (doc.error) { show(doc.error, false); btn.disabled = false; return; }
        var out = doc.card_checkout || {};
        if (out.approved) {
          show("Payment approved — thank you. Your access opens " +
               "automatically and will appear on your Member Desk.", true);
        } else if (out.deduplicated) {
          show(out.message || "This payment was already submitted.", true);
        } else {
          show(out.message || "The payment was not approved.", false);
          btn.disabled = false;
        }
      }).catch(function () {
        show("Something went wrong sending the payment. Please try " +
             "again, or use Cash App above.", false);
        btn.disabled = false;
      });
    });
  });
})();
</script>"""
    if addon:
        product_js = (
            '(document.getElementById("phonolium-addon") && '
            'document.getElementById("phonolium-addon").checked) '
            f'? {json.dumps(addon["alt_product"])} '
            f': {json.dumps(course["key"])}'
        )
        amt = f'<span class="addon-amt">{amount}</span>'
    else:
        product_js = json.dumps(course["key"])
        amt = amount
    script = (
        script.replace("__LOGIN__", json.dumps(AUTHNET_API_LOGIN_ID))
        .replace("__CLIENT_KEY__", json.dumps(AUTHNET_CLIENT_KEY))
        .replace("__PRODUCT__", product_js)
        .replace("__EMAIL__", json.dumps(member["email"]))
        .replace("__IDEM__", json.dumps(uuid.uuid4().hex))
    )
    return f"""
<div class="card"><h2>Or pay by card — right here</h2>
<p>Pay {amt} by credit or debit card without leaving this
page. Your card number goes only to Authorize.net, the payment
processor — never to this site: your browser exchanges it for a
one-time payment token, and that token is all this site ever
sees. An approved payment opens your access automatically — no
confirmation wait.</p>
<label for="card-name">Name on card</label>
<input id="card-name" type="text" autocomplete="off" maxlength="64">
<label for="card-number">Card number</label>
<input id="card-number" type="text" inputmode="numeric" autocomplete="off" maxlength="23">
<label for="card-month">Expiration month (MM)</label>
<input id="card-month" type="text" inputmode="numeric" autocomplete="off" maxlength="2">
<label for="card-year">Expiration year (YYYY)</label>
<input id="card-year" type="text" inputmode="numeric" autocomplete="off" maxlength="4">
<label for="card-code">Security code (CVV)</label>
<input id="card-code" type="text" inputmode="numeric" autocomplete="off" maxlength="4">
<label for="card-zip">Billing ZIP</label>
<input id="card-zip" type="text" autocomplete="off" maxlength="10">
<button id="card-pay" type="button">Pay {amt} by card</button>
<p id="card-msg" style="display:none"></p>
</div>
<script src="{esc(ACCEPT_JS_URL)}" charset="utf-8"></script>
{script}"""


def _addon_pointer_page(course, member=None, message="", ok=False):
    """Buy page for an add-on-only product (phonolium — Taylor,
    2026-12-11: "Make Phonolium package a $5 add on to EMS
    package" / "Charge becomes per person").

    No standalone purchase lives here any more: the page states
    the add-on terms and points at the EMS Package buy page,
    where the $5 add-on is sold. Existing owners keep their
    access note and download here, exactly where they have
    always been — access is never revoked."""
    msg = f'<p class="msg{" ok" if ok else ""}">{esc(message)}</p>' if message else ""
    base = COURSE_BY_KEY[ADDON["base_key"]]
    if member is not None and course["key"] in member_access(member["id"]):
        action = (
            "<p><strong>You already have access to this product.</strong></p>"
            f'<p><a class="btn" href="{BASE}/content/{course["key"]}">'
            "Download the full contents</a></p>"
        )
    else:
        if member is not None and ADDON["base_key"] in member_access(member["id"]):
            lead = (
                "<p>You already own the EMS Package — you can add "
                "the Phonolium Package to your account for $5 from "
                "the EMS Package buy page.</p>"
            )
        elif member is not None:
            lead = (
                "<p>Get it with the EMS Package on the EMS Package "
                "buy page — check the add-on box there and both "
                "open on your account.</p>"
            )
        else:
            lead = (
                "<p>Get it with the EMS Package on the EMS Package "
                "buy page — your account comes first, because the "
                "add-on is granted to the account that pays.</p>"
            )
        action = (
            f"{lead}"
            f'<p><a class="btn" href="{BASE}/buy/{base["key"]}">'
            "Go to the EMS Package — $15, Phonolium add-on $5</a></p>"
        )
    body = f"""
<h1>Buy — {esc(course["name"])}</h1>
<p class="small">Taylor's Transgender Patient Awareness, LLC · sold only on this site</p>
{msg}
<div class="card"><h2>Price: $5 as an add-on to the EMS Package</h2>
<p>The Phonolium Package is no longer sold on its own. It is a
<strong>$5 add-on</strong> to the EMS Package ($15) — $20 total
with the add-on. The charge is <strong>per person</strong>:
each buyer pays their own $5 on their own account, and the
add-on is granted to the paying account only.</p>
<p class="small">See the <a href="{BASE}/phonolium">Phonolium
Package page</a> for the summary of what the package holds.</p>
{action}
</div>
<p><a class="btn secondary" href="{BASE}/preview">Preview the courses</a>
<a class="btn secondary" href="{BASE}/desk">Member Desk</a></p>
"""
    return PAGE.format(base=BASE, title=f"Buy — {course['short']}", body=body)


def _btc_deposit_section(member, course, amount, btc_amount,
                         addon_offer, ph, pending_keys):
    """The Bitcoin section in its Cash App form — rendered only
    while BITCOIN_DEPOSIT_ADDRESS is set (Taylor, 2026-12-12:
    "Deploy fix to convert and deposit"; wording fix approved
    2026-12-18). The deposit value IS Taylor's Cash App cashtag —
    it works only inside Cash App, so the section says so, and it
    tells the buyer to put their account email in the payment
    note: that email plus the exact BTC amount is what the
    Bitcoin auto-confirm matches on. The cashtag stands alone on
    its own line so a long-press copies just the cashtag. The USD
    price always shows; the BTC amount is the live CoinGecko quote
    from btc_quote, and when the rate is unreachable the section
    says the amount is quoted at deposit time rather than showing
    a stale or invented rate. Ordering rides the same
    /bitcoin/order route and records as pending in USD — access
    opens only when the payment is confirmed, the standing
    enforcement for every manual rail."""
    addr_line = f"<p><code>{esc(BITCOIN_DEPOSIT_ADDRESS)}</code></p>"
    if btc_amount is not None:
        send_step = (
            f"<li>In Cash App, send exactly <strong>{btc_amount} "
            f"BTC</strong> (the Bitcoin amount for {amount} at the "
            f"current rate) to this cashtag, with your account "
            f"email in the payment note:{addr_line}</li>"
        )
        button_amt = f"{btc_amount} BTC"
    else:
        send_step = (
            f"<li>The price is <strong>{amount}</strong>. The BTC "
            "amount is quoted at deposit time — in Cash App, send "
            "the Bitcoin value of the price to this cashtag, with "
            "your account email in the payment note:"
            f"{addr_line}</li>"
        )
        button_amt = amount
    if member is not None:
        with _lock:
            btc_pending = _db.execute(
                "SELECT * FROM manual_orders WHERE member_id = ? AND "
                f"course_key IN ({ph}) AND method = 'bitcoin' "
                "AND status = 'pending' ORDER BY created_at",
                (member["id"], *pending_keys),
            ).fetchall()
        if btc_pending:
            o = btc_pending[-1]
            action = (
                f'<p>Your Bitcoin order #{o["id"]} is recorded and '
                f"awaiting payment: send "
                f"<strong>{esc(o['amount_text'])}</strong> in Cash "
                "App to this cashtag, with your account email in "
                "the payment note:</p>"
                f"{addr_line}"
                "<p class=\"small\">Access opens automatically "
                "when the payment is confirmed.</p>"
            )
        else:
            addon_box = (
                '<label style="font-weight:400">'
                '<input type="checkbox" name="addon" '
                'value="phonolium" '
                'style="width:auto;min-height:0;margin-right:8px">'
                "Add the Phonolium Package — $5 per person "
                "(the recorded order shows the exact Bitcoin "
                "amount for the $20.00 total)</label>"
                if addon_offer else ""
            )
            action = (
                f'<form method="post" action="{BASE}/bitcoin/order">'
                f'<input type="hidden" name="course_key" '
                f'value="{course["key"]}">'
                f"{addon_box}"
                f'<button class="secondary" type="submit">Record my '
                f"Bitcoin order — {button_amt}</button></form>"
                '<p class="small">Recording the order reserves '
                "it — your access opens when the payment is "
                "confirmed. For instant access, pay by card "
                "above.</p>"
            )
    else:
        action = (
            f'<p><a class="btn secondary" href="{BASE}/">Sign in / '
            "Create your free account</a></p>"
            '<p class="small">Your account comes first — record '
            "your order here before you send, so the payment can "
            "be matched to your account.</p>"
        )
    return f"""
<div class="card btc-card"><h2>Or pay with Bitcoin — in Cash App</h2>
<ol>
{send_step}
<li>Record your order on this page first, then send the payment
— the recorded amount plus the email in your payment note is
how your payment is matched to your account.</li>
<li>Your access opens automatically when the payment is
confirmed. Your download then appears on your Member Desk.</li>
</ol>
{action}
</div>"""


def _buy_page_body(course, member=None, message="", ok=False):
    """Stable public purchase page for one product: /members/buy/<key>.

    Section order (Taylor, 2026-12-01: "All pages have to be
    updated"): price first, then the on-site card section, then
    ACH, then the Cash App how-to — the card option used to sit
    below the manual rails, where a buyer who recorded a Cash App
    order first never saw it (recording any order grants access,
    and the card section exists only while the member has no
    access). One shared function, so every product's buy page
    carries the same order.

    The page always shows the price, the cashtag, and the note
    guidance (the buyer's account email). Payment enforcement
    (Taylor, 2026-12-01): the on-site card payment is LIVE and
    the standing way to pay — card/ACH access opens at approval;
    manual-rail orders (Cash App / Bitcoin) record as
    awaiting payment and open access only at confirmed payment.
    This supersedes the 2026-11-30 automatic processing for the
    manual rails.
    Bitcoin is offered alongside Cash App cash (Taylor, 2026-11-12):
    sent inside Cash App to the same cashtag at the live-quoted BTC
    amount. Since 2026-12-12 an on-chain deposit address can be set
    (BITCOIN_DEPOSIT_ADDRESS): while it is set the section renders
    in its deposit-address form instead — same live quote, same
    pending-until-confirmed enforcement.
    Bitcoin Lightning is offered alongside too (Taylor, 2026-12-10:
    "Add lightning"): sent over the Lightning Network to the
    cashtag's Lightning Address (taylorsprecher2026@cash.app), landing
    in the same Cash App Bitcoin balance. Wording only — Lightning is
    a manual rail: the payment is held as pending and access opens
    when the payment is confirmed, exactly like Cash App and Bitcoin;
    no order or grant logic changes.
    Card subscriptions (card, Apple Pay, Google Pay, ACH) run on
    this page presents the manual rails — Cash App and Bitcoin inside Cash App (the
    GoDaddy Pay Link rail was removed 2026-12-11). Signed-in
    members get the order buttons on this page; everyone else
    gets the sign-in/create-account step first (their account
    email is the identity the payment note must carry)."""
    if course.get("addon_only"):
        # Add-on-only product (phonolium, 2026-12-11): its buy
        # page is the pointer page — no standalone sale here.
        return _addon_pointer_page(course, member, message, ok)
    msg = f'<p class="msg{" ok" if ok else ""}">{esc(message)}</p>' if message else ""
    amount = f"${course['cents'] / 100:,.2f}"
    # The Phonolium add-on offer on the EMS Package buy page
    # (Taylor, 2026-12-11): a member who holds neither product
    # can add Phonolium for $5 (the $20 bundle); a member who
    # already owns the EMS Package but not Phonolium gets the
    # $5 add-on section below instead. Members who already hold
    # Phonolium are offered nothing — their access stands.
    _access = member_access(member["id"]) if member is not None else set()
    addon_offer = (
        course["key"] == ADDON["base_key"]
        and ADDON["addon_key"] not in _access
        and ADDON["base_key"] not in _access
    )
    addon_owned_base = (
        course["key"] == ADDON["base_key"]
        and ADDON["base_key"] in _access
        and ADDON["addon_key"] not in _access
    )
    # A pending bundle order (the EMS Package with the Phonolium
    # add-on) belongs to the base product's buy page too — it
    # records under the bundle order key, not the product key.
    _pending_keys = [course["key"]]
    if course["key"] == ADDON["base_key"]:
        _pending_keys.append(ADDON["bundle_order_key"])
    _ph = ",".join("?" * len(_pending_keys))
    if member is not None and course["key"] in member_access(member["id"]):
        action = (
            "<p><strong>You already have access to this product.</strong></p>"
            f'<p><a class="btn" href="{BASE}/content/{course["key"]}">'
            "Download the full contents</a></p>"
        )
    elif member is not None:
        with _lock:
            pending = _db.execute(
                "SELECT * FROM manual_orders WHERE member_id = ? AND "
                f"course_key IN ({_ph}) AND method = 'cashapp' "
                "AND status = 'pending' ORDER BY created_at",
                (member["id"], *_pending_keys),
            ).fetchall()
        if pending:
            o = pending[-1]
            action = (
                f'<p>Your Cash App order #{o["id"]} is recorded and '
                f"awaiting payment: send "
                f"<strong>{esc(o['amount_text'])}</strong> to "
                f"<code>{esc(CASHAPP_CASHTAG)}</code> in Cash App with your "
                "account email in the payment note. Access opens when "
                "the payment is confirmed.</p>"
            )
        else:
            addon_box = (
                '<label style="font-weight:400">'
                '<input type="checkbox" name="addon" value="phonolium" '
                'style="width:auto;min-height:0;margin-right:8px">'
                "Add the Phonolium Package — $5 per person "
                "(order total $20.00)</label>"
                if addon_offer else ""
            )
            action = (
                f'<form method="post" action="{BASE}/cashapp/order">'
                f'<input type="hidden" name="course_key" value="{course["key"]}">'
                f"{addon_box}"
                f'<button type="submit">Record my Cash App order — {amount}</button></form>'
                '<p class="small">Recording the order reserves it — '
                "your access opens when the payment is confirmed. "
                "For instant access, pay by card above.</p>"
            )
    else:
        action = (
            f'<p><a class="btn" href="{BASE}/">Sign in / Create your free '
            "account</a></p>"
            '<p class="small">Your account comes first — the email on it '
            "is what you put in the Cash App note, and it is the account "
            "that receives the access.</p>"
        )
    per_person = (
        "<p>Course access is <strong>$15 per person</strong> — each "
        "buyer needs their own account and payment.</p>"
        if course["key"] == "ccce"
        else ""
    )
    # Product introductions for the one-time products (the courses
    # present themselves on the Preview page instead).
    if course["key"] == "packet":
        intro = """
<p><strong>What you get:</strong> the EMS Training Packet —
Transgender &amp; Non-Binary Patient Care (August 2026), as a zip
of the two Word documents:</p>
<ul>
<li><strong>Component 1 — EMS Quick Reference Card:</strong>
first contact, anatomy assessment, the chest-binding critical
field actions, hormone therapy effects, pregnancy, scene
conduct, and the documentation checklist.</li>
<li><strong>Component 2 — EMS Classroom Training Handout:</strong>
language and communication, anatomy-based assessment, the
hormone therapy clinical reference, scene conduct and
professionalism, documentation best practices, classroom
activities, and a self-assessment quiz with answer key.</li>
</ul>
<p class="small">Component 3 (Field Simulation and Scenario
Competency Assessment) is not yet available.</p>"""
    elif course["key"] == "prototypes":
        intro = f"""
<p><strong>What you get:</strong> all seven interactive Apple
Air prototypes as one zip download, under their original file
names: Apple Air TV (Spatial Cinema &amp; Entertainment), the
Apple Air Ecosystem Showcase, Apple Air Watch, the macOS LAN
Connection prototype, MacBook Air, Apple Air TV 47-inch, and
iPad Air.</p>
<p>Every prototype is also free to view, right in the browser,
on the <a href="{BASE}/prototypes">Apple Air Prototypes
page</a> — buying the set gets you the files themselves, to
keep.</p>"""
    elif course["key"] == "emspackage":
        intro = f"""
<p><strong>What you get:</strong> the EMS Package — Taylor's
composite EMS document, as a zip holding the original document,
a complete plain-text rendering of it, and a README:</p>
<ul>
<li><strong>Phonolium matrix analyses:</strong> the [UM]
junction's degree at each stage of the matrix's evolution, and
the structural connections for adding HYPERKALEMIA to the
lattice.</li>
<li><strong>The processing log:</strong> an internal audit
summary of the EMS/clinical training audit &amp; package, the
legal/evidentiary audit bundle, and the conceptual word-matrix
extractions.</li>
<li><strong>The word-matrix sections:</strong> the Acute
Coronary Syndrome (ACS) Word-Matrix and the Cyanide
Word-Matrix, with their comparisons and consolidated master
summaries.</li>
</ul>
<p class="small">This is a separate document from the EMS
Training Packet above. See the <a href="{BASE}/emspackage">EMS
Package page</a> for the summary.</p>"""
    elif course["key"] == "phonolium":
        intro = f"""
<p><strong>What you get:</strong> the Phonolium Package —
Complete Reference and Study Guide, as a zip holding the
original Word document, a complete plain-text rendering of it,
and a README. The guide's four sections:</p>
<ul>
<li><strong>Structural Evolution</strong> of the Phonolium
matrix, stage by stage (GERANIUM, ETERNIUM, PHONOLIUM,
TITANIUM; the [UM] and [NI] junctions).</li>
<li><strong>Full Matrix Flowchart:</strong> nodes, junctions,
and connections of the complete matrix.</li>
<li><strong>Practice Problem Set.</strong></li>
<li><strong>Manual Reference:</strong> terminology, structural
rules, current specifications, the integration protocol, the
diagnostic guide, and the quick reference card.</li>
</ul>
<p class="small">See the <a href="{BASE}/phonolium">Phonolium
Package page</a> for the summary.</p>"""
    else:
        intro = ""
    # The GoDaddy Pay Link section that used to sit here was
    # removed (Taylor, 2026-12-11: "Delete the GoDaddy Pay Link
    # rail from the buy pages" — the site runs on its built-in
    # payment options: on-site card, ACH, Cash App, Bitcoin and
    # Lightning). Past GoDaddy orders stay on the record: the
    # roster/desk labels and the /godaddy/order recording route
    # are untouched, only the buyer-facing offering is gone.
    # Bitcoin alongside Cash App cash (Taylor, 2026-11-12: "Offer
    # bitcoin alongside"): paid INSIDE Cash App to the cashtag — Cash
    # App shows Taylor no on-chain deposit address ("There isn't
    # one"), so no address is shown or implied; the buyer sends the
    # quoted BTC amount to the cashtag with their account email in
    # the note and records the order here, exactly like a Cash App
    # cash order. The quote is live from CoinGecko; if the rate is
    # unreachable the option stays named with a check-back note
    # rather than a wrong amount. Since 2026-12-12 Taylor has a
    # Cash App Bitcoin deposit address: while BITCOIN_DEPOSIT_ADDRESS
    # is set, _btc_deposit_section renders in place of this form —
    # the on-chain address with the USD price and the same live
    # quote — and this in-Cash-App form returns the moment the
    # setting is emptied.
    btc_section = ""
    if member is None or course["key"] not in member_access(member["id"]):
        btc_amount, _rate = btc_quote(course["cents"])
        if BITCOIN_DEPOSIT_ADDRESS:
            btc_section = _btc_deposit_section(
                member, course, amount, btc_amount, addon_offer,
                _ph, _pending_keys)
        elif btc_amount is None:
            btc_section = (
                '<div class="card btc-card"><h2>Or pay with Bitcoin '
                '— inside Cash App</h2>'
                '<p class="small">The Bitcoin rate is unavailable right '
                "now — please check back shortly. Cash App cash above "
                "works as usual.</p></div>"
            )
        else:
            if member is not None:
                with _lock:
                    btc_pending = _db.execute(
                        "SELECT * FROM manual_orders WHERE member_id = ? AND "
                        f"course_key IN ({_ph}) AND method = 'bitcoin' "
                        "AND status = 'pending' ORDER BY created_at",
                        (member["id"], *_pending_keys),
                    ).fetchall()
                if btc_pending:
                    o = btc_pending[-1]
                    btc_action = (
                        f'<p>Your Bitcoin order #{o["id"]} is recorded and '
                        f"awaiting payment: send "
                        f"<strong>{esc(o['amount_text'])}</strong> to "
                        f"<code>{esc(CASHAPP_CASHTAG)}</code> inside Cash App "
                        "with your account email in the payment note. Access "
                        "opens when the payment is confirmed.</p>"
                    )
                else:
                    btc_addon_box = (
                        '<label style="font-weight:400">'
                        '<input type="checkbox" name="addon" '
                        'value="phonolium" '
                        'style="width:auto;min-height:0;margin-right:8px">'
                        "Add the Phonolium Package — $5 per person "
                        "(the recorded order shows the exact Bitcoin "
                        "amount for the $20.00 total)</label>"
                        if addon_offer else ""
                    )
                    btc_action = (
                        f'<form method="post" action="{BASE}/bitcoin/order">'
                        f'<input type="hidden" name="course_key" value="{course["key"]}">'
                        f"{btc_addon_box}"
                        f'<button class="secondary" type="submit">Record my '
                        f"Bitcoin order — {btc_amount} BTC</button></form>"
                        '<p class="small">Recording the order reserves '
                        "it — your access opens when the payment is "
                        "confirmed. For instant access, pay by card "
                        "above.</p>"
                    )
            else:
                btc_action = (
                    f'<p><a class="btn secondary" href="{BASE}/">Sign in / '
                    "Create your free account</a></p>"
                    '<p class="small">Your account comes first — the email '
                    "on it is what you put in the Cash App note.</p>"
                )
            btc_section = f"""
<div class="card btc-card"><h2>Or pay with Bitcoin — inside Cash App</h2>
<ol>
<li>In Cash App, send exactly <strong>{btc_amount} BTC</strong>
(the Bitcoin amount for {amount} at the current rate) to
<strong><code>{esc(CASHAPP_CASHTAG)}</code></strong> using Cash App's
Bitcoin send to the cashtag — there is no separate wallet address.</li>
<li>In the Cash App payment note, put
<strong>your account email</strong> — that is how your payment is
matched to your account.</li>
<li>Record your order, then send the payment — your access opens
when the payment is confirmed. Your download then appears on
your Member Desk.</li>
</ol>
{btc_action}
</div>"""
    # Bitcoin Lightning alongside the other manual rails (Taylor,
    # 2026-12-10: "Add lightning"): every Cash App $cashtag carries a
    # Lightning Address — cashtag@cash.app — and bitcoin sent to it
    # over the Lightning Network lands in the same Cash App Bitcoin
    # balance the in-app Bitcoin rail above pays into. Wording only,
    # in the Bitcoin section's style: no order form and no new rail
    # in the order machinery — Lightning is a manual rail, so the
    # payment is held as pending and access opens when the payment is
    # confirmed, the same rule as Cash App and Bitcoin. The amount
    # reuses the Bitcoin section's live CoinGecko quote (one call per
    # render, assigned above under the same guard); if the rate is
    # unreachable the option and the Lightning address stay named
    # with a check-back note rather than a wrong amount.
    lightning_section = ""
    if member is None or course["key"] not in member_access(member["id"]):
        ln_amount = btc_amount
        if ln_amount is None:
            lightning_section = (
                '<div class="card btc-card"><h2>Or pay with Bitcoin '
                '— Lightning</h2>'
                '<p class="small">From Cash App or any Lightning '
                f"wallet, send the Bitcoin amount for {amount} over "
                "the Lightning Network to the Lightning address "
                f"<strong><code>{esc(CASHAPP_LIGHTNING_ADDRESS)}</code>"
                "</strong>. The exact BTC amount is not shown right "
                "now because the Bitcoin rate is unavailable — please "
                "check back shortly. Cash App cash above works as "
                "usual.</p></div>"
            )
        else:
            lightning_section = f"""
<div class="card btc-card"><h2>Or pay with Bitcoin — Lightning</h2>
<ol>
<li>From Cash App or any Lightning wallet, send exactly
<strong>{ln_amount} BTC</strong> (the Bitcoin amount for {amount}
at the current rate) over the Lightning Network to the Lightning
address <strong><code>{esc(CASHAPP_LIGHTNING_ADDRESS)}</code></strong>.
It lands in the same Cash App Bitcoin balance as the Bitcoin
payment above — there is no separate Lightning wallet.</li>
<li>Where your wallet lets you add a note or comment, put
<strong>your account email or your phone number</strong> — that is
how your payment is matched to your account.</li>
<li>Lightning is a manual rail, like Cash App and Bitcoin above:
the payment is held as pending and your access opens when the
payment is confirmed. Your download then appears on your Member
Desk. For instant access, pay by card above — card payment is
live.</li>
</ol>
</div>"""
    # The add-on checkbox card (bundle case): one checkbox the
    # card, ACH, Cash App, and Bitcoin options on this page all
    # read. Its script keeps the .addon-amt amounts in the card
    # and ACH sections in step with the box; the order forms
    # carry it as the addon field the order routes resolve.
    addon_card = ""
    addon_spec = None
    if addon_offer:
        base_amt = f"${course['cents'] / 100:,.2f}"
        total_amt = (
            f"${(course['cents'] + ADDON['addon_cents']) / 100:,.2f}")
        addon_spec = {"alt_product": ADDON["bundle_order_key"]}
        addon_card = f"""
<div class="card"><h2>Add the Phonolium Package — $5</h2>
<label style="font-weight:400"><input id="phonolium-addon" type="checkbox" style="width:auto;min-height:0;margin-right:8px">Add the Phonolium Package — <strong>$5 per person</strong></label>
<p class="small">Check the box and the payment options on this
page cover both products: {base_amt} for the EMS Package plus
$5 for the Phonolium Package — {total_amt} total. The charge is
per person: the add-on is granted to your own account only, the
account that pays. Leave the box unchecked to buy the EMS
Package alone for {base_amt}.</p>
</div>
<script>
(function () {{
  var box = document.getElementById("phonolium-addon");
  if (!box) {{ return; }}
  function sync() {{
    var spans = document.querySelectorAll(".addon-amt");
    for (var i = 0; i < spans.length; i++) {{
      spans[i].textContent = box.checked ? "{total_amt}" : "{base_amt}";
    }}
  }}
  box.addEventListener("change", sync);
}})();
</script>"""
    # The $5 add-on section (owner case): a member who already
    # owns the EMS Package buys Phonolium alone for $5 — its own
    # card/ACH checkout (the ledger's phonoliumaddon product) and
    # a Cash App order the order route resolves to the $5 add-on
    # order. The grant lands on the paying account only.
    addon_section = ""
    if addon_owned_base:
        addon_amount = f"${ADDON['addon_cents'] / 100:,.2f}"
        addon_course = {"key": ADDON["addon_order_key"]}
        with _lock:
            addon_pending = _db.execute(
                "SELECT * FROM manual_orders WHERE member_id = ? AND "
                "course_key = ? AND method = 'cashapp' AND "
                "status = 'pending' ORDER BY created_at",
                (member["id"], ADDON["addon_order_key"]),
            ).fetchall()
        if addon_pending:
            o = addon_pending[-1]
            addon_cashapp = (
                f'<p>Your Cash App add-on order #{o["id"]} is '
                f"recorded and awaiting payment: send "
                f"<strong>{esc(o['amount_text'])}</strong> to "
                f"<code>{esc(CASHAPP_CASHTAG)}</code> in Cash App "
                "with your account email in the payment note. "
                "Your Phonolium access opens when the payment is "
                "confirmed.</p>"
            )
        else:
            addon_cashapp = (
                f'<form method="post" action="{BASE}/cashapp/order">'
                '<input type="hidden" name="course_key" '
                'value="phonolium">'
                f'<button type="submit">Record my Cash App add-on '
                f"order — {addon_amount}</button></form>"
                '<p class="small">Recording the order reserves '
                "it — your access opens when the payment is "
                "confirmed. For instant access, pay by card "
                "above.</p>"
            )
        addon_section = (
            '<div class="card"><h2>Add the Phonolium Package — '
            "$5 per person</h2>"
            "<p>You already own the EMS Package. Add the "
            "Phonolium Package to your account for "
            f"<strong>{addon_amount}</strong> — the charge is "
            "per person, and the add-on is granted to your own "
            "account only, the account that pays.</p></div>"
            + _card_section(addon_course, member, addon_amount)
            + _ach_section(addon_course, member, addon_amount)
            + '<div class="card"><h2>Or add it with Cash App</h2>'
            "<ol>"
            f"<li>In Cash App, send exactly "
            f"<strong>{addon_amount}</strong> to "
            f"<strong><code>{esc(CASHAPP_CASHTAG)}</code></strong>.</li>"
            "<li>In the Cash App payment note, put "
            "<strong>your account email</strong> — that is how "
            "your payment is matched to your account.</li>"
            "<li>Record your order, then send the payment — your "
            "Phonolium access opens when the payment is "
            "confirmed.</li>"
            "</ol>"
            f"{addon_cashapp}</div>"
        )
    ach_section = _ach_section(course, member, amount, addon=addon_spec)
    card_section = _card_section(course, member, amount, addon=addon_spec)
    body = f"""
<h1>Buy — {esc(course["name"])}</h1>
<p class="small">Taylor's Transgender Patient Awareness, LLC · sold only on this site</p>
{msg}
<div class="card"><h2>Price: {esc(price_line(course))}</h2>
<p>One-time payment. The files are released to your member account
only — access unlocks here on this site.</p>
{intro}
{per_person}
</div>
<div class="card"><h2>Card payment is live</h2>
<p><strong>Pay by card right here on this page — it is live and it
is the standing way to pay.</strong> Your card payment is processed
on this site and your access opens the moment it is approved. Cash
App and Bitcoin orders are still recorded, but they open
access only once the payment itself is confirmed — recording an
order alone no longer opens anything.</p>
</div>
{addon_card}
{card_section}
{ach_section}
{addon_section}
<p class="small">How your payment is handled:
<a href="{BASE}/secure-checkout">Secure Checkout</a> ·
<a href="{BASE}/privacy-policy">Privacy Policy</a></p>
<div class="card"><h2>How to buy — Cash App</h2>
<ol>
<li>Create your member account (or sign in) with your email.</li>
<li>In Cash App, send exactly <strong>{amount}</strong> to
<strong><code>{esc(CASHAPP_CASHTAG)}</code></strong>.</li>
<li>In the Cash App payment note, put
<strong>your account email</strong> — that is how your payment is
matched to your account.</li>
<li>Record your order below, then send the payment — your access
opens when the payment is confirmed. Your download then appears
on your Member Desk. For instant access, pay by card above —
card payment is live.</li>
</ol>
{action}
</div>
{btc_section}
{lightning_section}
<p><a class="btn secondary" href="{BASE}/preview">Preview the courses</a>
<a class="btn secondary" href="{BASE}/desk">Member Desk</a></p>
"""
    return body


def buy_page(course, member=None, message="", ok=False):
    """One product's buy page — kept as a wrapper; the store's
    buy surface is now the single all-products page below."""
    if course.get("addon_only"):
        return _addon_pointer_page(course, member, message, ok)
    body = _buy_page_body(course, member, message, ok)
    return PAGE.format(base=BASE, title=f"Buy — {course['short']}", body=body)


def all_buy_page(member=None):
    """THE one buy page (Taylor, 2026-12-18): every product for
    sale, bought on this single page — one section per product,
    each with its full payment options (card, ACH, Cash App,
    Bitcoin, Lightning, and the Phonolium add-on on the EMS
    Package section). The old /buy/<key> URLs redirect here."""
    sections = []
    for c in STOREFRONT_COURSES:
        body = _buy_page_body(c, member)
        sections.append(f'<section id="{c["key"]}">{body}</section>')
    links = "".join(
        f'<li><a href="#{c["key"]}">{esc(c["name"])}</a> — '
        f'{esc(price_line(c))}</li>'
        for c in STOREFRONT_COURSES
    )
    promo = (
        "<p><strong>Rest of 2026: buy any one package and every "
        "package opens automatically</strong> — pay for one product "
        "and all of them are granted to your account.</p>"
        if promo_all_access_active() else ""
    )
    # Bitcoin banner at the top of the one buy page (Taylor,
    # 2026-12-19: "Make Bitcoin more prominent on the buy page"):
    # the Bitcoin rail gets its own highlighted box above the
    # first product section — the cashtag copy-ready on its own
    # line and the account-email-in-the-note instruction, in the
    # same approved wording the sections use. Presentation only:
    # no price, rail, or access logic changes, and each section's
    # Bitcoin block below carries the same highlighted styling.
    banner = f"""
<div class="card btc-card"><h2>Pay with Bitcoin — in Cash App</h2>
<p>You can pay for any product on this page with <strong>Bitcoin
inside Cash App</strong>: each product's section below shows the
exact Bitcoin amount to send to this cashtag, with
<strong>your account email</strong> in the payment note — that is
how your payment is matched to your account.</p>
<p class="btc-cashtag"><code>{esc(CASHAPP_CASHTAG)}</code></p>
<p class="small">Bitcoin is a manual rail, like Cash App: your
access opens when the payment is confirmed. For instant access,
pay by card in the product's section — card payment is live.</p>
</div>
"""
    body = f"""
<h1>Buy — All Products, One Page</h1>
<p class="small">Taylor's Transgender Patient Awareness, LLC · sold only on this site</p>
<div class="card"><h2>Everything for sale is on this page</h2>
<ul>{links}</ul>
<p>Card payment is live on every section below and is the standing
way to pay. The Phonolium Package is the $5 add-on inside the
EMS Package section.</p>
{promo}</div>
{banner}
{"".join(sections)}
"""
    return PAGE.format(base=BASE, title="Buy — All Products", body=body)


def upload_page(member, message="", ok=False):
    msg = f'<p class="msg{" ok" if ok else ""}">{esc(message)}</p>' if message else ""
    options = "".join(
        f'<option value="{c["key"]}">{esc(c["short"])} — {esc(c["name"])}</option>'
        for c in COURSES
    ) + "".join(
        f'<option value="{c["key"]}">{esc(c["short"])} — {esc(c["name"])}</option>'
        for c in COLLECTIONS
    )
    sections = ""
    for c in COURSES:
        files = staged_files(c["key"])
        legacy = os.path.join(CONTENT_DIR, c["file"])
        legacy_note = ""
        if os.path.isfile(legacy):
            legacy_note = (
                f'<tr><td>{esc(c["file"])} (top level)</td>'
                f"<td>{os.path.getsize(legacy):,} bytes</td></tr>"
            )
        if files:
            trs = "".join(
                f"<tr><td>{esc(name)}</td><td>{size:,} bytes</td></tr>"
                for name, size, _mtime in files
            )
        elif not legacy_note:
            trs = '<tr><td colspan="2" class="small">No files staged yet.</td></tr>'
        else:
            trs = ""
        sections += (
            f'<div class="card"><h2>Staged files — {esc(c["short"])}</h2>'
            f"<table><tr><th>File</th><th>Size</th></tr>{trs}{legacy_note}</table></div>"
        )
    for c in COLLECTIONS:
        files = collection_files(c["key"])
        if files:
            trs = "".join(
                f"<tr><td>{esc(name)}</td><td>{size:,} bytes</td></tr>"
                for name, size, _mtime in files
            )
        else:
            trs = '<tr><td colspan="2" class="small">No files staged yet.</td></tr>'
        sections += (
            f'<div class="card"><h2>Staged files — {esc(c["short"])} collection</h2>'
            f"<table><tr><th>File</th><th>Size</th></tr>{trs}</table>"
            '<p class="small">Teach-Back documents unlock with CCCE course '
            "access and are served individually — they are not added to "
            "the course bundle zip.</p></div>"
        )
    with _lock:
        log_rows = _db.execute(
            "SELECT * FROM uploads ORDER BY created_at DESC LIMIT 10"
        ).fetchall()
    log = ""
    if log_rows:
        log = (
            '<div class="card"><h2>Recent uploads</h2><table>'
            "<tr><th>When (UTC)</th><th>Product</th><th>File</th><th>Size</th></tr>"
            + "".join(
                f'<tr><td class="small">{esc(time.strftime("%Y-%m-%d %H:%M", time.gmtime(r["created_at"])))}</td>'
                f'<td>{esc(r["course_key"])}</td><td>{esc(r["filename"])}</td>'
                f'<td>{r["bytes"]:,} bytes</td></tr>'
                for r in log_rows
            )
            + "</table></div>"
        )
    body = f"""
<h1>Course File Upload</h1>
<p class="small">Owner only. Files go to the protected content area on the
server volume — they are never public and never part of the site code.</p>
{msg}
<div class="card"><h2>Upload course content</h2>
<form method="post" action="{BASE}/admin/upload" enctype="multipart/form-data">
<label>Target</label>
<select name="product">{options}</select>
<label>File (max {MAX_UPLOAD_BYTES // (1024 * 1024)} MB)</label>
<input type="file" name="file" required>
<button type="submit">Upload</button></form>
<p class="small">Uploading a file with the same name replaces the staged
copy. Products take a .zip bundle: the bundle for both courses is
CCCE_Course_Files.zip — upload it once under CCCE and once under EMSPR.
The EMS Training Packet takes ems-training-packet.zip under its own
target, and the Apple Air Prototypes take apple-air-prototypes.zip
under theirs. The EMS Package takes ems-package.zip under its own
target, and the Phonolium Package takes phonolium-package.zip
under theirs. The Teach-Back collection takes individual documents
(.zip, .pdf, .md, .txt, .docx).</p></div>
{sections}
{log}
<p><a class="btn secondary" href="{BASE}/desk">Back to Member Desk</a></p>
"""
    return PAGE.format(base=BASE, title="Course File Upload", body=body)


def member_upload_page(member, message="", ok=False):
    msg = f'<p class="msg{" ok" if ok else ""}">{esc(message)}</p>' if message else ""
    rows = member_uploads(member["id"])
    if rows:
        trs = "".join(
            f'<tr><td><a href="{BASE}/upload/download/{r["id"]}">{esc(r["filename"])}</a></td>'
            f'<td>{r["bytes"]:,} bytes</td>'
            f'<td class="small">{esc(time.strftime("%Y-%m-%d %H:%M", time.gmtime(r["created_at"])))} UTC</td></tr>'
            for r in rows
        )
        listing = (
            "<table><tr><th>File</th><th>Size</th><th>Uploaded</th></tr>"
            f"{trs}</table>"
        )
    else:
        listing = '<p class="small">You have not uploaded anything yet.</p>'
    body = f"""
<h1>Upload Documents</h1>
<p class="small">Send training-related documents for your department to
Taylor's Transgender Patient Awareness, LLC. Your uploads go to your
private member inbox on the server — only you and the site owner can
see them, and they are never public.</p>
{msg}
{connection_step_html()}
<div class="card"><h2>Upload a document</h2>
<form method="post" action="{BASE}/upload" enctype="multipart/form-data">
<label>File — PDF, Word (.doc/.docx), Excel (.xls/.xlsx), image
(.png/.jpg), or ZIP; max {MEMBER_UPLOAD_MAX_BYTES // (1024 * 1024)} MB</label>
<input type="file" name="file" required>
<button type="submit">Upload</button></form></div>
<div class="card"><h2>Your uploads</h2>
{listing}</div>
<p><a class="btn secondary" href="{BASE}/desk">Back to Member Desk</a></p>
"""
    return PAGE.format(base=BASE, title="Upload Documents", body=body)


def owner_paylinks_page(member, message="", ok=False):
    """Owner-only GoDaddy Pay Links page (Taylor, 2026-11-15: "Use
    GoDaddy Pay Links for cards"). The owner pastes each product's
    Pay Link; the links live in the settings table and each buy
    page renders its card section around the link it has — no
    link, no section. Saving a blank box clears that product's
    link. Links are shown back in full: they are public payment
    URLs, not secrets."""
    msg = f'<p class="msg{" ok" if ok else ""}">{esc(message)}</p>' if message else ""
    states = ""
    for c in COURSES:
        v = godaddy_link(c["key"])
        states += (
            f'<p class="small">{esc(c["short"])} '
            f"({esc(price_line(c))}): "
            f'{"<strong>SET</strong> — " + esc(v) if v else "Not set"}'
            "</p>"
        )
    body = f"""
<h1>GoDaddy Pay Links — Cards</h1>
<p class="small">Owner only. Paste each product's GoDaddy Pay Link
and that product's buy page offers Pay by card right away — nothing
else to deploy. Buyers pay on GoDaddy's page and record the order
on the buy page; access opens when you confirm the payment on the
Member Desk. (The standing way to pay is the on-site card payment
— it is live and opens access at approval.)</p>
{msg}
<div class="card"><h2>Status</h2>
{states}</div>
<div class="card"><h2>Save the links</h2>
<form method="post" action="{BASE}/owner/paylinks">
<label>CCCE Course pay link — $15 every two years, per provider</label>
<p class="small">GoDaddy app → Payments → Pay Links. Leave the box blank to take the card button off this product.</p>
<input type="url" name="godaddy_link_ccce" autocomplete="off" autocapitalize="none" spellcheck="false" placeholder="https://…">
<label>EMSPR Protocols pay link — $6,000 every year</label>
<p class="small">The link's amount should be $6,000. Leave the box blank to take the card button off this product.</p>
<input type="url" name="godaddy_link_emspr" autocomplete="off" autocapitalize="none" spellcheck="false" placeholder="https://…">
<label>EMS Training Packet pay link — $15 one-time purchase</label>
<p class="small">The link's amount should be $15. Leave the box blank to take the card button off this product.</p>
<input type="url" name="godaddy_link_packet" autocomplete="off" autocapitalize="none" spellcheck="false" placeholder="https://…">
<label>Apple Air Prototypes pay link — $15 one-time purchase</label>
<p class="small">The link's amount should be $15. Leave the box blank to take the card button off this product.</p>
<input type="url" name="godaddy_link_prototypes" autocomplete="off" autocapitalize="none" spellcheck="false" placeholder="https://…">
<label>EMS Package pay link — $15 one-time purchase</label>
<p class="small">The link's amount should be $15. Leave the box blank to take the card button off this product.</p>
<input type="url" name="godaddy_link_emspackage" autocomplete="off" autocapitalize="none" spellcheck="false" placeholder="https://…">
<label>Phonolium Package pay link — no longer used</label>
<p class="small">Phonolium is a $5 add-on to the EMS Package now (Taylor, 2026-12-11) and is not sold through a Pay Link. Leave this box blank.</p>
<input type="url" name="godaddy_link_phonolium" autocomplete="off" autocapitalize="none" spellcheck="false" placeholder="https://…">
<button type="submit">Save pay links</button></form>
<p class="small">Pay Links are one-time payments: the cadence
price is paid per period and does not auto-renew.</p></div>
<p><a class="btn secondary" href="{BASE}/desk">Back to Member Desk</a></p>
"""
    return PAGE.format(base=BASE, title="GoDaddy Pay Links — Owner", body=body)


def approvals_page(member):
    """Owner-only approvals record (/members/approvals).

    Taylor, 2026-11-30: "Create approval location" — a record
    of processed purchases. Taylor, 2026-12-01 (payment
    enforcement): the on-site card payment is live and the
    standing way to pay; card/ACH charges grant access at
    approval through the ledger pipeline. Manual-rail orders
    (Cash App / Bitcoin / GoDaddy) no longer grant at recording:
    they sit as pending, awaiting payment, until the owner
    confirms receipt on the Member Desk ("Confirm receipt —
    unlock"), and only confirmed manual orders appear in this
    record. Pending manual orders are listed on the Member Desk.

    Two sources, merged newest first: this service's processed
    manual_orders, and the payment ledger's sales feed for
    card/ACH charges (the same feed the sales tracker reads).
    If the feed is configured but unreachable, the manual record
    still renders with a plain note — a review page must not go
    blank because one source is down (the CSV export, a records
    artifact, keeps its fail-closed rule; this page is not one).
    """
    names = {c["key"]: c["name"] for c in COURSES}
    names.update(ORDER_KEY_NAMES)
    rail_labels = {
        "cashapp": "Cash App",
        "bitcoin": "Bitcoin (inside Cash App)",
        "godaddy": "GoDaddy Pay Link",
        "card": "Card — Authorize.net",
        "ach": "ACH — Authorize.net",
    }
    entries = []  # (epoch, when_text, buyer, product, rail, amount, processed)
    for o in processed_manual_orders():
        when = time.strftime(
            "%Y-%m-%d %H:%M", time.gmtime(o["created_at"])) + " UTC"
        buyer = f'{esc(o["member_name"])} ({esc(o["member_email"])})'
        if o["member_phone"]:
            buyer += f'<br><span class="small">{esc(o["member_phone"])}</span>'
        if o["confirmed_by"] == AUTO_PROCESSED_BY:
            processed = "Auto-processed"
        elif o["confirmed_at"]:
            processed = (
                "Confirmed by owner "
                + time.strftime("%Y-%m-%d %H:%M",
                                time.gmtime(o["confirmed_at"])) + " UTC"
            )
        else:
            processed = "Processed"
        entries.append((
            o["created_at"], when, buyer,
            esc(names.get(o["course_key"], o["course_key"])),
            rail_labels.get(o["method"], esc(o["method"])),
            esc(o["amount_text"]), processed,
        ))
    feed_note = ""
    try:
        feed = ledger_sales()
    except Exception:
        feed = []
        feed_note = (
            '<p class="msg">The card/ACH record could not be loaded '
            "from the payment ledger just now — the manual-rail "
            "record below is complete; the card/ACH record will "
            "reappear when the ledger feed answers.</p>"
        )
    for s in feed:
        created = s.get("created_at") or ""
        epoch = 0
        try:
            import datetime as _dt
            epoch = int(_dt.datetime.fromisoformat(
                created.replace("Z", "+00:00")).timestamp())
        except Exception:
            epoch = 0
        when = (
            time.strftime("%Y-%m-%d %H:%M", time.gmtime(epoch)) + " UTC"
            if epoch else esc(created)
        )
        amount_minor = s.get("amount_minor") or 0
        entries.append((
            epoch, when, esc(s.get("buyer_email") or "—"),
            esc(names.get(s.get("product_key", ""), s.get("product_key") or "—")),
            rail_labels.get(s.get("rail", ""), esc(s.get("rail") or "—")),
            f"${amount_minor / 100:,.2f}",
            f'Auto-processed · {esc(s.get("status") or "")}',
        ))
    entries.sort(key=lambda e: e[0], reverse=True)
    entries = entries[:100]
    if entries:
        trs = "".join(
            f"<tr><td>{when}</td><td>{buyer}</td><td>{product}</td>"
            f"<td>{rail}</td><td>{amount}</td><td>{processed}</td></tr>"
            for _epoch, when, buyer, product, rail, amount, processed
            in entries
        )
        table = (
            "<table><tr><th>Placed (UTC)</th><th>Buyer</th>"
            "<th>Product</th><th>Rail</th><th>Amount</th>"
            f"<th>Processing</th></tr>{trs}</table>"
        )
    else:
        table = (
            '<p class="small">Nothing has been processed yet — '
            "purchases will appear here as they are placed.</p>"
        )
    pending = pending_manual_order_count()
    pending_note = ""
    if pending:
        pending_note = (
            f'<p class="msg">{pending} manual order(s) are recorded '
            "and awaiting payment. They grant nothing until you "
            "confirm receipt — use &lsquo;Confirm receipt — "
            "unlock&rsquo; on the Member Desk.</p>"
        )
    body = f"""
<h1>Approvals — processed purchases</h1>
<p class="small">Owner only. Card payment is live and is the
standing way to pay: card and ACH charges grant access as soon
as they are approved. Cash App / Bitcoin / GoDaddy orders grant
access only when the payment is confirmed (Member Desk —
Confirm receipt). This page is the record of what was
processed, newest first.</p>
{feed_note}
{pending_note}
<div class="card"><h2>Processed orders &amp; purchases</h2>
{table}</div>
<div class="card"><h2>Access management</h2>
<p class="small">To grant or revoke a member's product access
by hand, use the roster on the Member Desk.</p>
<a class="btn secondary" href="{BASE}/desk">Open the Member Desk</a></div>
<p><a class="btn secondary" href="{BASE}/desk/sales.csv">Download the full sales tracker (CSV)</a></p>
"""
    return PAGE.format(
        base=BASE, title="Approvals — Processed Purchases", body=body)


def bitcoin_approvals_page(member):
    """Owner-only Bitcoin approvals page (/members/bitcoin-approvals).

    Taylor, 2026-12-31: "We need to set up the approval page of
    bitcoin received, we bunched it into one" — Bitcoin receipts
    get their own approval page instead of sitting bunched into
    the Member Desk's combined pending-orders table. Every
    pending Bitcoin order (inside Cash App and Lightning) is
    listed here in one place with the same "Confirm receipt —
    unlock" action the desk uses (POST /manual/confirm, which
    returns here), and the confirmed Bitcoin orders are listed
    below as the received record. The standing rules are
    unchanged: a Bitcoin order grants nothing while pending;
    an exact-match receipt auto-confirms through the payment
    watch; this page is the owner's own confirm route. The
    desk's combined table keeps the other rails.
    """
    names = {c["key"]: c["name"] for c in COURSES}
    names.update(ORDER_KEY_NAMES)
    with _lock:
        pend = _db.execute(
            "SELECT o.*, m.name AS member_name, m.email AS member_email, "
            "m.phone_number AS member_phone FROM manual_orders o "
            "JOIN members m ON m.id = o.member_id "
            "WHERE o.method = 'bitcoin' AND o.status = 'pending' "
            "ORDER BY o.created_at"
        ).fetchall()
        done = _db.execute(
            "SELECT o.*, m.name AS member_name, m.email AS member_email, "
            "m.phone_number AS member_phone FROM manual_orders o "
            "JOIN members m ON m.id = o.member_id "
            "WHERE o.method = 'bitcoin' AND o.status = 'confirmed' "
            "ORDER BY o.confirmed_at DESC LIMIT 50"
        ).fetchall()

    def buyer_cell(o):
        cell = f'{esc(o["member_name"])} ({esc(o["member_email"])})'
        if o["member_phone"]:
            cell += f'<br><span class="small">{esc(o["member_phone"])}</span>'
        return cell

    if pend:
        rows = ""
        for o in pend:
            when = time.strftime(
                "%Y-%m-%d %H:%M", time.gmtime(o["created_at"])) + " UTC"
            rows += (
                f'<tr><td>#{o["id"]}</td><td>{buyer_cell(o)}</td>'
                f'<td>{esc(names.get(o["course_key"], o["course_key"]))}</td>'
                f'<td>{esc(o["amount_text"])}</td><td>{when}</td>'
                f'<td><form class="inline" method="post" action="{BASE}/manual/confirm">'
                f'<input type="hidden" name="order_id" value="{o["id"]}">'
                '<input type="hidden" name="return" value="bitcoin">'
                '<button type="submit">Confirm receipt — unlock</button>'
                "</form></td></tr>"
            )
        pending_block = (
            "<table><tr><th>#</th><th>Member</th><th>Product</th>"
            "<th>Amount</th><th>Recorded</th><th></th></tr>"
            f"{rows}</table>"
        )
    else:
        pending_block = (
            '<p class="small">No Bitcoin orders are waiting for '
            "approval right now.</p>"
        )
    if done:
        rows = ""
        for o in done:
            when = "—"
            if o["confirmed_at"]:
                when = time.strftime(
                    "%Y-%m-%d %H:%M",
                    time.gmtime(o["confirmed_at"])) + " UTC"
            by = esc(o["confirmed_by"] or "—")
            rows += (
                f'<tr><td>#{o["id"]}</td><td>{buyer_cell(o)}</td>'
                f'<td>{esc(names.get(o["course_key"], o["course_key"]))}</td>'
                f'<td>{esc(o["amount_text"])}</td><td>{when}</td>'
                f"<td>{by}</td></tr>"
            )
        done_block = (
            "<table><tr><th>#</th><th>Member</th><th>Product</th>"
            "<th>Amount</th><th>Confirmed</th><th>By</th></tr>"
            f"{rows}</table>"
        )
    else:
        done_block = (
            '<p class="small">No Bitcoin orders have been '
            "confirmed yet.</p>"
        )
    body = f"""
<h1>Bitcoin approvals — payments received</h1>
<p class="small">Owner only. Every Bitcoin order — paid inside
Cash App to <code>{esc(CASHAPP_CASHTAG)}</code>, or sent to the
Lightning address — waits here in one place until its payment
is confirmed. Confirming receipt unlocks the buyer's access;
nothing is granted while an order sits pending. A receipt that
matches exactly (amount plus the buyer's email or phone)
confirms itself through the payment watch; this page is your
own approval route for the rest.</p>
<div class="card"><h2>Awaiting approval — Bitcoin received</h2>
{pending_block}</div>
<div class="card"><h2>Confirmed — Bitcoin received</h2>
{done_block}</div>
<div class="card"><h2>All rails</h2>
<p class="small">Cash App and GoDaddy orders still confirm from
the combined pending table on the Member Desk, and every
processed purchase lands in the approvals record.</p>
<a class="btn secondary" href="{BASE}/desk">Open the Member Desk</a>
<a class="btn secondary" href="{BASE}/approvals">Open the approvals record</a></div>
"""
    return PAGE.format(
        base=BASE, title="Bitcoin Approvals — Payments Received", body=body)


# Owner desk: grant / revoke and manual-confirm without a page reset
# (Taylor, 2026-12-12: "Fix members page to not rest once I hit
# grant"). The roster and pending-order forms normally POST and the
# route redirects back to /desk, reloading the whole page and losing
# the owner's place in the long roster. This script submits those two
# form kinds in the background and updates the page in place: a Grant
# button flips to Revoke (and back), and a confirmed manual order's
# row is removed. Any failure falls back to the normal form submit,
# so the plain POST + redirect path stays the safety net.
DESK_GRANT_SCRIPT = """
<script>
(function () {
  function flip(form) {
    var input = form.querySelector('input[name="action"]');
    var btn = form.querySelector('button');
    if (!input || !btn) return;
    var now = input.value === 'grant' ? 'revoke' : 'grant';
    input.value = now;
    btn.textContent = btn.textContent.replace(
      /^(Grant|Revoke)/, now === 'grant' ? 'Grant' : 'Revoke');
  }
  document.addEventListener('submit', function (ev) {
    var form = ev.target;
    if (!form.action) return;
    var isAccess = form.action.slice(-7) === '/access';
    var isConfirm = form.action.slice(-15) === '/manual/confirm';
    if (!isAccess && !isConfirm) return;
    ev.preventDefault();
    var btn = form.querySelector('button');
    if (btn) btn.disabled = true;
    fetch(form.action, {
      method: 'POST',
      body: new FormData(form),
      credentials: 'same-origin'
    }).then(function (resp) {
      if (!resp.ok) throw new Error('bad status');
      if (isAccess) {
        flip(form);
      } else {
        var row = form.closest('tr');
        var table = row ? row.closest('table') : null;
        if (row) row.remove();
        if (table && !table.querySelector('form[action$="/manual/confirm"]')) {
          var tr = document.createElement('tr');
          tr.innerHTML = '<td colspan="6" class="small">'
            + 'No pending manual-payment orders.</td>';
          table.appendChild(tr);
        }
      }
    }).catch(function () {
      form.submit();
    }).finally(function () {
      if (btn) btn.disabled = false;
    });
  });
})();
</script>
"""


def desk_page(member, message="", ok=False):
    is_owner = member["email"].lower() == OWNER_EMAIL
    granted = member_access(member["id"])
    msg = f'<p class="msg{" ok" if ok else ""}">{esc(message)}</p>' if message else ""
    with _lock:
        my_pending = _db.execute(
            "SELECT * FROM manual_orders WHERE member_id = ? AND status = 'pending' "
            "ORDER BY created_at",
            (member["id"],),
        ).fetchall()
    pending_by_course = {}
    for o in my_pending:
        pending_by_course.setdefault(o["course_key"], []).append(o)

    rows = ""
    for c in COURSES:
        if c["key"] in granted:
            if content_available(c):
                status = (
                    f'<strong>Access granted.</strong><br>'
                    f'<a class="btn" href="{BASE}/content/{c["key"]}">'
                    f'Download full course contents</a>'
                )
            else:
                status = (
                    "<strong>Access granted</strong> — your access is saved. "
                    "The course files are being added to the site; they "
                    "will appear here to download once added."
                )
        else:
            parts = []
            # Pending add-on orders belong to these cards too:
            # a bundle order shows on the EMS Package card, a $5
            # add-on order on the Phonolium card (Taylor,
            # 2026-12-11).
            _card_keys = [c["key"]]
            if c["key"] == ADDON["base_key"]:
                _card_keys.append(ADDON["bundle_order_key"])
            if c.get("addon_only"):
                _card_keys.append(ADDON["addon_order_key"])
            _card_orders = [
                o for k in _card_keys
                for o in pending_by_course.get(k, [])]
            for o in _card_orders:
                if o["method"] == "bitcoin":
                    parts.append(
                        f'<p class="small">Bitcoin order #{o["id"]} pending: send '
                        f'<strong>{esc(o["amount_text"])}</strong> to '
                        f'<code>{esc(CASHAPP_CASHTAG)}</code> inside Cash App — '
                        "put your account email in the payment note so it can "
                        "be matched.<br>Access opens when the payment is "
                        "confirmed.</p>"
                    )
                elif o["method"] == "godaddy":
                    parts.append(
                        f'<p class="small">Card order #{o["id"]} pending '
                        "(GoDaddy Pay Link): pay "
                        f'<strong>{esc(o["amount_text"])}</strong> through '
                        "the Pay by card button on the buy page if you "
                        "have not paid yet.<br>Access opens when the "
                        "payment is confirmed.</p>"
                    )
                else:
                    parts.append(
                        f'<p class="small">Cash App order #{o["id"]} pending: send '
                        f'<strong>{esc(o["amount_text"])}</strong> to '
                        f'<code>{esc(CASHAPP_CASHTAG)}</code> in Cash App — put '
                        "your account email in the payment note so it can be "
                        "matched.<br>Access opens when the payment is "
                        "confirmed.</p>"
                    )
            if c.get("addon_only"):
                # Add-on only (phonolium, 2026-12-11): no order
                # form starts here — it is bought as a $5 add-on
                # from the EMS Package buy page. A pending add-on
                # order recorded there still shows above; it
                # grants at confirmed payment like any other
                # manual order.
                parts.append(
                    '<p class="small">This package is sold as a '
                    "<strong>$5 add-on</strong> to the EMS Package "
                    "— $5 per person, granted to the paying "
                    "account only. Add it from the "
                    f'<a href="{BASE}/buy/{ADDON["base_key"]}">EMS '
                    "Package buy page</a>.</p>"
                )
                rows += (
                    f'<div class="card"><strong>{esc(c["name"])}</strong><br>'
                    '<span class="small">$5 add-on to the EMS '
                    "Package — one-time purchase</span><br>"
                    f'{"".join(parts)}</div>'
                )
                continue
            if not course_for_sale(c):
                # Retired from this storefront (prototypes,
                # 2026-11-30): no new order starts here — the
                # product is sold on its own microsite now. A
                # pending order recorded before the move still
                # shows above; it is an existing obligation, not a
                # new purchase, and it grants at confirmed payment
                # like any other manual order.
                parts.append(
                    '<p class="small">This product is no longer sold '
                    "on this site — it has its own site now: "
                    f'<a href="{PROTOTYPES_MICROSITE_URL}">'
                    "prototypes.911transedu.net</a>.</p>"
                )
                rows += (
                    f'<div class="card"><strong>{esc(c["name"])}</strong><br>'
                    f'<span class="small">{esc(price_line(c))}</span><br>'
                    f'{"".join(parts)}</div>'
                )
                continue
            # Cash App presented with the full instructions inline:
            # exact amount, cashtag, account email in the note.
            # Payment enforcement (Taylor, 2026-12-01): recording
            # reserves the order; access opens at confirmed payment.
            # The standing way to pay is the on-site card payment on
            # the buy page — live, opens access at approval.
            amount = f"${c['cents'] / 100:,.2f}"
            parts.append(
                '<p><strong>Buy with Cash App:</strong> send '
                f"<strong>{amount}</strong> to "
                f"<code>{esc(CASHAPP_CASHTAG)}</code> in Cash App and put "
                "your account email in the payment note, then record "
                "your order:</p>"
                f'<form class="inline" method="post" action="{BASE}/cashapp/order">'
                f'<input type="hidden" name="course_key" value="{c["key"]}">'
                f'<button type="submit">Pay with Cash App — {amount}</button></form>'
                '<p class="small">Access opens when your payment is '
                "confirmed. For instant access, pay by card on the "
                "buy page — card payment is live.</p>"
            )
            # Bitcoin alongside Cash App (Taylor, 2026-11-12): sent
            # inside Cash App to the cashtag; the order records the
            # live-quoted BTC amount, exactly like a Cash App order.
            parts.append(
                '<p><strong>Buy with Bitcoin:</strong> send the Bitcoin '
                "amount quoted on the course buy page to "
                f"<code>{esc(CASHAPP_CASHTAG)}</code> inside Cash App "
                "and put your account email in the payment note, then "
                "record your order:</p>"
                f'<form class="inline" method="post" action="{BASE}/bitcoin/order">'
                f'<input type="hidden" name="course_key" value="{c["key"]}">'
                f'<button class="secondary" type="submit">Pay with Bitcoin</button></form> '
                '<p class="small">Access opens when your payment is '
                "confirmed.</p>"
            )
            # The desk offers the manual rails (Cash App, Bitcoin,
            # and a recorded GoDaddy Pay Link order when a link is
            # set). Recurring card/wallet/bank subscriptions live on
            # (No subscription rail at present.)
            status = manual = "".join(parts)
        rows += (
            f'<div class="card"><strong>{esc(c["name"])}</strong><br>'
            f'<span class="small">{esc(price_line(c))}</span><br>{status}</div>'
        )

    roster = ""
    if is_owner:
        with _lock:
            all_members = _db.execute(
                "SELECT * FROM members ORDER BY created_at"
            ).fetchall()
            pend = _db.execute(
                "SELECT o.*, m.name, m.email FROM manual_orders o "
                "JOIN members m ON m.id = o.member_id "
                "WHERE o.status = 'pending' ORDER BY o.created_at"
            ).fetchall()
            blocks_pending = _db.execute(
                "SELECT COUNT(*) AS n FROM block_submissions "
                "WHERE status = 'pending'"
            ).fetchone()["n"]
        trs = ""
        for m in all_members:
            m_access = member_access(m["id"])
            cells = ""
            for c in COURSES:
                if c["key"] in m_access:
                    action, label = "revoke", "Revoke"
                else:
                    action, label = "grant", "Grant"
                cells += (
                    f'<td><form class="inline" method="post" action="{BASE}/access">'
                    f'<input type="hidden" name="member_id" value="{m["id"]}">'
                    f'<input type="hidden" name="course_key" value="{c["key"]}">'
                    f'<input type="hidden" name="action" value="{action}">'
                    f'<button type="submit">{label} {esc(c["short"])}</button></form></td>'
                )
            trs += (
                f'<tr><td>{esc(m["name"])}</td><td>{esc(m["email"])}</td>'
                f'<td>{esc(m["phone_number"] or "")}</td>{cells}</tr>'
            )
        btc_rows = ""
        for o in pend:
            btc_rows += (
                f'<tr><td>#{o["id"]}</td><td>{esc(o["name"])} ({esc(o["email"])})</td>'
                f'<td>{esc(o["course_key"])}</td><td>{esc(o["method"])}</td>'
                f'<td>{esc(o["amount_text"])}</td>'
                f'<td><form class="inline" method="post" action="{BASE}/manual/confirm">'
                f'<input type="hidden" name="order_id" value="{o["id"]}">'
                f'<button type="submit">Confirm receipt — unlock</button></form></td></tr>'
            )
        if not btc_rows:
            btc_rows = '<tr><td colspan="6" class="small">No pending manual-payment orders.</td></tr>'
        up_rows = all_member_uploads()
        if up_rows:
            grouped = {}
            for r in up_rows:
                grouped.setdefault((r["member_name"], r["member_email"]), []).append(r)
            up_sections = ""
            for (mname, memail), items in grouped.items():
                item_rows = "".join(
                    f'<tr><td class="small">{esc(time.strftime("%Y-%m-%d %H:%M", time.gmtime(r["created_at"])))} UTC</td>'
                    f'<td><a href="{BASE}/upload/download/{r["id"]}">{esc(r["filename"])}</a></td>'
                    f'<td>{r["bytes"]:,} bytes</td></tr>'
                    for r in items
                )
                up_sections += (
                    f'<p><strong>{esc(mname)}</strong> '
                    f'<span class="small">{esc(memail)}</span></p>'
                    "<table><tr><th>When (UTC)</th><th>File</th><th>Size</th></tr>"
                    f"{item_rows}</table>"
                )
        else:
            up_sections = '<p class="small">No member uploads received yet.</p>'
        pw_options = "".join(
            f'<option value="{m["id"]}">{esc(m["name"])} — '
            f'{esc(m["email"])}</option>'
            for m in all_members
        )
        roster_heads = "".join(
            f"<th>{esc(c['short'])}</th>" for c in COURSES
        )
        roster = f"""
<div class="card"><h2>Owner roster — grant / revoke course access</h2>
<table><tr><th>Member</th><th>Email</th><th>Phone</th>{roster_heads}</tr>{trs}</table>
<p class="small">Only the owner account sees this roster.</p></div>
<div class="card"><h2>Owner — set a member's password</h2>
<p class="small">For a member who cannot sign in — for example a
buyer whose account was created for them and who has replied
asking for a password. Choose the member, type the new password
twice, and set it. Passwords need 8+ characters, the same rule
as sign-up. The password is stored only as a hash and is never
shown again; setting it signs that member out everywhere.</p>
<form method="post" action="{BASE}/owner/set-password">
<label>Member</label>
<select name="member_id" required>{pw_options}</select>
<label>New password</label>
<input type="password" name="new_password" minlength="8" required autocomplete="new-password">
<label>Type it again</label>
<input type="password" name="confirm_password" minlength="8" required autocomplete="new-password">
<button type="submit">Set password</button></form></div>
<div class="card"><h2>Owner — set a member's phone number</h2>
<p class="small">The member's Website Phone number: it is shown to
members who can ring them on the Website Phone page and recorded
in the call obligation log. Choose the member and type the
number; leave the number blank and save to clear it. Members can
also set their own number on the Website Phone page.</p>
<form method="post" action="{BASE}/owner/set-phone">
<label>Member</label>
<select name="member_id" required>{pw_options}</select>
<label>Phone number</label>
<input type="tel" name="phone_number" autocomplete="tel">
<button type="submit">Set phone number</button></form></div>
<div class="card"><h2>Approvals — processed purchases</h2>
<p class="small">Card and ACH purchases process at approval.
Manual orders appear here once you confirm their payment. This
is the record of what was processed: manual orders, card
charges, and ACH purchases, newest first.</p>
<a class="btn secondary" href="{BASE}/approvals">Open the approvals record</a></div>
<div class="card"><h2>Pending manual-payment orders (Bitcoin / Cash App)</h2>
<table><tr><th>#</th><th>Member</th><th>Product</th><th>Method</th><th>Amount</th><th></th></tr>{btc_rows}</table>
<p class="small">Bitcoin receipts have their own approval page:
<a href="{BASE}/bitcoin-approvals">Bitcoin approvals — payments received</a></p></div>
<div class="card"><h2>Course files</h2>
<p class="small">Stage or replace the protected course bundles.</p>
<a class="btn secondary" href="{BASE}/admin/upload">Open the upload page</a></div>
<div class="card"><h2>GoDaddy Pay Links</h2>
<p class="small">Card payments through GoDaddy Pay Links: save or clear
the link for each product. Buy pages show the Pay by card button for
each link that is set.</p>
<a class="btn secondary" href="{BASE}/owner/paylinks">Open the Pay Links page</a></div>
<div class="card"><h2>Sales tracker (CSV)</h2>
<p class="small">Every recorded order and sale across all rails —
Cash App, GoDaddy Pay Link card orders, Bitcoin, and the payment
ledger's Authorize.net card/ACH charges — as one CSV, newest
first, with each buyer's grant state.</p>
<a class="btn secondary" href="{BASE}/desk/sales.csv">Download sales.csv</a></div>
<div class="card"><h2>Flex Blocks approval queue</h2>
<p class="small">Community blocks other drivers submitted:
{blocks_pending} waiting. Nothing appears on the Blocks page
until you approve it.</p>
<a class="btn secondary" href="{BASE}/blocks/admin">Open the approval queue</a></div>
<div class="card"><h2>Member uploads received</h2>
<p class="small">Documents members sent from the upload page, grouped by
member. Only you can see other members' uploads.</p>
{up_sections}</div>
"""
        roster += DESK_GRANT_SCRIPT

    # Teach-Back collection card: unlocks with CCCE access (see the
    # COLLECTIONS design decision near the top of this file).
    if has_content_access(member["id"], "teachback"):
        teachback = (
            '<div class="card"><strong>Teach-Back Collection</strong><br>'
            '<span class="small">Included with your CCCE course access.</span><br>'
            f'<a class="btn" href="{BASE}/content/teachback">'
            "Browse teach-back documents</a></div>"
        )
    else:
        teachback = (
            '<div class="card"><strong>Teach-Back Collection</strong><br>'
            '<span class="small">Unlocks with the CCCE course.</span></div>'
        )

    body = f"""
<h1>Member Desk</h1>
{msg}
<div class="card"><strong>{esc(member["name"])}</strong><br>
<span class="small">{esc(member["email"])}</span>
<form class="inline" method="post" action="{BASE}/signout" style="float:right">
<button class="secondary" type="submit">Sign out</button></form></div>
<div class="card"><h2>How access works</h2>
<p>Course access is <strong>$15 per person</strong>.</p>
<p>Access follows payment. Your account gets access — it becomes
<strong>entitled</strong> — when:</p>
<ul>
<li>your on-site card or bank account (ACH) payment is approved —
card payment is live and is the standing way to pay, or</li>
<li>your Cash App or Bitcoin payment is
confirmed: record the order, send the payment with your account
email in the note, and access opens when the payment is
confirmed — recording alone opens nothing, or</li>
<li>the owner grants your account access from the roster (for example,
teach-back access for departments, or past buyers honored).</li>
</ul>
<p>Until then, you can log in and use the site, but course downloads
stay locked.</p></div>
<h2>Your courses</h2>
{rows}
{teachback}
<div class="card"><strong>Upload documents</strong><br>
<span class="small">Send training-related documents for your
department.</span><br>
<a class="btn" href="{BASE}/upload">Open the upload page</a></div>
<div class="card"><strong>Member &amp; Server Apps</strong><br>
<span class="small">Every live server and phone app in one place,
with a live check from your device.</span><br>
<a class="btn" href="{BASE}/apps">Open the apps hub</a></div>
{roster}
<div class="card"><h2>Delete account</h2>
<form method="post" action="{BASE}/delete-account">
<label>Password (required to delete your own account)</label>
<input type="password" name="password" required>
<button class="secondary" type="submit">Delete my account</button></form></div>
"""
    return PAGE.format(base=BASE, title="Member Desk", body=body)


def _community_blocks_html():
    """The 'From other drivers' section of the Blocks page — only
    submissions Taylor has approved are rendered (2026-11-22:
    anyone may submit, Taylor approves each one first). All
    submitter text is escaped at render."""
    try:
        rows = block_submissions("approved")
    except Exception:
        rows = []
    if not rows:
        return (
            '<section class="card"><h2>From other drivers</h2>'
            "<p>No community blocks yet. "
            f'<a href="{BASE}/blocks/submit">Put your blocks out</a>'
            " — anyone can submit a block; it posts at once when "
            "it meets the posted criteria, and Taylor approves "
            "the rest by hand.</p></section>"
        )
    out = [
        '<section class="card"><h2>From other drivers</h2>'
        "<p>Blocks other drivers put out — posted under the "
        "auto-approval criteria, or approved by Taylor. "
        f'<a href="{BASE}/blocks/submit">Put your blocks out</a></p>'
    ]
    for r in rows:
        out.append(
            '<div class="block"><h3>'
            + esc(r["block_date"]) + " — " + esc(r["station"])
            + '</h3><p class="meta">'
            + esc(r["start_time"]) + "–" + esc(r["end_time"])
            + " · <strong>" + esc(r["pay"]) + "</strong>"
            + " · posted by " + esc(r["name"]) + "</p>"
        )
        if (r["notes"] or "").strip():
            out.append('<p class="meta">' + esc(r["notes"]) + "</p>")
        out.append("</div>")
    out.append("</section>")
    return "".join(out)


def blocks_submit_page(message="", ok=False):
    """Public submission form for community Flex blocks
    (2026-11-22). Anyone may submit; an entry that meets every
    posted auto-approval criterion posts at once, and any other
    lands as 'pending' in the owner's queue."""
    msg = f'<p class="msg{" ok" if ok else ""}">{esc(message)}</p>' if message else ""
    criteria = "".join(
        f"<li>{esc(c)}</li>" for c in BLOCK_AUTO_CRITERIA
    )
    body = f"""
<h1>Put your blocks out</h1>
<p class="small">Driving Flex? Add your block — station, times,
pay, and any timeline notes. A block that meets every criterion
below posts to the Blocks page at once; anything else waits for
Taylor's personal approval — it is never auto-rejected.</p>
{msg}
<div class="card"><h2>Auto-approval criteria</h2>
<ul>{criteria}</ul></div>
<div class="card"><h2>Your block</h2>
<form method="post" action="{BASE}/blocks/submit">
<label>Your name (shown with the block)</label>
<input type="text" name="name" maxlength="60" required autocomplete="off">
<label>Station (for example DPD2, VOR3, Salem)</label>
<input type="text" name="station" maxlength="60" required autocomplete="off">
<label>Block date</label>
<input type="date" name="block_date" required>
<label>Start time</label>
<input type="time" name="start_time">
<label>End time</label>
<input type="time" name="end_time">
<label>Pay (for example $85.00)</label>
<input type="text" name="pay" maxlength="20" required autocomplete="off" placeholder="$85.00">
<label>Timeline / notes (optional)</label>
<textarea name="notes" maxlength="1000" rows="4" style="width:100%;box-sizing:border-box;padding:9px 12px;border:1px solid var(--line);border-radius:var(--radius-sm);background:var(--surface);color:var(--text);font:inherit"></textarea>
<button type="submit">Post my block</button></form>
<p class="small">Meets every criterion above: your block posts
at once. Misses one: it waits in Taylor's approval queue.</p></div>
<p><a class="btn secondary" href="{BASE}/blocks">Back to Flex Blocks</a></p>
"""
    return PAGE.format(base=BASE, title="Put your blocks out — Flex Blocks", body=body)


def _submission_row(r, actions):
    when = time.strftime("%b %d, %Y %H%M", time.localtime(r["created_at"]))
    notes = esc(r["notes"]) if (r["notes"] or "").strip() else "—"
    btns = ""
    for action, label in actions:
        btns += (
            f'<form class="inline" method="post" action="{BASE}/blocks/admin">'
            f'<input type="hidden" name="id" value="{r["id"]}">'
            f'<input type="hidden" name="action" value="{action}">'
            f'<button type="submit">{label}</button></form> '
        )
    return (
        f"<tr><td>{esc(r['block_date'])}<br><span class=\"small\">sent {when}</span></td>"
        f"<td>{esc(r['station'])}<br><span class=\"small\">{esc(r['start_time'])}–{esc(r['end_time'])}</span></td>"
        f"<td>{esc(r['pay'])}<br><span class=\"small\">by {esc(r['name'])}</span></td>"
        f"<td>{notes}</td><td>{btns}</td></tr>"
    )


def blocks_admin_page(member, message="", ok=False):
    """Owner-only approval queue for community Flex blocks
    (2026-11-22). Pending entries can be approved or rejected;
    approved ones can be taken back down (to rejected); rejected
    ones can be restored (to approved)."""
    msg = f'<p class="msg{" ok" if ok else ""}">{esc(message)}</p>' if message else ""

    def table(status, actions, empty):
        rows = block_submissions(status)
        if not rows:
            return f'<p class="small">{empty}</p>'
        out = ('<table><tr><th>Date</th><th>Station</th><th>Pay</th>'
               "<th>Notes</th><th></th></tr>")
        for r in rows:
            out += _submission_row(r, actions)
        return out + "</table>"

    criteria = "".join(
        f"<li>{esc(c)}</li>" for c in BLOCK_AUTO_CRITERIA
    )
    body = f"""
<h1>Flex Blocks — Approval Queue</h1>
<p class="small">Owner only. Submissions that meet every
auto-approval criterion post on their own; the ones that miss a
criterion wait here for your decision.</p>
{msg}
<div class="card"><h2>Auto-approval criteria (posted publicly)</h2>
<ul>{criteria}</ul></div>
<div class="card"><h2>Waiting for approval</h2>
{table("pending", [("approve", "Approve"), ("reject", "Reject")], "Nothing waiting.")}
</div>
<div class="card"><h2>Live on the Blocks page</h2>
{table("approved", [("reject", "Take down")], "Nothing live yet.")}
</div>
<div class="card"><h2>Rejected</h2>
{table("rejected", [("approve", "Restore")], "Nothing rejected.")}
</div>
<p><a class="btn secondary" href="{BASE}/blocks">View the Blocks page</a></p>
"""
    return PAGE.format(base=BASE, title="Flex Blocks — Approval Queue", body=body)


def teachbacks_page(member):
    """Teachbacks — the full teachback texts, moved behind the
    CCCE purchase on 2026-12-14 at Taylor's direction ("Those
    teachbacks should provide money" — model chosen by Taylor:
    "Included with a CCCE purchase"). Until now every teachback
    was published in full on the public training site; the
    public site now keeps each teachback's heading and a one-line
    teaser with a link here, and the full texts live only on
    this page. Access follows payment only, through the site's
    existing teachback -> ccce entitlement (has_content_access —
    the same check the Teach-Back collection download uses); no
    new grant logic. A signed-in member without CCCE sees the
    included-with-CCCE notice and the buy link, and none of the
    teachback body text. The texts themselves are in
    app_pkg/teachbacks_data.py, generated from the training-site
    source exactly as published there (the family 911 call
    teachback is the de-identified version, as published).
    Sign-in required (the route redirects anonymous visitors)."""
    from .teachbacks_data import TEACHBACKS
    if not has_content_access(member["id"], "teachback"):
        body = f"""
<h1>Teachbacks</h1>
<div class="card">
<h2>Included with the CCCE course</h2>
<p>The full teachback collection — {len(TEACHBACKS)} teachbacks from
Taylor's Transgender Patient Awareness, LLC — is included with the
CCCE course (Cultural Competence Continuing Education: Transgender
Emergency Medicine, $15). Your account does not have CCCE access yet,
so the teachback texts are not shown here.</p>
<p><a class="btn" href="{BASE}/buy/ccce">Get the CCCE course</a></p>
</div>
<p><a class="btn secondary" href="{BASE}/desk">Back to Member Desk</a></p>
"""
        return PAGE.format(base=BASE, title="Teachbacks", body=body)
    def _domain_tags(t):
        roman = {1: "I", 2: "II", 3: "III", 4: "IV"}
        return ", ".join(roman[d] for d in t.get("domains", [])
                         if d in roman)

    toc = "".join(
        f'<li><a href="#{esc(t["id"])}">{esc(t["title"])}</a>'
        f' — HB 2011 domains: {_domain_tags(t)}</li>'
        for t in TEACHBACKS
    )
    sections = "".join(
        f'<section id="{esc(t["id"])}">'
        f'<p class="small">HB 2011 domains: {_domain_tags(t)}</p>'
        f'{t["body"]}</section>'
        for t in TEACHBACKS
    )
    body = f"""
<h1>Teachbacks</h1>
<p class="small">The full teachback collection — included with your
CCCE course access. These texts moved here from the public training
site on December 14, 2026; the public site keeps each teachback's
title and a short teaser.</p>
<div class="card"><h2>Aligned to Oregon HB 2011</h2>
<p>This collection is aligned to <strong>Oregon HB 2011 (2019)</strong>,
the law that made cultural competence continuing education a condition
of licensure for Oregon health professions, and to the Oregon Health
Authority's training-approval framework under <strong>OAR 950-040</strong>
(OAR Chapter 950, Division 40). Each teachback below is tagged with the
framework domains it addresses:</p>
<ul>
<li><strong>Domain I</strong> — Self-Awareness &amp; Self-Assessment</li>
<li><strong>Domain II</strong> — Knowledge Acquisition</li>
<li><strong>Domain III</strong> — Skill Acquisition</li>
<li><strong>Domain IV</strong> — Educational Methodology</li>
</ul>
<p><a class="btn" href="{BASE}/teachbacks/research.pdf">Oregon Cultural
Competence Training Research (PDF) — the HB 2011 framework paper</a></p>
</div>
<div class="card"><h2>Contents — {len(TEACHBACKS)} teachbacks</h2>
<ul>{toc}</ul></div>
{sections}
<p><a class="btn secondary" href="{BASE}/desk">Back to Member Desk</a></p>
"""
    return PAGE.format(base=BASE, title="Teachbacks", body=body)

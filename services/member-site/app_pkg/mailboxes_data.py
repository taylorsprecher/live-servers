"""Mailbox roster data for the owner-only Mailboxes page
(/members/mailboxes) — Taylor, 2027-01-01: "Build mailboxes" /
"Stack all levels" / "We have to build script to incorporate
into website."

Levels 1, 2 and 4 of that page (the mailboxes themselves, the
domain's Google Workspace state, and the plan) live here as
plain data so a future mailbox is a one-line addition to
MAILBOXES. Level 3 (DNS authentication: MX / SPF / DKIM /
DMARC) is NOT stored here — it is checked live at page load by
app_pkg/dnscheck.py, so the page can never show a stored status
that DNS no longer agrees with.

Facts as established 2027-01-01: Google Workspace Business
Starter is live for 911transedu.net (domain verified with
Google, Gmail activated), the first mailbox is
taylor@911transedu.net, and the older taylor_sprecher address
exists only on the outgoing GoDaddy Microsoft 365 mailbox.
"""

DOMAIN = "911transedu.net"

# kind "workspace": a real Google Workspace mailbox (one entry
# per assigned license). kind "legacy": an address that exists
# somewhere else — shown as a note, never as a live mailbox.
MAILBOXES = [
    {
        "address": "taylor@911transedu.net",
        "kind": "workspace",
        "where": "Google Workspace — primary mailbox",
        "note": "Signs in with Taylor's existing Google Account "
                "password. License 1 of 1.",
    },
    {
        "address": "taylor_sprecher@911transedu.net",
        "kind": "legacy",
        "where": "Legacy — GoDaddy Microsoft 365 (not a Google "
                 "Workspace mailbox)",
        "note": "The GoDaddy Microsoft 365 mailbox lapses "
                "March 23, 2027. Until Dec 31, 2026 its mail "
                "forwarded via SES to taylorsprecher@gmail.com; "
                "the domain's MX now points at Google.",
    },
]

DOMAIN_FACT = (
    "911transedu.net is verified with Google Workspace and "
    "Gmail is activated for the domain."
)

PLAN = {
    "name": "Google Workspace Business Starter",
    "trial_ends": "January 14, 2027",
    "first_charge": "January 15, 2027",
    "price": "$7.20 per user per month",
    "users": "1 user (1 license assigned)",
}

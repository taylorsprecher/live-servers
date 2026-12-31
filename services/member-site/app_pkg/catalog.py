"""Courses and content collections — data carried over verbatim."""


COURSES = [
    {
        "key": "ccce",
        "name": "Cultural Competence Continuing Education: Transgender Emergency Medicine",
        "short": "CCCE Course",
        "price": "$15",
        "cents": 1500,
        "file": "CCCE_Course_Files.zip",
        # Billing cadence (Taylor, 2026-11-15: "$15 every two years
        # for provider") — the course is priced per provider on the
        # two-year Oregon EMT renewal cycle.
        "cadence": "every two years",
        "per": "per provider",
        "interval": "year",
        "interval_count": 2,
    },
    {
        "key": "emspr",
        "name": "EMSPR Protocols",
        "short": "EMSPR",
        "price": "$6,000",
        "cents": 600000,
        "file": "CCCE_Course_Files.zip",
        # Billing cadence (Taylor, 2026-11-15: "EMS protocols every
        # year") — the protocols are licensed per year.
        "cadence": "every year",
        "per": "",
        "interval": "year",
        "interval_count": 1,
    },
    {
        "key": "packet",
        "name": "EMS Training Packet — Transgender & Non-Binary Patient Care",
        "short": "EMS Training Packet",
        "price": "$15",
        "cents": 1500,
        "file": "ems-training-packet.zip",
        # One-time purchase (Taylor, 2026-11-29: "$15 — same as
        # CCCE"): a document set, not a subscription — no billing
        # cadence, no "interval", and no auto-renewal. The ACH
        # section renders its renew offer only for products with
        # an interval, and the ledger refuses renewal enrollment
        # for products without renewal years.
        "cadence": "one-time purchase",
        "per": "",
    },
    {
        "key": "prototypes",
        "name": "Apple Air Prototypes — Full Set (7 Interactive Prototypes)",
        "short": "Apple Air Prototypes",
        "price": "$15",
        "cents": 1500,
        "file": "apple-air-prototypes.zip",
        # One-time purchase (Taylor, 2026-11-29: "And
        # prototypes" at the same $15): the full prototype set as
        # a download. The prototypes stay free to view on the
        # /members/prototypes page; buying delivers the set zip
        # to the buyer's member account. No auto-renewal.
        "cadence": "one-time purchase",
        "per": "",
        # NOT sold on this site (Taylor, 2026-11-30: "Remove the
        # prototypes from the member store and launch a
        # standalone microsite for purchasing them"). The record
        # stays in the catalog because it is also the content
        # record: existing owners' access grants and their gated
        # download resolve through it, and the sales history
        # names it. "for_sale" gates ONLY the storefront — the
        # buy listings, the buy page (which redirects to the
        # microsite), and every purchase order rail.
        "for_sale": False,
    },
    {
        "key": "emspackage",
        "name": "EMS Package — with the Phonolium Package included",
        "short": "EMS Package",
        "price": "$20",
        "cents": 2000,
        "file": "ems-package.zip",
        # One-time purchase (Taylor, 2026-11-29: "Install and
        # add to $15"): the EMS Package document — a composite
        # workbook of Phonolium matrix analyses, the EMS/clinical
        # training audit log, the legal/evidentiary audit bundle
        # log, and the ACS + Cyanide word-matrix extractions —
        # as a zip of the original document, a full text
        # rendering, and a README. A distinct document from the
        # EMS Training Packet above. No auto-renewal.
        # COMBINED with the Phonolium Package (Taylor,
        # 2026-12-31: "Combine EMS PACKAGE WITH Phonolium
        # package"): the EMS Package is now a single $20
        # product that INCLUDES the Phonolium Package — the
        # price the $15 + $5 add-on bundle always totaled. A
        # purchase of this key grants BOTH products (see
        # ORDER_GRANT_KEYS below); Phonolium is no longer sold
        # separately or as an add-on.
        "cadence": "one-time purchase",
        "per": "",
    },
    {
        "key": "phonolium",
        "name": "Phonolium Package — Complete Reference and Study Guide",
        "short": "Phonolium Package",
        "price": "$15",
        "cents": 1500,
        "file": "phonolium-package.zip",
        # One-time purchase (Taylor, 2026-11-29: "Install and
        # add to $15"): the complete reference and study guide
        # for the Phonolium word-matrix system (structural
        # evolution, full matrix flowchart, practice problem
        # set, manual reference), as a zip of the original Word
        # document, a full text rendering, and a README.
        # No auto-renewal.
        "cadence": "one-time purchase",
        "per": "",
        # ADD-ON ONLY (Taylor, 2026-12-11: "Make Phonolium
        # package a $5 add on to EMS package" + "Charge becomes
        # per person"): the Phonolium Package is no longer sold
        # standalone at $15. It is a $5 add-on to the EMS
        # Package — $5 per person, charged on the buyer's own
        # account, granting Phonolium to the paying account
        # only. The record stays in the catalog at its old
        # standalone price because it is also the content
        # record: existing owners' access grants and their
        # gated download resolve through it, and the sales
        # history names it. "addon_only" gates ONLY new
        # standalone purchases — the storefront listings, the
        # buy page (which points at the EMS Package add-on),
        # and every purchase order rail. See ADDON below.
        # COMBINED INTO THE EMS PACKAGE (Taylor, 2026-12-31:
        # "Combine EMS PACKAGE WITH Phonolium package"): the
        # $5 add-on sale is retired too — Phonolium now comes
        # WITH the EMS Package at its single $20 price, and a
        # purchase of the EMS Package grants this product as
        # well (ORDER_GRANT_KEYS below). "addon_only" stays
        # set: it remains the gate that keeps this record out
        # of the standalone storefront and routes its buy page
        # to the pointer page, which now points at the combined
        # product. Existing owners are untouched.
        "addon_only": True,
    },
]


# The Phonolium add-on (Taylor, 2026-12-11): sold only with —
# or, for members who already own it, after — the EMS Package.
# The charge is per person: each buyer pays their own $5 on
# their own account and the grant lands on the paying account
# only; there is no group or shared purchase.
#
# SALE RETIRED (Taylor, 2026-12-31): the add-on is no longer
# offered anywhere — the EMS Package is one combined $20
# product that includes Phonolium. This record stays because
# the order keys below are how purchases recorded before the
# combination are still named and granted: a recorded
# "emsbundle" or "phonoliumaddon" order must confirm and grant
# exactly what it granted when it was sold. Retire the sale
# surface, not the grant machinery.
ADDON = {
    "base_key": "emspackage",
    "addon_key": "phonolium",
    "addon_cents": 500,
    # Order/checkout keys that are not catalog products: a
    # combined EMS Package + Phonolium purchase ($15 + $5 =
    # $20), and the $5 add-on bought alone by a member who
    # already owns the EMS Package. Manual orders record these
    # keys in manual_orders.course_key and the payment ledger
    # sells them under the same keys; the grant mapping below
    # is what a confirmed/approved purchase of each key opens.
    "bundle_order_key": "emsbundle",
    "addon_order_key": "phonoliumaddon",
}


ORDER_GRANT_KEYS = {
    ADDON["bundle_order_key"]: ("emspackage", "phonolium"),
    ADDON["addon_order_key"]: ("phonolium",),
    # The combined product (Taylor, 2026-12-31): the EMS
    # Package IS the bundle now — a purchase recorded under
    # its own key, on any rail, opens the Phonolium Package
    # alongside it. (The sweep records each ledger sale once,
    # by order id, so EMS Package sales completed before the
    # combination are never re-granted under this mapping.)
    "emspackage": ("emspackage", "phonolium"),
}


ORDER_KEY_NAMES = {
    ADDON["bundle_order_key"]: (
        "EMS Package + Phonolium Package ($5 add-on)"),
    ADDON["addon_order_key"]: "Phonolium Package — $5 add-on",
}


def grant_keys_for(order_key):
    """The catalog access keys a purchase recorded under
    order_key grants: the key itself for ordinary products,
    the mapped set for the combined/add-on order keys above
    (the EMS Package key itself maps to both products since
    the 2026-12-31 combination)."""
    return ORDER_GRANT_KEYS.get(order_key, (order_key,))


COURSE_KEYS = {c["key"] for c in COURSES}


COURSE_BY_KEY = {c["key"]: c for c in COURSES}


def course_for_sale(course):
    """Storefront gate: every catalog product is for sale unless
    its record says otherwise (today only "prototypes", which
    moved to its own microsite — see the entry's note). Access
    grants, content downloads, and sales history never consult
    this; it exists only where a NEW purchase could start."""
    return bool(course.get("for_sale", True))


SELLABLE_COURSES = [c for c in COURSES if course_for_sale(c)]


# Storefront listing cards: sellable AND sold on its own. An
# add-on-only product (phonolium, 2026-12-11) drops out of the
# cards like a retired one — it is bought from its base
# product's buy page, not from a standalone card.
STOREFRONT_COURSES = [
    c for c in SELLABLE_COURSES if not c.get("addon_only")]


# Where the prototypes product is sold now (Taylor, 2026-11-30):
# its own standalone microsite. The member-store buy page for
# prototypes redirects here, and member listings that would have
# linked the old buy page link here instead.
#
# The microsite was built for prototypes.911transedu.net (fleet
# service + gateway vhost + TLS name all committed), but that
# subdomain could not be brought live from the fleet's tooling:
# the only AWS credential available to the pipeline
# (zillion-service-user) is denied route53:ListResourceRecordSets
# and route53:ChangeResourceRecordSets on the 911transedu.net
# zone (AccessDenied proven in the route53-prototypes workflow,
# 2026-11-30; the same denial killed route53-ems on 2026-11-26).
# Until the A record exists, the microsite serves as a standalone
# page tree on this service at /members/prototypes-store. When
# the record lands and the subdomain goes live, flip this one
# constant to "https://prototypes.911transedu.net/" — every
# redirect and link follows it.
#
# STORE PAGE REMOVED (Taylor, 2026-12-31: "Remove apple air
# prototypes"): the /members/prototypes-store purchase page
# came down and now redirects to the free viewing page
# (/members/prototypes); the buy page renders the retired
# note, and member listings link the viewing page. Nothing
# links this constant any more — it stays as the record of
# where the product was sold in the meantime. The prototypes
# themselves stay free to view, and existing owners keep
# their access and their /members/content/prototypes
# download, exactly as before.
PROTOTYPES_MICROSITE_URL = (
    "https://members.911transedu.net/members/prototypes-store")


def price_line(course):
    """'$15 USD — every two years, per provider' / '$6,000 USD —
    every year' — the price with its billing cadence."""
    line = f'{course["price"]} USD — {course["cadence"]}'
    if course.get("per"):
        line += f', {course["per"]}'
    return line


COLLECTIONS = [
    {
        "key": "teachback",
        "name": "Teach-Back Collection — similar-topic teach-back documents",
        "short": "Teach-Back",
        "unlock_course": "ccce",
    },
]


COLLECTION_BY_KEY = {c["key"]: c for c in COLLECTIONS}


UPLOAD_TARGETS = COURSE_KEYS | set(COLLECTION_BY_KEY)


COLLECTION_EXTS = (".zip", ".pdf", ".md", ".txt", ".docx")


COLLECTION_CONTENT_TYPES = {
    ".zip": "application/zip",
    ".pdf": "application/pdf",
    ".md": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

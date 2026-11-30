# Member-Site — training site with real member logins and on-site payment

Deployed on the audited AWS host as part of the live-servers set, behind the
nginx gateway at **https://members.911transedu.net/members/** (also
http://52.41.84.116:443/members/, which redirects to the HTTPS name;
host port 18109, loopback only; the gateway is the public entry point).

- Python 3 stdlib only: `http.server`, `sqlite3`, `hashlib.pbkdf2_hmac`,
  `urllib` (BTC rate quote). No pip installs.
- Sign-up / sign-in / sign-out with salted PBKDF2 password hashes (never
  plaintext) and 30-day HttpOnly session cookies. Duplicate emails and
  wrong passwords are rejected. Members can delete their own account.
- **Preview** (`/members/preview`, public): course outline and descriptive
  material only — CCCE "Transgender Emergency Medicine" (OHA CCCE approved
  Aug 5, 2026 – Aug 5, 2029; Oregon EMT renewal category hours) and EMSPR.
  No protected files are exposed.
- **Card payments (GoDaddy Pay Links)**: per-product Pay Links the
  owner saves on `/members/owner/paylinks`; the buy page renders a
  Pay by card section for each saved link, the buyer records the
  order on the site, and the owner's roster confirmation unlocks.
  Pay Links are one-time per period (no auto-renewal).
- **Recurring subscriptions**: not currently offered — a
  Braintree service was removed on 2026-11-15 when the owner
  ruled PayPal out (Braintree is PayPal).
- **Stripe: removed completely (2026-11-15)** at the owner's
  direction. An earlier built-in Stripe Checkout integration was
  deleted wholesale — no Stripe code, keys, or routes remain in
  this app.
- **Bitcoin**: offered
  alongside Cash App cash. The app quotes BTC from the USD price
  (CoinGecko), records the order, and instructs the buyer to send
  that BTC amount to Taylor's cashtag `$taylorsprecher2026` INSIDE Cash
  App with their account email in the payment note. There is NO on-chain deposit address
  — Taylor confirmed 2026-11-12 that Cash App shows none ("There isn't
  one") — so no address env var exists and none is ever displayed.
- **Cash App — the operative purchase path (2026-11-12)**: same manual
  pattern — the order shows the USD amount and Taylor's cashtag
  `$taylorsprecher2026` (public receive handle; override via
  `CASHAPP_CASHTAG`). Manual orders (Bitcoin + Cash App + GoDaddy) share one
  log, and Cash App is the standing no-fee payment method.
- **Automatic processing — no rail waits (2026-11-30)**: Taylor's
  final direction ("No waiting in cash app" / "Or any" / "Or Card
  ACH"): EVERY purchase processes automatically. Manual-rail
  orders are granted at placement by `store.place_manual_order`
  (the order row is stamped `status='confirmed'`,
  `confirmed_by='auto-processed'` — the audit trail; payment on
  these rails is still owed, sent with the buyer's account email
  in the note). Card/ACH charges grant through the ledger's
  automatic pipeline. `/members/approvals` is the owner-only
  RECORD of everything processed (manual orders + the ledger
  sales feed's card/ACH rows, newest first, fail-closed gating)
  — no queue, no Confirm/Reject; access corrections use the
  desk roster's grant/revoke. The pre-automatic pending backlog
  was auto-processed by `process_pending_orders.py` (run inside
  the container via the `process-pending-orders` workflow),
  which uses the same store function. The desk's legacy
  pending-orders card and `/members/manual/confirm` remain for
  any straggler row.
- **Card checkout — on-site (2026-11-30)**: an "Or pay by card —
  right here" section (same exists-only-while-configured
  pattern as ACH) renders only when `AUTHNET_CARD_ENABLED=1`
  and the Accept.js identifiers are in this service's
  environment. The browser tokenizes the card with Accept.js
  (`cardData`) and posts only the nonce to the ledger's
  `POST /ledger/checkout/card`; an approved charge grants
  access automatically, exactly like ACH. No auto-renew offer
  on the card section: renewal enrollment is eCheck-only.
- **Purchase pages** (`/members/buy/ccce`, `/members/buy/emspr`,
  `/members/buy/packet`, `/members/buy/emspackage`,
  `/members/buy/phonolium`, public):
  stable per-product buy pages showing the price, the cashtag, the
  note guidance (put your account email in the Cash App payment
  note), and the automatic unlock; signed-in members get
  the order button on the page. The public training site's buy
  buttons point at these URLs (2026-11-12 sales decision). The
  packet (EMS Training Packet), emspackage (EMS Package), and
  phonolium (Phonolium Package — Complete Reference and Study
  Guide) are $15 one-time purchases added 2026-11-29 — no billing
  cadence and no auto-renewal; their downloads unlock on the
  Member Desk as soon as the order is recorded (auto-processed),
  exactly like the courses. The emspackage and phonolium bundles also present
  summary pages at `/members/emspackage` and `/members/phonolium`.
  **Prototypes left this storefront 2026-11-30** (Taylor: "Remove
  the prototypes from the member store and launch a standalone
  microsite for purchasing them"): the catalog record carries
  `"for_sale": False`, so the home catalog and Member Desk offer
  no purchase path for it, every manual-rail order POST refuses
  it, the ledger's ACH checkout refuses it, and
  `/members/buy/prototypes` answers 301 to the microsite
  (catalog.PROTOTYPES_MICROSITE_URL). The microsite was built
  for prototypes.911transedu.net, but that subdomain's Route 53
  record could not be created from the fleet's tooling (the
  pipeline's only AWS credential is denied route53:List and
  route53:Change on the zone), so it serves for now as a
  standalone page at `/members/prototypes-store`; the fleet
  service, vhost, and TLS name for the subdomain are committed
  and ready (services/prototypes-site) for when the record
  exists. Existing owners are untouched: their grants and the
  gated download at `/members/content/prototypes` work exactly
  as before, and the free showcase at `/members/prototypes`
  stays.
- **ACH (eCheck) — built 2026-11-21, not yet live**: an "Or pay by
  bank account — ACH" section (the GoDaddy section's
  exists-only-while-configured pattern) renders only when
  `AUTHNET_ECHECK_ENABLED=1` and the Accept.js identifiers
  (`AUTHNET_API_LOGIN_ID` + `AUTHNET_CLIENT_KEY`, the Public Client
  Key) are in this service's environment. The buyer's browser
  tokenizes the bank account with Accept.js and posts only the
  nonce to the payment ledger's public checkout route
  (`POST /ledger/checkout/echeck`), which charges the catalog
  amount and records the payment as eCheck / pending settlement.
  The pay button stays disabled until the buyer checks the WEB
  debit authorization box. Cash App above remains the operative
  rail until the ledger-side switch flips.
- **Keys**: this app holds no payment-processor keys at all. (The
  Accept.js Public Client Key above is a browser-public identifier
  by design, not a secret; the Authorize.net Transaction Key is
  never configured here.)
- **Course contents**: served only to signed-in members with access, from
  `/data/content/` on the `members-data` volume — never a public URL.
- **Course-file upload** (`/members/admin/upload`, owner session only,
  fail-closed 403 for everyone else): the owner stages bundles through
  the upload page (multipart form) or a raw zip POST with `?product=`
  (`ccce` or `emspr`) and `X-Filename`. Zip-only (magic bytes + zipfile
  check), 100 MB cap, written to `/data/content/<product>/` on the
  volume — never into the repo, never committed to git. Uploads are
  logged in SQLite (`uploads` table: owner email, product, filename,
  bytes, timestamp); re-uploading the same filename replaces it.
  Downloads come from `/data/content/<product>/` (legacy top-level
  bundle location still honored) and require sign-in + product access.
  The real bundle is staged by the owner after go-live from the master
  on file (`~/workspace/your_files/CCCE_Course_Files.zip`, MD5
  d456b0c6bf3a20718b02a64313d6a224) — no Drive download needed.
- **Teach-Back collection** (`teachback` upload target): individual
  teach-back documents (.zip/.pdf/.md/.txt/.docx) staged under
  `/data/content/teachback/` and served file-by-file at
  `/members/content/teachback[/<filename>]`. Design decision
  (2026-11-11): the collection unlocks with **CCCE course access** —
  no separate purchase or access row — so the owner's roster
  grant/revoke of CCCE controls it. Teach-backs are never folded into
  `CCCE_Course_Files.zip`; the bundle stays byte-identical.
- **Member uploads — department inbox** (`/members/upload`, any
  signed-in member; anonymous users are redirected to sign-in):
  members send training-related documents (PDF, .doc/.docx, .xls/.xlsx,
  PNG/JPG, ZIP — extension allowlist plus magic-byte check), 25 MB per
  file, filenames sanitized. Files land in a per-member inbox at
  `/data/uploads/<member_id>/` on the `members-data` volume — outside
  `/data/content/`, never in git, never at a public URL. Each member
  sees and downloads only their own uploads
  (`/members/upload/download/<id>`, fail-closed 403 for anyone else);
  the owner sees all uploads grouped by member, with download access,
  in the roster area of the member desk. Uploading the same filename
  twice keeps both copies (`name-2.ext`, …). Deleting an account
  removes its upload rows and files.
- **Website Phone — Route B** (`/members/phone`, signed-in members
  only; added 2026-11-30 at Taylor's direction "Make phone through
  website keep obligation under phone to website" → "Start with
  Route B"): member-to-member voice calls through the site itself —
  WebRTC media runs peer-to-peer between the two browsers over
  data/Wi-Fi (public STUN only; no TURN yet, so a few NAT pairs can
  ring without audio), and the server only brokers signaling
  (`app_pkg/phone_store.py`: presence by page poll, offer/answer/ICE
  relay, ring/accept/decline/hangup transitions) — no audio ever
  touches or is stored on the server, and calls are never recorded.
  The obligation stays under the account that placed the call: every
  attempt lands in the append-only `phone_calls` table (from/to,
  initiated/connected/ended, duration, outcome
  answered/declined/missed/cancelled); members see their own recent
  calls on the page, the full log is owner-only
  (`/members/phone/api/log`, fail-closed 403). A member can only be
  rung while their phone page is open. Phone numbers (added later
  2026-11-30 at Taylor's "Add phone numbers to that"): each member
  saves their own number on the page (`members.phone_number`,
  lightly normalized; the owner can also set one from the Member
  Desk roster card) — present members' numbers show in the page
  directory (signed-in members only, never public), and every
  `phone_calls` row snapshots `from_phone`/`to_phone` as they stood
  at call time, binding the obligation to the phone. Route A —
  calling ANY real number (added later 2026-11-30 at Taylor's
  "Allow any number to be called"; provider: Bandwidth, Taylor's
  choice): the phone page carries a dialer and
  `app_pkg/pstn.py` mints a Bandwidth WebRTC session/participant
  token for the signed-in member; the browser SDK would place
  the call and Bandwidth bridges to the phone network. The
  whole rail sits behind the fleet's "exists only while
  configured" gate (`PHONE_PSTN_READY` in `app_pkg/config.py`):
  it activates only when ALL of these are present in the host
  .env — `PHONE_PSTN_ENABLED=1`, `PHONE_PSTN_PROVIDER=bandwidth`,
  `BANDWIDTH_ACCOUNT_ID`, `BANDWIDTH_API_TOKEN`,
  `BANDWIDTH_API_SECRET`, `BANDWIDTH_APPLICATION_ID`,
  `BANDWIDTH_CALLER_ID`. Secrets are never rendered, logged, or
  committed. No Bandwidth account exists yet, so the live state
  is NOT CONFIGURED: the dialer renders "not switched on yet",
  dial attempts are refused server-side (403) and still
  obligation-logged (`phone_calls` rows with rail 'pstn', the
  dialed number, outcome blocked/initiated/failed). Per-minute
  costs, once configured, belong to the initiating account; no
  billing is built, and no call is ever recorded. The adapter's
  request shapes follow Bandwidth's published WebRTC API
  pattern but have not been exercised against a live account —
  the first real dial after configuration is the proof (the
  account must also be WebRTC-activated by Bandwidth). Tests:
  `test_phone.py` (67 in-process checks, fake provider transport
  only — no real calls).
- **Connection step (Taylor's app standard, 2026-11-08)**: account
  creation asks for Cellular, Wi-Fi (Local Network), and Bluetooth up
  front. A web page cannot raise iOS native permission prompts, so the
  signup flow and the upload page present this as an explicit
  connection checklist naming all three, with live status only where
  the browser genuinely reports it (online state, connection type,
  Bluetooth availability) — no fake system prompts.
- **Owner** = the member account registered with
  `taylorsprecher@gmail.com`. The roster (grant/revoke, order
  confirmation) is fail-closed to everyone else. Until the owner
  registers, no manual grants are possible.
- Persistence: SQLite at `/data/members.db` on the `members-data` named
  Docker volume — survives container recreation and redeploys.
- History: mirrors the Muse `training-site-member-logins` app (which
  saves accounts but cannot be shared publicly). Taylor chose 2026-11-11
  to host this version on the AWS server for a public address, then moved
  payment on-site ("Take on that site itself and remove GoDaddy" — that
  change applied to this member site only at the time). On 2026-11-12
  Taylor extended the decision to ALL sales ("Sales on our own site —
  buyers pay through members.911transedu.net, no GoDaddy links"): this
  member site is now the sales channel for the CCCE course and EMSPR,
  with Cash App as the operative payment path, and the public training
  site's buy buttons repoint to the `/members/buy/<key>` pages here.

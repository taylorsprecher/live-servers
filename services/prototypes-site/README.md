# Apple Air Prototypes microsite — prototypes.911transedu.net

Built 2026-11-30 at Taylor's direction: "Remove the prototypes
from the member store and launch a standalone microsite for
purchasing them."

What it is: a standalone one-page site for the single product
that used to be sold in the member store — the Apple Air
Prototypes set (seven interactive prototypes, $15 one-time, no
auto-renewal). It presents the product and the pitch, and gives
the purchase instructions. It deliberately does NOT process
payments and holds no accounts:

- **Purchase rail** — the standing manual Cash App rail: the
  buyer sends $15 to `$taylorsprecher2026` with their member
  account email in the payment note.
- **Delivery** — stays on the member site: when Taylor confirms
  receipt and grants access (the roster flow, unchanged), the
  set zip downloads from `/members/content/prototypes`, exactly
  as it did for member-store buyers. Existing owners' grants
  were not touched by the move.
- **Viewing** — stays free on the member site's showcase page
  (`/members/prototypes`); the microsite links each prototype
  there.

Shape: Python 3 stdlib only (the fleet stack standard), one
`app.py` serving `index.html` and `apple-air-product-pitch.pdf`
(byte-identical to the pitch package's PDF), a `/health` route
for the deploy/gateway check batteries. In the fleet it runs as
the `prototypes` compose service on loopback 127.0.0.1:18130,
behind the gateway's `prototypes.911transedu.net` vhost with its
own Let's Encrypt cert (tls name `prototypes`, see tls/lib.sh).
Deploy: `ops/deploy-prototypes.sh` via the deploy-prototypes
workflow (targeted — the gateway is recreated to pick up the
vhost; deploy.sh and its RAM gate are untouched).

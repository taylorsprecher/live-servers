# Running the Replit sandbox

This workspace's Run workflow starts the isolated stack in
`docker-compose.replit.yml` and exposes the plain-HTTP gateway on port 5000.
It includes only MacLAN, Xbox Cloud Saves, Wyze's credential-free status demo,
USB-SOVEREIGN, AirCore, FMP, Cell Tower LAN, C-Port, Member Site, Spec Matrix,
Portal, SyncFlow, and the gateway. It does not use the production Compose
file, production TLS, host networking, host `.env` values, or host paths.

The Xbox signing and transfer-token keys and Cell Tower master key are fresh,
development-only Replit environment values. USB-SOVEREIGN AWS sinks are off
and run with the simulator. Wyze's real camera bridge is not included: that
would require authentic Wyze account credentials.

To start manually, run:

```sh
docker compose -f docker-compose.replit.yml up --build
```

The gateway routes the services under `/maclan/`, `/xbox/`, `/wyze/`, `/usb/`,
`/aircore/`, `/fmp/`, `/celltower/`, `/cport/`, `/members/`, `/specmatrix/`,
`/portal/`, and `/syncflow/`.

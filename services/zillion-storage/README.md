# Zillion Storage

The runnable core of Taylor's **Python Cloud — 1 Zillion TB** design
document (`tmp3D_Python_Cloud_1Zillion_TB.docx`, filed 2026-11-03;
installed 2026-11-18 at Taylor's direction: "Install" / "Apply to
AWS S3" / "And websites").

## What runs

A single stdlib-Python service implementing the design's pipeline:

- **Streaming ingest** — request bodies are written to disk in 1 MB
  chunks while the SHA-256 is computed; payloads never load whole
  into RAM.
- **Concurrent replication** — every object is copied to all
  backends in parallel (`ThreadPoolExecutor`), per-backend fault
  isolation. The backend set is the two local stores plus, when
  configured, the AWS S3 backend and the fleet-internal MinIO
  backend described below.
- **Retry with exponential backoff** — 3 attempts per backend write
  (local profile 0.5s→1s→2s; the document's network profile for cloud
  backends is 2–10s).
- **SHA-256 verification phase** — after upload and on demand
  (`POST /zillion/verify/<name>`), every backend copy is re-read,
  re-hashed, and compared bit-for-bit with the ingest hash.

Endpoints (under `BASE_PATH=/zillion`):

- `GET /zillion/health` — status, backends with real measured
  capacity, object count, bytes stored.
- `GET /zillion/objects` — manifest listing.
- `PUT /zillion/objects/<name>` — store (body = raw bytes).
- `GET /zillion/objects/<name>` — download.
- `POST /zillion/verify/<name>` — re-verify all copies.
- `DELETE /zillion/objects/<name>` — remove from all backends.

## Backends — real vs design

Real today: `primary` and `replica` local stores on the `zillion-data`
Docker volume, the AWS S3 backend below, and (since 2026-11-18) the
MinIO backend below.

Applied to AWS S3 (2026-11-18): bucket **zillion-tb-aws-bucket** in
Taylor's AWS management account (392349106458, us-west-2), created
per the design's Terraform fragments (SSE-KMS with the
customer-managed key alias `zillion-tb-key`, all public access
blocked, versioning on, tags project=multi-cloud-fabric /
env=production), plus the IAM role **zillion-control-plane-role**
whose only policy allows ListBucket + Get/Put/Delete on this bucket.

### How the fleet service reaches the bucket (wired 2026-11-18)

The service host sits in a *different* AWS account, so it cannot use
an instance role. Instead:

1. **Base credentials** — an IAM user's access key pair is held as
   the GitHub secrets `ZILLION_AWS_ACCESS_KEY_ID` /
   `ZILLION_AWS_SECRET_ACCESS_KEY`. The deploy workflow pipes them
   over SSH stdin into `ops/set-zillion-aws-creds.sh`, which upserts
   them into the host `.env` (0600, values never in argv or logs —
   the same pattern as the proxy password). Compose passes them to
   the container as env vars of the same names.
2. **AssumeRole** — on first S3 use, the service SigV4-signs an STS
   AssumeRole call (stdlib only; no boto3) for
   `arn:aws:iam::392349106458:role/zillion-control-plane-role`
   (session name `zillion-storage`, region us-west-2) and caches the
   temporary credentials until 60 s before they expire.
3. **S3 operations** — PUT (with `aws:kms` server-side encryption
   headers naming the `zillion-tb-key` key), GET, DELETE, and the
   verification phase (download + SHA-256) are all SigV4-signed with
   the temporary credentials, token header included. The S3 backend
   joins the replication set beside `primary` and `replica` with the
   same fault isolation: an AWS failure lands in that backend's
   result as an error string and never takes the local backends down.
4. **Health** — `GET /zillion/health` reports `aws-s3` with
   `configured: true` and `ok` from a real ListObjectsV2 probe
   (object count and bytes included) only when both credential
   variables are present; otherwise `configured: false`, exactly as
   before. Optional overrides: `ZILLION_S3_BUCKET`,
   `ZILLION_S3_REGION`, `ZILLION_S3_ROLE_ARN`, `ZILLION_S3_KMS_KEY_ID`.

**Live:** the wiring above went live on 2026-11-18 — the two GitHub
secrets were delivered to the host `.env`, a deploy ran, and the S3
round trip (PUT → SHA-256 verify → GET → DELETE against the real
bucket) passed end to end. The deploy smoke checks assert the S3
backend appears in the PUT result and verification only when it is
configured, and pass on local backends alone when it is not.

### MinIO backend (installed 2026-11-18)

The design's MinIO backend runs as a fleet-internal container —
MinIO is S3-compatible, so it needs no AWS account and no outside
service:

- **Container** — compose service `minio` (container `live-minio`,
 self-built image `ghcr.io/taylorsprecher/minio:RELEASE.2025-10-15T17-29-55Z`, built from the pinned source tag via the Build MinIO Image workflow, mem 256m, volume `minio-data:/data`).
  Its S3 API (:9000) and console (:9001) are published on host
  loopback only (`127.0.0.1:18128` / `127.0.0.1:18129`) for the
  deploy smoke checks and local administration; the zillion
  container reaches the API over the compose network at
  `http://minio:9000`. Nothing is exposed publicly and no gateway
  route exists.
- **Credentials** — the MinIO root user/password are generated on
  the host by `ops/deploy-zillion.sh` into the host `.env`
  (`MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD`, the payment-ledger
  pattern: random values, appended only when absent, never printed,
  never in git). Compose passes them to the MinIO container and,
  under different names, to the zillion service. There are no
  usable defaults: empty credentials leave the backend reported
  not configured.
- **How the service talks to it** — the zillion service reuses its
  stdlib SigV4 signer with the static root credentials and
  **path-style** addressing (`{endpoint}/{bucket}/{key}`). The
  AWS-only pieces do **not** carry over: no STS AssumeRole (there
  is no role — the credentials are static) and no SSE-KMS headers
  (there is no KMS key; objects sit on the fleet's own volume).
  Environment: `ZILLION_MINIO_ENDPOINT` (default
  `http://minio:9000`), `ZILLION_MINIO_ACCESS_KEY` /
  `ZILLION_MINIO_SECRET_KEY` (fed from `MINIO_ROOT_USER` /
  `MINIO_ROOT_PASSWORD`), `ZILLION_MINIO_BUCKET` (default
  `zillion-objects`). The bucket is created automatically on first
  use (HEAD, then PUT when missing).
- **Behavior** — `minio` joins the same PUT/GET/DELETE/verify
  fan-out as the other backends with the same fault isolation: if
  MinIO is unconfigured or down, the other backends still succeed
  and `/zillion/health` reports MinIO's state honestly (a
  ListObjectsV2 probe with object count and bytes when it is up,
  an error string when it is not). The deploy asserts
  `CHECK zillion-minio-smoke ok` whenever the backend is configured.

### Ceph and GCS backends (adapters written 2026-11-18)

Both adapters are written and wired into the PUT/GET/DELETE/verify
fan-out, ready ahead of the infrastructure — no Ceph cluster and no
Google Cloud project exist yet, so both report honestly as not
configured until their environment arrives with the real systems.
Both speak the S3 API, so both ride one generic S3-compatible client
in `backend/server.py` (stdlib only, SigV4-signed, path-style — the
MinIO pattern, parameterized):

- **Ceph** — the endpoint is the cluster's RADOS Gateway (RGW); the
  keys are an RGW user's S3 keys (`radosgw-admin user create`).
  Environment: `ZILLION_CEPH_ENDPOINT`, `ZILLION_CEPH_ACCESS_KEY` /
  `ZILLION_CEPH_SECRET_KEY`, `ZILLION_CEPH_BUCKET` (default
  `zillion-objects`), `ZILLION_CEPH_REGION` (the RGW zonegroup's
  region name; default `default`).
- **GCS** — the endpoint is Google Cloud Storage's S3-compatible
  XML API; the keys are HMAC keys for a service account (Cloud
  Console → Cloud Storage → Settings → Interoperability).
  Deliberately NOT the `google-cloud-storage` SDK and NOT OAuth:
  the SigV4 machinery is reused and the service stays stdlib-only.
  Environment: `ZILLION_GCS_BUCKET`, `ZILLION_GCS_HMAC_ACCESS_KEY` /
  `ZILLION_GCS_HMAC_SECRET_KEY`, `ZILLION_GCS_REGION` (must be the
  bucket's location; default `us-east1`), `ZILLION_GCS_ENDPOINT`
  (default `https://storage.googleapis.com`).

Local verification 2026-11-18: with no environment set, `/health`
reports both as not configured with the adapter-ready note. With
both pointed at a local S3-compatible stand-in endpoint (a MinIO
server standing in for RGW / the GCS XML API), a 100,000-byte object
replicated to both, verification PASSED on both, health reported
both live with the object counted, and DELETE removed it from both.
That proves the adapter mechanics end to end; it does not prove
anything against a real Ceph cluster or a real Google bucket, which
do not exist yet.

"1 Zillion TB" is the design's name — real capacity is always
reported as measured.

### Ceph cluster package (built 2026-12-29 — not yet deployed)

Taylor's direction (2026-12-29): "Build the Ceph backend to
complete the design." The deployment package for the Ceph backend
above is built and committed; the deploy itself is a separate
decision, because of the capacity verdict below.

- **What it is** — a single-node Ceph cluster (MON + MGR + one OSD
  + RGW) in one privileged container on the pinned upstream image
  `quay.io/ceph/ceph:v19.2.1`, compose service `ceph`
  (container `live-ceph`). Cluster config and the idempotent
  bootstrap entrypoint live in `services/zillion-storage/ceph/`
  (`ceph.conf`, `bootstrap.sh`). The OSD is a loop-mounted file
  (default 20 GiB, `CEPH_OSD_SIZE`) on the `ceph-data` volume —
  hence `privileged: true`. Pool replication size is 1: this is a
  single-node completion of the design's backend set, NOT a
  production Ceph topology (no redundancy). The RGW S3 API (:7480)
  is published on host loopback only (`127.0.0.1:18132`) for deploy
  smoke checks; the zillion services reach it on the compose
  network at `http://ceph:7480`. No gateway route exists.
- **Wiring** — the `ceph` compose service is **profile-gated**
  (`profiles: [ceph]`), so the default compose set and every other
  deploy leave it down; only the Ceph deploy starts it. Compose
  passes `ZILLION_CEPH_*` to both zillion instances, with the keys
  fed from the host `.env` names `CEPH_RGW_ACCESS_KEY` /
  `CEPH_RGW_SECRET_KEY` (the MinIO pattern). Empty keys = backend
  reported not configured, exactly as before this package.
- **Deploy command** — GitHub Actions → **Deploy Ceph backend
  (Zillion Storage)** (`.github/workflows/deploy-ceph.yml`), which
  rsyncs the repo and runs `ops/deploy-ceph.sh` on the host. The
  script: capacity-gates first (below); brings up only `ceph`;
  creates the RGW user `zillion` and pipes its S3 keys — host-side
  only, never in argv or logs — through `ops/ceph_rgw_keys.py`
  into the host `.env`; recreates only `zillion` + `zillion2`;
  then asserts `/zillion/health` shows ceph configured + ok and a
  storage smoke round trip shows ceph ok/PASSED. No GitHub secrets
  are involved beyond the SSH deploy key — the keys are generated
  on the host and never leave it.
- **Capacity it needs** — minimum sane single-node footprint:
  **≥ 4 GiB host RAM total and ≥ 20 GiB free disk** for the OSD.
  The deploy script enforces both as a hard gate and changes
  nothing on a host below them.
- **Capacity verdict for the audited host (measured 2026-12-29)** —
  the audited host (52.41.84.116) **cannot hold it**: 1,905 MB RAM
  total with ~745 MB available (deploy-zillion run 52646106905's
  `free -m`), and the data volume at 19.7 GB total with only
  ~1.44 GB free (`/zillion/health`, local backends). That is about
  half the RAM and a fourteenth of the free disk the gate
  requires. The package is ready to deploy unchanged on a bigger
  fleet node or a dedicated Ceph node; on the current host the
  deploy stops at the gate by design.

## Dual wire (2026-12-17)

Taylor's dual-wire direction applied to Zillion Storage, in two
parts:

- **Second mirrored S3 backend `aws-s3-2`** — bucket
  **zillion-tb-aws-bucket-2** (same AWS management account and
  region, us-west-2). Every object replicates to it alongside
  bucket 1 and it joins the verification and DELETE fan-out the
  same way. It rides the existing wiring unchanged: the same
  `zillion-control-plane-role` AssumeRole temporary credentials
  (one role covers both buckets), the same SSE-KMS key, and the
  same base credentials — only the bucket/host differ. Bucket name
  override: `ZILLION_S3_2_BUCKET` (default
  `zillion-tb-aws-bucket-2`). `/zillion/health` reports it as
  `aws-s3-2` beside `aws-s3`, with its own ListObjectsV2 probe.
- **Second service instance `zillion2`** — compose service
  `zillion2` (container `live-zillion2`, mem 128m) running the same
  image with `BASE_PATH=/zillion2`, its own volume
  (`zillion2-data:/data`) and loopback port
  `127.0.0.1:18131:8772` (18127 is fastapi-app's), reachable
  publicly through the gateway location `/zillion2/` in
  `gateway/locations-common.conf`. It is configured with the same
  backend set as `zillion` — both S3 buckets and MinIO — so either
  instance can serve and verify the same objects.
  `ops/deploy-zillion.sh` brings it up with `zillion` and runs the
  same health + storage smoke round trip against it
  (`CHECK zillion2-health`, `CHECK zillion2-storage-smoke`), plus
  `CHECK zillion-s3-2-smoke` when the S3 backends are configured.

## Fleet wiring

- Compose service `zillion` (container `live-zillion`, mem 128m,
  loopback `127.0.0.1:18126:8772`, volume `zillion-data:/data`).
- Compose service `minio` (container `live-minio`, mem 256m,
  loopback `127.0.0.1:18128:9000` API + `127.0.0.1:18129:9001`
  console, volume `minio-data:/data`) — the MinIO backend's store;
  `ops/deploy-zillion.sh` generates its root credentials into the
  host `.env` and brings it up before the zillion service.
- Compose service `ceph` (container `live-ceph`, pinned upstream
  image `quay.io/ceph/ceph:v19.2.1`, mem 2560m, privileged,
  loopback `127.0.0.1:18132:7480`, volume `ceph-data:/var/lib/ceph`)
  — the Ceph backend's single-node cluster; **profile-gated**, so
  only `ops/deploy-ceph.sh` starts it, after its capacity gate
  (see "Ceph cluster package" above; not yet deployed).
- Gateway location `/zillion/` in `gateway/locations-common.conf`
  (with `client_max_body_size 64m` for uploads).
- Targeted deploy: `ops/deploy-zillion.sh` +
  `.github/workflows/deploy-zillion.yml` (builds only this service,
  smoke-tests an object round trip with SHA-256 verification,
  force-recreates the gateway, runs the standard regressions).
- Apps Hub tile: "Zillion Storage" → `members.911transedu.net/zillion/`.

#!/usr/bin/env python3
"""
Tests for the ZilTB Ceph batch-storage upload (pipeline.py, 2026-12-31).

Run either way:
    pytest test_storage.py -v
    python3 test_storage.py           # plain runner, same assertions

Coverage:
  1. Storage is OFF unless the endpoint AND both keys are configured:
     no uploader is built and no request reaches the (stub) endpoint,
     while local batch writing works exactly as before.
  2. A flush uploads the batch file's exact bytes to
     /<bucket>/cport/<filename> with a SigV4 Authorization header,
     against a local stub S3 server (stdlib http.server), and the
     uploads counter increments.
  3. An upload failure (HTTP 500) leaves the local batch file intact,
     increments the failure counter, and the pipeline still shuts
     down cleanly.
"""

import csv
import glob
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pipeline import Metrics, PipelineConfig, SerialPipeline
from simulator import build_frame

try:
    import pyreadstat
except ImportError:
    pyreadstat = None


# --------------------------------------------------------------------------
# Stub S3 endpoint — records PUTs, answers with a configurable status
# --------------------------------------------------------------------------
class StubS3:
    def __init__(self, status=200):
        self.status = status
        self.requests = []  # [{method, path, headers, body}]
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_PUT(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                outer.requests.append({
                    "method": "PUT",
                    "path": self.path,
                    "headers": dict(self.headers),
                    "body": body,
                })
                self.send_response(outer.status)
                self.end_headers()

            def log_message(self, *args):  # keep test output clean
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        daemon=True)

    @property
    def url(self):
        host, port = self._server.server_address
        return f"http://{host}:{port}"

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def make_pipeline(output_dir, **overrides):
    config = PipelineConfig()
    config.output_dir = str(output_dir)
    config.flush_interval_seconds = 300
    for key, value in overrides.items():
        setattr(config, key, value)
    return SerialPipeline(config, metrics=Metrics())


def count_rows_in(filepaths):
    total = 0
    for path in filepaths:
        if path.endswith(".xpt"):
            assert pyreadstat is not None, "xpt output but pyreadstat missing"
            df, _ = pyreadstat.read_xport(path)
            total += len(df)
        elif path.endswith(".csv"):
            with open(path, newline="") as fh:
                total += sum(1 for _ in csv.reader(fh)) - 1  # minus header
    return total


def batch_files(output_dir):
    return sorted(glob.glob(os.path.join(str(output_dir), "sensor_batch_*")))


# --------------------------------------------------------------------------
# 1. Storage off when unconfigured — no upload attempted
# --------------------------------------------------------------------------
def test_storage_off_when_unconfigured():
    # Config contract: endpoint alone is not enough; keys alone neither.
    assert PipelineConfig.from_env({}).storage_enabled is False
    assert PipelineConfig.from_env(
        {"CPORT_CEPH_ENDPOINT": "http://127.0.0.1:18132"}).storage_enabled is False
    cfg = PipelineConfig.from_env({
        "CPORT_CEPH_ENDPOINT": "http://127.0.0.1:18132",
        "CPORT_CEPH_ACCESS_KEY": "ak",
        "CPORT_CEPH_SECRET_KEY": "sk",
    })
    assert cfg.storage_enabled is True
    assert cfg.ceph_bucket == "zillion-objects"  # spec default
    assert cfg.ceph_prefix == "cport/"            # spec default

    with StubS3(status=200) as stub, tempfile.TemporaryDirectory() as tmp:
        # Endpoint points at the stub, but no keys -> storage stays off.
        pipe = make_pipeline(tmp, ceph_endpoint=stub.url)
        pipe.start()
        assert pipe.storage_uploader is None
        assert pipe.feed_bytes(build_frame(1, 1.0, 2.0)) == 1
        assert pipe.flush_buffer() is True
        pipe.shutdown()

        files = batch_files(tmp)
        assert len(files) == 1, "local batch file must still be written"
        assert count_rows_in(files) == 1
        assert stub.requests == [], "no upload may be attempted while off"
        snap = pipe.metrics.snapshot()
        assert snap["storage_uploads"] == 0
        assert snap["storage_upload_failures"] == 0


# --------------------------------------------------------------------------
# 2. A flush uploads the exact bytes to the right key
# --------------------------------------------------------------------------
def test_flush_uploads_exact_bytes():
    with StubS3(status=200) as stub, tempfile.TemporaryDirectory() as tmp:
        pipe = make_pipeline(
            tmp,
            ceph_endpoint=stub.url,
            ceph_access_key="test-access-key",
            ceph_secret_key="test-secret-key",
            ceph_bucket="zillion-objects",
            ceph_prefix="cport/",
        )
        pipe.start()
        assert pipe.storage_uploader is not None
        for i in range(3):
            assert pipe.feed_bytes(build_frame(10 + i, float(i), float(i))) == 1
        assert pipe.flush_buffer() is True
        pipe.shutdown()

        files = batch_files(tmp)
        assert len(files) == 1
        with open(files[0], "rb") as fh:
            local_bytes = fh.read()
        assert len(local_bytes) > 0

        assert len(stub.requests) == 1, \
            f"expected exactly 1 PUT, got {len(stub.requests)}"
        req = stub.requests[0]
        expected_path = "/zillion-objects/cport/" + os.path.basename(files[0])
        assert req["path"] == expected_path, \
            f"PUT path {req['path']} != {expected_path}"
        assert req["body"] == local_bytes, "uploaded bytes differ from file"
        auth = req["headers"].get("Authorization", "")
        assert auth.startswith(
            "AWS4-HMAC-SHA256 Credential=test-access-key/"), auth
        assert "SignedHeaders=host;x-amz-content-sha256;x-amz-date" in auth
        snap = pipe.metrics.snapshot()
        assert snap["storage_uploads"] == 1
        assert snap["storage_upload_failures"] == 0


# --------------------------------------------------------------------------
# 3. Upload failure: local file intact, failure counted, clean shutdown
# --------------------------------------------------------------------------
def test_upload_failure_keeps_local_file():
    with StubS3(status=500) as stub, tempfile.TemporaryDirectory() as tmp:
        pipe = make_pipeline(
            tmp,
            ceph_endpoint=stub.url,
            ceph_access_key="test-access-key",
            ceph_secret_key="test-secret-key",
        )
        pipe.start()
        for i in range(2):
            assert pipe.feed_bytes(build_frame(20 + i, 1.5, 2.5)) == 1
        assert pipe.flush_buffer() is True
        pipe.shutdown()  # must not raise despite the failed upload

        files = batch_files(tmp)
        assert len(files) == 1, "local batch file must survive a failed upload"
        assert count_rows_in(files) == 2
        assert len(stub.requests) == 1  # the attempt happened
        snap = pipe.metrics.snapshot()
        assert snap["storage_uploads"] == 0
        assert snap["storage_upload_failures"] == 1


# --------------------------------------------------------------------------
# Plain-python runner (same assertions when pytest is unavailable)
# --------------------------------------------------------------------------
ALL_TESTS = [
    test_storage_off_when_unconfigured,
    test_flush_uploads_exact_bytes,
    test_upload_failure_keeps_local_file,
]

if __name__ == "__main__":
    failures = 0
    for test in ALL_TESTS:
        t0 = time.time()
        try:
            test()
            print(f"PASS {test.__name__} ({time.time() - t0:.2f}s)")
        except Exception as e:  # noqa: BLE001 - report and continue
            failures += 1
            import traceback
            print(f"FAIL {test.__name__}: {e}")
            traceback.print_exc()
    print(f"\n{len(ALL_TESTS) - failures}/{len(ALL_TESTS)} tests passed")
    sys.exit(1 if failures else 0)

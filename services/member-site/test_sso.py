#!/usr/bin/env python3
"""Tests for the AWS SSO SAML flow (app_pkg/sso.py).

The fixtures below were generated with a throwaway RSA key and a
self-signed certificate (openssl + lxml for the reference
canonicalization): a complete, correctly signed SAMLResponse for a
request seeded as _testreq123, and an expired one for _testreq456.
The production verifier is pure stdlib; the generator cross-checked
its exclusive C14N byte-for-byte against lxml's before these
constants were baked in.
"""
import base64
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("MEMBERS_DB_PATH", "/tmp/test_sso_members.db")
os.environ.setdefault("CONTENT_DIR", "/tmp/test_sso_content")

from app_pkg import sso

CERT_DER_B64 = 'MIIDBzCCAe+gAwIBAgIUJ0ZFuU8s95oA+1ZzQ0WglTpE2mUwDQYJKoZIhvcNAQELBQAwEzERMA8GA1UEAwwIVGVzdCBJZFAwHhcNMjYxMjE3MDA0MzQ1WhcNMzYxMjE0MDA0MzQ1WjATMREwDwYDVQQDDAhUZXN0IElkUDCCASIwDQYJKoZIhvcNAQEBBQADggEPADCCAQoCggEBANM2aspYssM88yhA3JmKKFVYMPdTAOPU6b9/ZQh5HCaZpnlXmjT0QahCz4XX2H3fCn6umhIi3plkwxYzUJ3oc7U5oJs6oI6MUe5sO4bJWgxl22y5NX0Rf+76Rucoe9niTxAPViMKb8VGbUoxkbsXeggSQ3XULJtfnUvn6XlB4dOxTN3LrFf9shyPur+NGhA/QKNsCwFbltKtqXrq+gAoRPuj3sE1BTtMjWvo65xo2FNJ8bWzqZnCjbDjxqBrVj/0QM7asSTQiyONe/l2s92GLgHTK03fYFUJyF57MgX36OYYnjhU/uAZYhLd7A5pr25wJWwa7kAjpDMcDvR04RVYYrcCAwEAAaNTMFEwHQYDVR0OBBYEFDPllCgOHYNBTapIHHyg+DqzjF+hMB8GA1UdIwQYMBaAFDPllCgOHYNBTapIHHyg+DqzjF+hMA8GA1UdEwEB/wQFMAMBAf8wDQYJKoZIhvcNAQELBQADggEBABxifdBtGutD6wXD+lKi5pra/uAZxlKsoyq4NombNm1mI9pydrar5rwRoxnb5dtb6VjpXY6sCtR3Yfr/u3HcPtujIxM6DKl/MBHy6twQq5T46HjNxIWjF8OhdLZN1AZXQoZINtoOx9/IjiiIRYpYbuxDEzvSPnba1fLL6npVtss7Ohpwg3mKMQn44n6vBzEePbNlm1yuUsf1rczewN6r1P/xteRA7AssSc6yjs863v0Q3e6pveoXF3UCf1drnZAO1akhslAKZfTXFF8nIeEeksGzjnrMZZCI5iYzVQI6tlVn7Mgoic62mKc9co+pqcqxrtZR8sKcc1F8Sxooe2g4KXE='
RESPONSE_OK_B64 = 'PD94bWwgdmVyc2lvbj0nMS4wJyBlbmNvZGluZz0nVVRGLTgnPz4KPHNhbWxwOlJlc3BvbnNlIHhtbG5zOnNhbWxwPSJ1cm46b2FzaXM6bmFtZXM6dGM6U0FNTDoyLjA6cHJvdG9jb2wiIHhtbG5zOnNhbWw9InVybjpvYXNpczpuYW1lczp0YzpTQU1MOjIuMDphc3NlcnRpb24iIElEPSJfcmVzcDEiIFZlcnNpb249IjIuMCIgSXNzdWVJbnN0YW50PSIyMDI2LTA2LTAxVDAwOjAwOjAwWiIgRGVzdGluYXRpb249Imh0dHBzOi8vbWVtYmVycy45MTF0cmFuc2VkdS5uZXQvbWVtYmVycy9zc28vYWNzIiBJblJlc3BvbnNlVG89Il90ZXN0cmVxMTIzIj48c2FtbDpJc3N1ZXI+aHR0cHM6Ly9wb3J0YWwuc3NvLnVzLWVhc3QtMS5hbWF6b25hd3MuY29tL3NhbWwvYXNzZXJ0aW9uL1RFU1RBUFA8L3NhbWw6SXNzdWVyPjxzYW1scDpTdGF0dXM+PHNhbWxwOlN0YXR1c0NvZGUgVmFsdWU9InVybjpvYXNpczpuYW1lczp0YzpTQU1MOjIuMDpzdGF0dXM6U3VjY2VzcyIvPjwvc2FtbHA6U3RhdHVzPjxzYW1sOkFzc2VydGlvbiBJRD0iX2Fzc2VydDEiIFZlcnNpb249IjIuMCIgSXNzdWVJbnN0YW50PSIyMDI2LTA2LTAxVDAwOjAwOjAwWiI+PHNhbWw6SXNzdWVyPmh0dHBzOi8vcG9ydGFsLnNzby51cy1lYXN0LTEuYW1hem9uYXdzLmNvbS9zYW1sL2Fzc2VydGlvbi9URVNUQVBQPC9zYW1sOklzc3Vlcj48ZHM6U2lnbmF0dXJlIHhtbG5zOmRzPSJodHRwOi8vd3d3LnczLm9yZy8yMDAwLzA5L3htbGRzaWcjIj48ZHM6U2lnbmVkSW5mbz48ZHM6Q2Fub25pY2FsaXphdGlvbk1ldGhvZCBBbGdvcml0aG09Imh0dHA6Ly93d3cudzMub3JnLzIwMDEvMTAveG1sLWV4Yy1jMTRuIyIvPjxkczpTaWduYXR1cmVNZXRob2QgQWxnb3JpdGhtPSJodHRwOi8vd3d3LnczLm9yZy8yMDAxLzA0L3htbGRzaWctbW9yZSNyc2Etc2hhMjU2Ii8+PGRzOlJlZmVyZW5jZSBVUkk9IiNfYXNzZXJ0MSI+PGRzOlRyYW5zZm9ybXM+PGRzOlRyYW5zZm9ybSBBbGdvcml0aG09Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvMDkveG1sZHNpZyNlbnZlbG9wZWQtc2lnbmF0dXJlIi8+PGRzOlRyYW5zZm9ybSBBbGdvcml0aG09Imh0dHA6Ly93d3cudzMub3JnLzIwMDEvMTAveG1sLWV4Yy1jMTRuIyIvPjwvZHM6VHJhbnNmb3Jtcz48ZHM6RGlnZXN0TWV0aG9kIEFsZ29yaXRobT0iaHR0cDovL3d3dy53My5vcmcvMjAwMS8wNC94bWxlbmMtc2hhMjU2Ii8+PGRzOkRpZ2VzdFZhbHVlPlhWcXFTdlRKMHRkbjlsREhMS0N5TE9xY3pwTXl4VzBGM014a05NVWlWc1k9PC9kczpEaWdlc3RWYWx1ZT48L2RzOlJlZmVyZW5jZT48L2RzOlNpZ25lZEluZm8+PGRzOlNpZ25hdHVyZVZhbHVlPmo3TlgwWTZaRERzaWh5QTZIOWZiQTFpRWRBbG5iMlMwYXN5WUdGTUVuZW9GVDVPTm1rUWZ1eElUc0ZyN3JMc0lZOU0wVSsxK3NxajFtUzVZME1sdW5WTkxqbXg1TFNYWGd2eThTK0JUZG5sbGZRbi9HSG1CbEVnR3A1bC9ESlpHUG9oWUMxQkpsK09OeTAvS3MxZVBaaWZMNVpEMlEyeXZhZ3BWaTVIUlBJbkFYaGRnYUNCd09XTmNWRkxEaDg1MVNqM29KRkw5cHpqSmkzQ25WTTQvb1B4UnMwQS9pdHM4dEFGd0pWK045UUd3L29JZjBxdXVZc2U3b1A0dVhMT0Q2bmEvOTc4NGcydVcwSitUbmZZUHdOc2RsVE1DelRrSTRKM2kxbUhCaEd6ek5vQ00xcWZOeUg2WDJBanpGN2wwc1I1cXVQS1ZsNnY1TnhERTA0V2pYQT09PC9kczpTaWduYXR1cmVWYWx1ZT48L2RzOlNpZ25hdHVyZT48c2FtbDpTdWJqZWN0PjxzYW1sOk5hbWVJRCBGb3JtYXQ9InVybjpvYXNpczpuYW1lczp0YzpTQU1MOjEuMTpuYW1laWQtZm9ybWF0OmVtYWlsQWRkcmVzcyI+dGF5bG9yc3ByZWNoZXJAZ21haWwuY29tPC9zYW1sOk5hbWVJRD48c2FtbDpTdWJqZWN0Q29uZmlybWF0aW9uIE1ldGhvZD0idXJuOm9hc2lzOm5hbWVzOnRjOlNBTUw6Mi4wOmNtOmJlYXJlciI+PHNhbWw6U3ViamVjdENvbmZpcm1hdGlvbkRhdGEgSW5SZXNwb25zZVRvPSJfdGVzdHJlcTEyMyIgUmVjaXBpZW50PSJodHRwczovL21lbWJlcnMuOTExdHJhbnNlZHUubmV0L21lbWJlcnMvc3NvL2FjcyIgTm90T25PckFmdGVyPSIyMDM2LTAxLTAxVDAwOjAwOjAwWiIvPjwvc2FtbDpTdWJqZWN0Q29uZmlybWF0aW9uPjwvc2FtbDpTdWJqZWN0PjxzYW1sOkNvbmRpdGlvbnMgTm90QmVmb3JlPSIyMDI2LTAxLTAxVDAwOjAwOjAwWiIgTm90T25PckFmdGVyPSIyMDM2LTAxLTAxVDAwOjAwOjAwWiI+PHNhbWw6QXVkaWVuY2VSZXN0cmljdGlvbj48c2FtbDpBdWRpZW5jZT5odHRwczovL21lbWJlcnMuOTExdHJhbnNlZHUubmV0L21lbWJlcnMvc3NvL21ldGFkYXRhPC9zYW1sOkF1ZGllbmNlPjwvc2FtbDpBdWRpZW5jZVJlc3RyaWN0aW9uPjwvc2FtbDpDb25kaXRpb25zPjxzYW1sOkF0dHJpYnV0ZVN0YXRlbWVudD48c2FtbDpBdHRyaWJ1dGUgTmFtZT0iZW1haWwiIE5hbWVGb3JtYXQ9InVybjpvYXNpczpuYW1lczp0YzpTQU1MOjIuMDphdHRybmFtZS1mb3JtYXQ6YmFzaWMiPjxzYW1sOkF0dHJpYnV0ZVZhbHVlPnRheWxvcnNwcmVjaGVyQGdtYWlsLmNvbTwvc2FtbDpBdHRyaWJ1dGVWYWx1ZT48L3NhbWw6QXR0cmlidXRlPjwvc2FtbDpBdHRyaWJ1dGVTdGF0ZW1lbnQ+PC9zYW1sOkFzc2VydGlvbj48L3NhbWxwOlJlc3BvbnNlPg=='
RESPONSE_EXPIRED_B64 = 'PD94bWwgdmVyc2lvbj0nMS4wJyBlbmNvZGluZz0nVVRGLTgnPz4KPHNhbWxwOlJlc3BvbnNlIHhtbG5zOnNhbWxwPSJ1cm46b2FzaXM6bmFtZXM6dGM6U0FNTDoyLjA6cHJvdG9jb2wiIHhtbG5zOnNhbWw9InVybjpvYXNpczpuYW1lczp0YzpTQU1MOjIuMDphc3NlcnRpb24iIElEPSJfcmVzcDEiIFZlcnNpb249IjIuMCIgSXNzdWVJbnN0YW50PSIyMDI2LTA2LTAxVDAwOjAwOjAwWiIgRGVzdGluYXRpb249Imh0dHBzOi8vbWVtYmVycy45MTF0cmFuc2VkdS5uZXQvbWVtYmVycy9zc28vYWNzIiBJblJlc3BvbnNlVG89Il90ZXN0cmVxNDU2Ij48c2FtbDpJc3N1ZXI+aHR0cHM6Ly9wb3J0YWwuc3NvLnVzLWVhc3QtMS5hbWF6b25hd3MuY29tL3NhbWwvYXNzZXJ0aW9uL1RFU1RBUFA8L3NhbWw6SXNzdWVyPjxzYW1scDpTdGF0dXM+PHNhbWxwOlN0YXR1c0NvZGUgVmFsdWU9InVybjpvYXNpczpuYW1lczp0YzpTQU1MOjIuMDpzdGF0dXM6U3VjY2VzcyIvPjwvc2FtbHA6U3RhdHVzPjxzYW1sOkFzc2VydGlvbiBJRD0iX2Fzc2VydDEiIFZlcnNpb249IjIuMCIgSXNzdWVJbnN0YW50PSIyMDI2LTA2LTAxVDAwOjAwOjAwWiI+PHNhbWw6SXNzdWVyPmh0dHBzOi8vcG9ydGFsLnNzby51cy1lYXN0LTEuYW1hem9uYXdzLmNvbS9zYW1sL2Fzc2VydGlvbi9URVNUQVBQPC9zYW1sOklzc3Vlcj48ZHM6U2lnbmF0dXJlIHhtbG5zOmRzPSJodHRwOi8vd3d3LnczLm9yZy8yMDAwLzA5L3htbGRzaWcjIj48ZHM6U2lnbmVkSW5mbz48ZHM6Q2Fub25pY2FsaXphdGlvbk1ldGhvZCBBbGdvcml0aG09Imh0dHA6Ly93d3cudzMub3JnLzIwMDEvMTAveG1sLWV4Yy1jMTRuIyIvPjxkczpTaWduYXR1cmVNZXRob2QgQWxnb3JpdGhtPSJodHRwOi8vd3d3LnczLm9yZy8yMDAxLzA0L3htbGRzaWctbW9yZSNyc2Etc2hhMjU2Ii8+PGRzOlJlZmVyZW5jZSBVUkk9IiNfYXNzZXJ0MSI+PGRzOlRyYW5zZm9ybXM+PGRzOlRyYW5zZm9ybSBBbGdvcml0aG09Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvMDkveG1sZHNpZyNlbnZlbG9wZWQtc2lnbmF0dXJlIi8+PGRzOlRyYW5zZm9ybSBBbGdvcml0aG09Imh0dHA6Ly93d3cudzMub3JnLzIwMDEvMTAveG1sLWV4Yy1jMTRuIyIvPjwvZHM6VHJhbnNmb3Jtcz48ZHM6RGlnZXN0TWV0aG9kIEFsZ29yaXRobT0iaHR0cDovL3d3dy53My5vcmcvMjAwMS8wNC94bWxlbmMtc2hhMjU2Ii8+PGRzOkRpZ2VzdFZhbHVlPml1Z0dNSlBrSkxtMnZhZTI4b3RRUFVueG9kWTZheXlxaWVMdjRCQXJ2dlU9PC9kczpEaWdlc3RWYWx1ZT48L2RzOlJlZmVyZW5jZT48L2RzOlNpZ25lZEluZm8+PGRzOlNpZ25hdHVyZVZhbHVlPkFLR1NDeFZlT1ZMMVJjcVFaWFdlNUxYZ2V1VFg0YTNVa0hpNjUxWEc2TlluN3RaVWJaUnBBT09MUzVZN2JoYkZONHJKdVY1WUhuamZldnFSZlFmL1FVLzBDNC9yaG0vMXNJazJERWMrVnRkODdVTlZVNmxPYnBKOHhEVDRWaGoxaytzLzk4bjdDYTVnS3NvSi82K0J2eFNCcWJFWmNSVjdrQzhNMDFrUVlPd0RZSlJQNVR5OTJnaythYTdHYTFlUHJSbHhPVVRuUjlIZ2kxMDEwQzBTSVV0S25QRTlVNm5YUXNSbmdHaG05UUtqYTBTQzYwVytOS0FySGxTTm9CNEEvM2JNazA4N3hxOGNPRE81cXJLa3BYTlJvMW1lNVJtLytJdG1WcHJ2dmNQaHorWUR3MG1LdlAwaXplK0x1L3d6ZE9GS2VFckQrc1N3bHpyc2JyVDZsUT09PC9kczpTaWduYXR1cmVWYWx1ZT48L2RzOlNpZ25hdHVyZT48c2FtbDpTdWJqZWN0PjxzYW1sOk5hbWVJRCBGb3JtYXQ9InVybjpvYXNpczpuYW1lczp0YzpTQU1MOjEuMTpuYW1laWQtZm9ybWF0OmVtYWlsQWRkcmVzcyI+dGF5bG9yc3ByZWNoZXJAZ21haWwuY29tPC9zYW1sOk5hbWVJRD48c2FtbDpTdWJqZWN0Q29uZmlybWF0aW9uIE1ldGhvZD0idXJuOm9hc2lzOm5hbWVzOnRjOlNBTUw6Mi4wOmNtOmJlYXJlciI+PHNhbWw6U3ViamVjdENvbmZpcm1hdGlvbkRhdGEgSW5SZXNwb25zZVRvPSJfdGVzdHJlcTQ1NiIgUmVjaXBpZW50PSJodHRwczovL21lbWJlcnMuOTExdHJhbnNlZHUubmV0L21lbWJlcnMvc3NvL2FjcyIgTm90T25PckFmdGVyPSIyMDIwLTAxLTAxVDAwOjAwOjAwWiIvPjwvc2FtbDpTdWJqZWN0Q29uZmlybWF0aW9uPjwvc2FtbDpTdWJqZWN0PjxzYW1sOkNvbmRpdGlvbnMgTm90QmVmb3JlPSIyMDI2LTAxLTAxVDAwOjAwOjAwWiIgTm90T25PckFmdGVyPSIyMDIwLTAxLTAxVDAwOjAwOjAwWiI+PHNhbWw6QXVkaWVuY2VSZXN0cmljdGlvbj48c2FtbDpBdWRpZW5jZT5odHRwczovL21lbWJlcnMuOTExdHJhbnNlZHUubmV0L21lbWJlcnMvc3NvL21ldGFkYXRhPC9zYW1sOkF1ZGllbmNlPjwvc2FtbDpBdWRpZW5jZVJlc3RyaWN0aW9uPjwvc2FtbDpDb25kaXRpb25zPjxzYW1sOkF0dHJpYnV0ZVN0YXRlbWVudD48c2FtbDpBdHRyaWJ1dGUgTmFtZT0iZW1haWwiIE5hbWVGb3JtYXQ9InVybjpvYXNpczpuYW1lczp0YzpTQU1MOjIuMDphdHRybmFtZS1mb3JtYXQ6YmFzaWMiPjxzYW1sOkF0dHJpYnV0ZVZhbHVlPnRheWxvcnNwcmVjaGVyQGdtYWlsLmNvbTwvc2FtbDpBdHRyaWJ1dGVWYWx1ZT48L3NhbWw6QXR0cmlidXRlPjwvc2FtbDpBdHRyaWJ1dGVTdGF0ZW1lbnQ+PC9zYW1sOkFzc2VydGlvbj48L3NhbWxwOlJlc3BvbnNlPg=='

ENTITY_ID = "https://portal.sso.us-east-1.amazonaws.com/saml/assertion/TESTAPP"
SSO_URL = "https://portal.sso.us-east-1.amazonaws.com/saml/assertion/TESTAPP"


def _seed(state, request_id):
    sso._states[state] = {"request_id": request_id, "return": "", "at": int(time.time())}


def main():
    passed = failed = 0

    def check(name, fn):
        nonlocal passed, failed
        try:
            fn()
        except Exception as exc:
            failed += 1
            print(f"FAIL {name}: {exc!r}")
        else:
            passed += 1
            print(f"ok   {name}")

    sso._metadata_cache["doc"] = {
        "entity_id": ENTITY_ID,
        "sso_url": SSO_URL,
        "certs": [base64.b64decode(CERT_DER_B64)],
    }
    sso._metadata_cache["at"] = int(time.time())

    def happy():
        _seed("state-ok", "_testreq123")
        identity, ret = sso.finish(RESPONSE_OK_B64, "state-ok")
        assert identity["email"] == "taylorsprecher@gmail.com", identity
        assert ret == ""

    def tampered():
        _seed("state-tamper", "_testreq123")
        xml = base64.b64decode(RESPONSE_OK_B64).decode()
        forged = base64.b64encode(
            xml.replace("taylorsprecher@gmail.com", "mallory@example.com").encode()
        ).decode()
        try:
            sso.finish(forged, "state-tamper")
        except ValueError:
            return
        raise AssertionError("tampered assertion was accepted")

    def expired():
        _seed("state-expired", "_testreq456")
        try:
            sso.finish(RESPONSE_EXPIRED_B64, "state-expired")
        except ValueError:
            return
        raise AssertionError("expired assertion was accepted")

    def unknown_state():
        try:
            sso.finish(RESPONSE_OK_B64, "no-such-state")
        except ValueError:
            return
        raise AssertionError("unknown state was accepted")

    def state_single_use():
        _seed("state-once", "_testreq123")
        sso.finish(RESPONSE_OK_B64, "state-once")
        try:
            sso.finish(RESPONSE_OK_B64, "state-once")
        except ValueError:
            return
        raise AssertionError("state was reusable")

    def return_rules():
        assert sso.allowed_return("https://members.911transedu.net/members/desk")
        assert sso.allowed_return("https://evil.example.com/phish") is None
        assert sso.allowed_return("https://members.911transedu.net/other/") is None
        assert sso.allowed_return("") is None

    def begin_roundtrip():
        url = sso.begin("https://members.911transedu.net/members/desk")
        assert url.startswith(SSO_URL + "?SAMLRequest="), url[:80]
        assert len(sso._states) >= 1

    check("signed response logs the member in", happy)
    check("tampered assertion is rejected", tampered)
    check("expired assertion is rejected", expired)
    check("unknown state is rejected", unknown_state)
    check("state is single-use", state_single_use)
    check("return URL rules", return_rules)
    check("begin builds a redirect with a stored state", begin_roundtrip)

    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

"""AWS SSO sign-in — SAML 2.0 service provider for IAM Identity Center.

Taylor, 2026-12-16: "Build real AWS SSO into the site — AWS sign-in
actually logs you in and lands you back on the site."

The site is the SAML service provider for the "911transedu Member
Site" application in IAM Identity Center (AWS is the identity
provider; the application's Subject and "email" attribute both
carry the user's email). Flow:

  1. GET {BASE}/sso/login[?return=<url>] builds an AuthnRequest,
     remembers its ID server-side for 10 minutes, and 303s the
     browser to the Identity Center sign-in URL (HTTP-Redirect
     binding, deflated request).
  2. AWS signs the user in and POSTs a signed SAMLResponse to
     {BASE}/sso/acs.
  3. The ACS verifies the assertion's XML signature against the
     signing certificate in the IdP metadata (fetched from
     SSO_SAML_METADATA_URL and cached), checks issuer, audience,
     recipient, validity window and the InResponseTo request ID,
     and matches the email to a member account. routes.py turns
     that match into the site's normal session cookie and lands
     the user on the return URL: the member desk by default, or
     the site the click started from (allowed_return).

Everything is stdlib — the member site ships no dependencies — so
the XML parser (expat, namespace-processing off, which preserves
the prefixes canonicalization needs), the exclusive C14N
implementation, the X.509 RSA key extraction and the PKCS#1 v1.5
verification below are all hand-rolled for this module.

While SSO_SAML_METADATA_URL is unset, configured() is False and
the sign-in page's AWS button keeps linking straight to the AWS
access portal, exactly as it did before this module existed.
"""
import base64
import calendar
import hashlib
import secrets
import time
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
import xml.parsers.expat
import zlib
from xml.sax.saxutils import escape as _xml_escape

from .config import (
    BASE,
    PUBLIC_BASE_URL,
    SSO_EXTRA_RETURN_URL,
    SSO_SAML_ACS_URL,
    SSO_SAML_AUDIENCE,
    SSO_SAML_METADATA_URL,
)

_MD_NS = "urn:oasis:names:tc:SAML:2.0:metadata"
_DS_NS = "http://www.w3.org/2000/09/xmldsig#"

_STATE_TTL = 600
_SKEW = 120
_states = {}
_metadata_cache = {"at": 0, "doc": None}
_METADATA_TTL = 3600


def configured():
    return bool(SSO_SAML_METADATA_URL)


def allowed_return(url):
    """The URL if it is a permitted post-sign-in landing, else None.

    Permitted: anywhere on the member site itself, and the one
    configured extra return (the training site). Anything else is
    refused so the ACS can never be used as an open redirect.
    """
    if not url:
        return None
    if url.startswith(PUBLIC_BASE_URL + BASE + "/"):
        return url
    if SSO_EXTRA_RETURN_URL and url == SSO_EXTRA_RETURN_URL:
        return url
    return None


# ------------------------------------------------------------------
# IdP metadata (public document: sign-in URL, issuer, signing cert)
# ------------------------------------------------------------------
def _metadata():
    now = int(time.time())
    if _metadata_cache["doc"] and now - _metadata_cache["at"] < _METADATA_TTL:
        return _metadata_cache["doc"]
    with urllib.request.urlopen(SSO_SAML_METADATA_URL, timeout=10) as resp:
        root = ET.fromstring(resp.read())
    idp = root.find(f"{{{_MD_NS}}}IDPSSODescriptor")
    if idp is None:
        raise ValueError("metadata carries no IDPSSODescriptor")
    sso_url = ""
    for svc in idp.findall(f"{{{_MD_NS}}}SingleSignOnService"):
        if svc.get("Binding", "").endswith("HTTP-Redirect"):
            sso_url = svc.get("Location", "")
            break
    if not sso_url:
        svc = idp.find(f"{{{_MD_NS}}}SingleSignOnService")
        sso_url = svc.get("Location", "") if svc is not None else ""
    certs = []
    for kd in idp.findall(f"{{{_MD_NS}}}KeyDescriptor"):
        for cert_el in kd.iter(f"{{{_DS_NS}}}X509Certificate"):
            certs.append(base64.b64decode("".join(cert_el.itertext())))
    doc = {
        "entity_id": root.get("entityID", ""),
        "sso_url": sso_url,
        "certs": certs,
    }
    if not doc["entity_id"] or not doc["sso_url"] or not doc["certs"]:
        raise ValueError("metadata is incomplete")
    _metadata_cache["doc"] = doc
    _metadata_cache["at"] = now
    return doc


# ------------------------------------------------------------------
# Minimal DOM over expat (prefixes and attribute order preserved)
# ------------------------------------------------------------------
class _El:
    __slots__ = ("qname", "prefix", "local", "attrs", "content", "parent", "decls")

    def __init__(self, qname, attrs, parent):
        self.qname = qname
        if ":" in qname:
            self.prefix, self.local = qname.split(":", 1)
        else:
            self.prefix, self.local = "", qname
        self.attrs = attrs  # list of (qname, value), document order
        self.content = []  # _El or str, document order
        self.parent = parent
        self.decls = {}
        for name, value in attrs:
            if name == "xmlns":
                self.decls[""] = value
            elif name.startswith("xmlns:"):
                self.decls[name[6:]] = value

    def attr(self, name, default=""):
        for key, value in self.attrs:
            if key == name:
                return value
        return default

    def text(self):
        return "".join(item for item in self.content if isinstance(item, str))

    def children(self, local):
        return [
            item
            for item in self.content
            if isinstance(item, _El) and item.local == local
        ]

    def child(self, local):
        found = self.children(local)
        return found[0] if found else None

    def descendants(self, local):
        found = []
        for item in self.content:
            if isinstance(item, _El):
                if item.local == local:
                    found.append(item)
                found.extend(item.descendants(local))
        return found


def _parse_dom(xml_bytes):
    parser = xml.parsers.expat.ParserCreate()
    parser.ordered_attributes = True
    stack = []
    root = []

    def start(name, attrs):
        pairs = [(attrs[i], attrs[i + 1]) for i in range(0, len(attrs), 2)]
        el = _El(name, pairs, stack[-1] if stack else None)
        if stack:
            stack[-1].content.append(el)
        else:
            root.append(el)
        stack.append(el)

    def end(name):
        stack.pop()

    def chars(data):
        if stack:
            content = stack[-1].content
            if content and isinstance(content[-1], str):
                content[-1] += data
            else:
                content.append(data)

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = chars
    parser.Parse(xml_bytes, True)
    if not root:
        raise ValueError("empty XML document")
    return root[0]


def _in_scope(el):
    """Namespace prefix -> URI map in scope at el (document context)."""
    chain = []
    node = el
    while node is not None:
        chain.append(node)
        node = node.parent
    scope = {}
    for node in reversed(chain):
        scope.update(node.decls)
    return scope


# ------------------------------------------------------------------
# Exclusive XML canonicalization (xml-exc-c14n, no comments)
# ------------------------------------------------------------------
def _escape_attr(value):
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace('"', "&quot;")
        .replace("\t", "&#x9;")
        .replace("\n", "&#xA;")
        .replace("\r", "&#xD;")
    )


def _escape_text(value):
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("\r", "&#xD;")
    )


def _c14n(el, in_scope, rendered, prefix_list, apex, out):
    utilized = set()
    if el.prefix:
        utilized.add(el.prefix)
    elif in_scope.get(""):
        utilized.add("")
    plain_attrs = []
    for name, value in el.attrs:
        if name == "xmlns" or name.startswith("xmlns:"):
            continue
        plain_attrs.append((name, value))
        if ":" in name:
            prefix = name.split(":", 1)[0]
            if prefix != "xml":
                utilized.add(prefix)
    if apex and prefix_list:
        for prefix in prefix_list:
            key = "" if prefix == "#default" else prefix
            if key in in_scope:
                utilized.add(key)
    to_render = {}
    for prefix in utilized:
        if prefix == "xml":
            continue
        uri = in_scope.get(prefix)
        if uri is not None and rendered.get(prefix) != uri:
            to_render[prefix] = uri
    new_rendered = dict(rendered)
    new_rendered.update(to_render)
    out.append("<" + el.qname)
    for prefix in sorted(to_render):
        if prefix == "":
            out.append(' xmlns="' + _escape_attr(to_render[prefix]) + '"')
        else:
            out.append(" xmlns:" + prefix + '="' + _escape_attr(to_render[prefix]) + '"')

    def attr_key(item):
        name = item[0]
        if ":" in name:
            prefix, local = name.split(":", 1)
            return (in_scope.get(prefix, ""), local)
        return ("", name)

    for name, value in sorted(plain_attrs, key=attr_key):
        out.append(" " + name + '="' + _escape_attr(value) + '"')
    out.append(">")
    child_scope = dict(in_scope)
    child_scope.update(el.decls)
    for item in el.content:
        if isinstance(item, str):
            out.append(_escape_text(item))
        else:
            _c14n(item, child_scope, new_rendered, (), False, out)
    out.append("</" + el.qname + ">")


def _exc_c14n(el, prefix_list=()):
    out = []
    _c14n(el, _in_scope(el), {}, tuple(prefix_list), True, out)
    return "".join(out).encode("utf-8")


# ------------------------------------------------------------------
# RSA verification: X.509 key extraction + PKCS#1 v1.5 / SHA-256
# ------------------------------------------------------------------
def _read_tlv(buf, pos):
    tag = buf[pos]
    pos += 1
    if tag & 0x1F == 0x1F:
        raise ValueError("multi-byte DER tag not supported")
    first = buf[pos]
    pos += 1
    if first & 0x80:
        count = first & 0x7F
        length = int.from_bytes(buf[pos : pos + count], "big")
        pos += count
    else:
        length = first
    return tag, pos, pos + length, pos + length


def _der_children(buf, start, end):
    children = []
    pos = start
    while pos < end:
        tag, cs, ce, nxt = _read_tlv(buf, pos)
        children.append((tag, cs, ce))
        pos = nxt
    return children


_RSA_OID = bytes.fromhex("2a864886f70d010101")


def _rsa_from_cert(der):
    """(modulus, exponent) from an X.509 certificate's RSA key."""
    _, cs, ce, _ = _read_tlv(der, 0)
    top = _der_children(der, cs, ce)
    tbs = top[0]
    for tag, cs2, ce2 in _der_children(der, tbs[1], tbs[2]):
        if tag != 0x30:
            continue
        parts = _der_children(der, cs2, ce2)
        if len(parts) != 2 or parts[0][0] != 0x30:
            continue
        alg = _der_children(der, parts[0][1], parts[0][2])
        if not alg or alg[0][0] != 0x06:
            continue
        if der[alg[0][1] : alg[0][2]] != _RSA_OID:
            continue
        bit_string = der[parts[1][1] : parts[1][2]]
        inner = bit_string[1:]  # first byte: unused-bit count
        _, cs3, ce3, _ = _read_tlv(inner, 0)
        ints = _der_children(inner, cs3, ce3)
        n = int.from_bytes(inner[ints[0][1] : ints[0][2]], "big")
        e = int.from_bytes(inner[ints[1][1] : ints[1][2]], "big")
        return n, e
    raise ValueError("no RSA key in certificate")


_SHA256_DIGESTINFO = bytes.fromhex("3031300d060960864801650304020105000420")


def _rsa_sha256_verify(message, signature, n, e):
    if signature >= n:
        return False
    em = pow(signature, e, n).to_bytes((n.bit_length() + 7) // 8, "big")
    tail = _SHA256_DIGESTINFO + hashlib.sha256(message).digest()
    if not em.endswith(tail):
        return False
    head = em[: len(em) - len(tail)]
    if len(head) < 11 or head[0] != 0 or head[1] != 1 or head[-1] != 0:
        return False
    return all(b == 0xFF for b in head[2:-1])


def _prefix_list(el):
    if el is None:
        return ()
    for item in el.content:
        if isinstance(item, _El) and item.local == "InclusiveNamespaces":
            return tuple(item.attr("PrefixList").split())
    return ()


def _verify_signature(el, keys):
    """Verify the enveloped ds:Signature over el. Raises ValueError."""
    sig = el.child("Signature")
    if sig is None:
        raise ValueError("element is not signed")
    signed_info = sig.child("SignedInfo")
    if signed_info is None:
        raise ValueError("no SignedInfo")
    c14n_method = signed_info.child("CanonicalizationMethod")
    if c14n_method is None or "xml-exc-c14n" not in c14n_method.attr("Algorithm"):
        raise ValueError("unsupported canonicalization method")
    sig_method = signed_info.child("SignatureMethod")
    if sig_method is None or not sig_method.attr("Algorithm").endswith("rsa-sha256"):
        raise ValueError("unsupported signature method")
    reference = None
    for ref in signed_info.children("Reference"):
        if ref.attr("URI") == "#" + el.attr("ID"):
            reference = ref
            break
    if reference is None:
        raise ValueError("no reference to the signed element")
    digest_method = reference.child("DigestMethod")
    if digest_method is None or not digest_method.attr("Algorithm").endswith("sha256"):
        raise ValueError("unsupported digest method")
    digest_value = reference.child("DigestValue")
    if digest_value is None:
        raise ValueError("no DigestValue")
    digest_prefixes = ()
    enveloped = False
    transforms = reference.child("Transforms")
    if transforms is not None:
        for transform in transforms.children("Transform"):
            algorithm = transform.attr("Algorithm")
            if algorithm.endswith("enveloped-signature"):
                enveloped = True
            elif "xml-exc-c14n" in algorithm:
                digest_prefixes = _prefix_list(transform)
    if not enveloped:
        raise ValueError("enveloped-signature transform required")
    # Digest: canonicalize the element with its Signature removed.
    position = el.content.index(sig)
    del el.content[position]
    try:
        canon = _exc_c14n(el, digest_prefixes)
    finally:
        el.content.insert(position, sig)
    actual = base64.b64encode(hashlib.sha256(canon).digest()).decode("ascii")
    if not secrets.compare_digest(actual, digest_value.text().strip()):
        raise ValueError("digest mismatch")
    # Signature: canonicalize SignedInfo in its document context.
    si_canon = _exc_c14n(signed_info, _prefix_list(c14n_method))
    sig_value = sig.child("SignatureValue")
    if sig_value is None:
        raise ValueError("no SignatureValue")
    signature = int.from_bytes(base64.b64decode(sig_value.text()), "big")
    for n, e in keys:
        if _rsa_sha256_verify(si_canon, signature, n, e):
            return
    raise ValueError("signature did not verify")


# ------------------------------------------------------------------
# The flow
# ------------------------------------------------------------------
def begin(return_url):
    """Start a flow; returns the Identity Center sign-in URL."""
    meta = _metadata()
    request_id = "_" + uuid.uuid4().hex
    instant = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    request_xml = (
        '<samlp:AuthnRequest xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol" '
        'xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion" '
        f'ID="{request_id}" Version="2.0" IssueInstant="{instant}" '
        f'Destination="{_xml_escape(meta["sso_url"], {'"': "&quot;"})}" '
        f'AssertionConsumerServiceURL="{_xml_escape(SSO_SAML_ACS_URL, {'"': "&quot;"})}">'
        f"<saml:Issuer>{_xml_escape(SSO_SAML_AUDIENCE)}</saml:Issuer>"
        "</samlp:AuthnRequest>"
    )
    compressor = zlib.compressobj(9, zlib.DEFLATED, -15)
    deflated = compressor.compress(request_xml.encode("utf-8")) + compressor.flush()
    state = secrets.token_urlsafe(24)
    now = int(time.time())
    for old in [s for s, v in _states.items() if now - v["at"] > _STATE_TTL]:
        del _states[old]
    _states[state] = {
        "request_id": request_id,
        "return": allowed_return(return_url) or "",
        "at": now,
    }
    params = {
        "SAMLRequest": base64.b64encode(deflated).decode("ascii"),
        "RelayState": state,
    }
    return meta["sso_url"] + "?" + urllib.parse.urlencode(params)


def _parse_time(value):
    value = (value or "").strip()
    if "." in value:
        value = value.split(".", 1)[0] + "Z"
    return calendar.timegm(time.strptime(value, "%Y-%m-%dT%H:%M:%SZ"))


def finish(response_b64, relay_state):
    """Complete a flow; returns (identity, return_url).

    identity is {"email": ..., "name_id": ...}. Raises ValueError
    on any failure: unknown state, bad status, bad signature,
    wrong issuer/audience/recipient, expired assertion, or a
    response that does not answer our request.
    """
    entry = _states.pop(relay_state or "", None)
    if entry is None or int(time.time()) - entry["at"] > _STATE_TTL:
        raise ValueError("unknown or expired state")
    meta = _metadata()
    keys = [_rsa_from_cert(der) for der in meta["certs"]]
    root = _parse_dom(base64.b64decode(response_b64))
    status = root.descendants("StatusCode")
    if not status or not status[0].attr("Value").endswith(":Success"):
        raise ValueError("sign-in did not succeed")
    assertions = root.descendants("Assertion")
    if not assertions:
        raise ValueError("no assertion in response")
    assertion = assertions[0]
    _verify_signature(assertion, keys)
    response_sig = root.child("Signature")
    if response_sig is not None:
        _verify_signature(root, keys)
    issuer = assertion.child("Issuer")
    if issuer is None or issuer.text().strip() != meta["entity_id"]:
        raise ValueError("bad issuer")
    now = int(time.time())
    conditions = assertion.child("Conditions")
    if conditions is None:
        raise ValueError("no conditions")
    if _parse_time(conditions.attr("NotBefore")) > now + _SKEW:
        raise ValueError("assertion not yet valid")
    if _parse_time(conditions.attr("NotOnOrAfter")) <= now - _SKEW:
        raise ValueError("assertion expired")
    audiences = [
        node.text().strip()
        for node in conditions.descendants("Audience")
    ]
    if SSO_SAML_AUDIENCE not in audiences:
        raise ValueError("bad audience")
    confirmation = assertion.descendants("SubjectConfirmationData")
    if not confirmation:
        raise ValueError("no subject confirmation")
    data = confirmation[0]
    if data.attr("Recipient") != SSO_SAML_ACS_URL:
        raise ValueError("bad recipient")
    if data.attr("InResponseTo") != entry["request_id"]:
        raise ValueError("response does not answer our request")
    if _parse_time(data.attr("NotOnOrAfter")) <= now - _SKEW:
        raise ValueError("confirmation expired")
    email = ""
    for attr in assertion.descendants("Attribute"):
        if attr.attr("Name") == "email":
            value = attr.child("AttributeValue")
            if value is not None:
                email = value.text().strip()
            break
    name_id = ""
    name_el = assertion.descendants("NameID")
    if name_el:
        name_id = name_el[0].text().strip()
    if not email and "@" in name_id:
        email = name_id
    if not email:
        raise ValueError("no email in assertion")
    return {"email": email, "name_id": name_id}, entry["return"]

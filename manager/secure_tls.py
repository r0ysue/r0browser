"""Verified HTTPS for Manager and its shared runtime. Never change process-wide TLS."""

import ctypes
from functools import lru_cache
import os
import ssl
import sys
import time
from urllib import request
from urllib.error import URLError


class _CertContext(ctypes.Structure):
    # CERT_CONTEXT, owned by Crypt32 until CertFreeCertificateContext.
    _fields_ = [
        ('encoding', ctypes.c_uint32),
        ('encoded', ctypes.c_void_p),
        ('size', ctypes.c_uint32),
        ('info', ctypes.c_void_p),
        ('store', ctypes.c_void_p),
    ]


@lru_cache(maxsize=1)
def _crypt32():
    api = ctypes.WinDLL('crypt32.dll', winmode=0x800, use_last_error=True)  # System32 only
    pointer = ctypes.POINTER(_CertContext)
    api.CertCreateCertificateContext.argtypes = [ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32]
    api.CertCreateCertificateContext.restype = pointer
    api.CertVerifyTimeValidity.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    api.CertVerifyTimeValidity.restype = ctypes.c_long
    api.CertFreeCertificateContext.argtypes = [pointer]
    api.CertFreeCertificateContext.restype = ctypes.c_int
    return api


def _expired(der):
    api = _crypt32()
    cert = api.CertCreateCertificateContext(1, der, len(der))  # X509_ASN_ENCODING
    if not cert:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return api.CertVerifyTimeValidity(None, cert.contents.info) > 0
    finally:
        api.CertFreeCertificateContext(cert)


def _windows_certs():
    # Match CPython's server-auth usage filter. OpenSSL prefers local issuers
    # over the peer's chain, even when an old cross-sign has already expired.
    trusted, skipped = [], []
    for store in ('CA', 'ROOT'):
        for der, encoding, trust in ssl.enum_certificates(store):
            if encoding != 'x509_asn' or (trust is not True and ssl.Purpose.SERVER_AUTH.oid not in trust):
                continue
            if store == 'CA' and _expired(der):
                skipped.append(der)
            else:
                trusted.append(der)
    return b''.join(trusted), tuple(skipped)


def _context(certs=None):
    context = ssl.create_default_context(cadata=certs)
    if certs:
        # Explicit cadata suppresses both Windows stores and OpenSSL's paths.
        # Preserve the latter, including SSL_CERT_FILE and SSL_CERT_DIR.
        context.set_default_verify_paths()
    context.set_alpn_protocols(['http/1.1'])
    if context.post_handshake_auth is not None:
        context.post_handshake_auth = True
    return context


@lru_cache(maxsize=1)
def _cached_context(certs, minute):
    return _context(certs)


def client_context():
    """Return a read-only shared context and the local CAs excluded for diagnostics."""
    if sys.platform != 'win32':
        return _context(), ()
    try:
        certs, skipped = _windows_certs()
    except (OSError, AttributeError):
        # A store or CryptoAPI failure must still use the verified stdlib path.
        return _context(), ()
    paths = ssl.get_default_verify_paths()
    if not certs or paths.cafile or paths.capath or os.environ.get('SSLKEYLOGFILE'):
        return _context(certs or None), skipped
    # Recheck the stores and expiry on every connection. Removed trust must
    # take effect immediately, even within the same cache interval.
    return _cached_context(certs, int(time.monotonic() // 60)), skipped


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def https_opener():
    context, _ = client_context()
    return request.build_opener(_NoRedirect(), request.HTTPSHandler(context=context))


def open_request(req, *, timeout):
    if req.full_url.startswith('http://127.0.0.1:8088/'):
        return request.urlopen(req, timeout=timeout)  # Local development API only.
    if req.type != 'https':
        raise URLError('HTTPS required')
    # Never replay credentials or follow a downgrade. Downloads handle their
    # own allowlisted redirects one hop at a time.
    return https_opener().open(req, timeout=timeout)

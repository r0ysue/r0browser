"""Offline TLS regressions. All test keys and certificates are disposable."""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import ssl
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib import error, request

import network_check
import secure_tls

if sys.platform == 'win32':
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec


class PolicyTests(unittest.TestCase):
    def test_verified_defaults_and_no_automatic_redirect(self):
        opener = secure_tls.https_opener()
        handler = next(h for h in opener.handlers if isinstance(h, request.HTTPSHandler))
        baseline = ssl.create_default_context()
        context = handler._context
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_flags, baseline.verify_flags)
        self.assertGreaterEqual(context.minimum_version, baseline.minimum_version)
        redirect = next(h for h in opener.handlers if isinstance(h, request.HTTPRedirectHandler))
        req = request.Request('https://example.invalid/auth/login', data=b'fixture')
        for target in ('http://example.invalid', 'https://other.invalid'):
            self.assertIsNone(redirect.redirect_request(req, None, 302, '', {}, target))
        with self.assertRaises(error.URLError):
            secure_tls.open_request(request.Request('http://example.invalid'), timeout=1)

    def test_store_failure_stays_verified(self):
        with patch.object(secure_tls, '_windows_certs', side_effect=PermissionError):
            context, skipped = secure_tls.client_context()
        self.assertEqual(skipped, ())
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)

    def test_non_windows_uses_standard_trust(self):
        with patch.object(sys, 'platform', 'linux'), patch.object(secure_tls, '_windows_certs') as enum:
            context, skipped = secure_tls.client_context()
        enum.assert_not_called()
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertFalse(skipped)


def issue(name, key, issuer=None, *, ca=True, start=-30, end=30, signer=None):
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
    now = datetime.now(timezone.utc)
    parent, signing_key = issuer or (None, key)
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(parent.subject if parent else subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now + timedelta(days=start))
        .not_valid_after(now + timedelta(days=end))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(signing_key.public_key()), critical=False
        )
        .add_extension(
            x509.KeyUsage(True, False, False, False, False, ca, ca, False, False), critical=True
        )
    )
    if not ca:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), False)
    return builder.sign(signer or signing_key, hashes.SHA256())


def der(cert):
    return cert.public_bytes(serialization.Encoding.DER)


def entry(cert, trust=True):
    return der(cert), 'x509_asn', trust


@unittest.skipUnless(sys.platform == 'win32', 'Windows CA selection and Crypt32')
class WindowsHandshakeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root_key, ca_key, cls.key = [ec.generate_private_key(ec.SECP256R1()) for _ in range(3)]
        cls.root = issue('Test Root', root_key)
        root = cls.root, root_key
        cls.old = issue('Renewed CA', ca_key, root, end=-1)
        cls.current = issue('Renewed CA', ca_key, root)
        cls.issuer = cls.current, ca_key
        cls.leaf = issue('api.test', cls.key, cls.issuer, ca=False)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.stores = {'CA': [entry(self.old)], 'ROOT': [entry(self.root)]}
        self.enterContext(patch.object(ssl, 'enum_certificates', side_effect=self.stores.__getitem__))
        self.addCleanup(secure_tls._cached_context.cache_clear)

    def handshake(self, context, *, leaf=None, chain=None, host='api.test'):
        # The server has no access to the simulated Windows trust store.
        key = self.path / 'key.pem'
        key.write_bytes(self.key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ))
        certs = [leaf or self.leaf, *(chain if chain is not None else [self.current])]
        pem = self.path / 'chain.pem'
        pem.write_bytes(b''.join(c.public_bytes(serialization.Encoding.PEM) for c in certs))
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.load_cert_chain(pem, key)
        incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
        peer_in, peer_out = ssl.MemoryBIO(), ssl.MemoryBIO()
        client = context.wrap_bio(incoming, outgoing, server_hostname=host)
        peer = server.wrap_bio(peer_in, peer_out, server_side=True)
        for _ in range(10):
            try:
                client.do_handshake()
                return client
            except ssl.SSLWantReadError:
                peer_in.write(outgoing.read())
            try:
                peer.do_handshake()
            except ssl.SSLWantReadError:
                pass
            incoming.write(peer_out.read())
        self.fail('TLS handshake stalled')

    def test_stale_local_cross_sign_replaced_only_by_verified_chain(self):
        before = ssl.create_default_context()
        with self.assertRaises(ssl.SSLCertVerificationError) as failure:
            self.handshake(before)
        self.assertEqual(failure.exception.verify_code, 10)
        snapshot = {key: list(value) for key, value in self.stores.items()}
        context, skipped = secure_tls.client_context()
        self.assertEqual(skipped, (der(self.old),))
        self.assertEqual(self.handshake(context).getpeercert(True), der(self.leaf))
        self.assertEqual(self.stores, snapshot)
        self.assertNotIn(der(self.old), context.get_ca_certs(binary_form=True))
        self.assertIn(der(self.root), context.get_ca_certs(binary_form=True))
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.handshake(ssl.create_default_context())

    def test_keeps_valid_private_issuer_and_drops_removed_trust_immediately(self):
        self.stores['CA'].append(entry(self.current, {ssl.Purpose.SERVER_AUTH.oid}))
        context, skipped = secure_tls.client_context()
        self.assertEqual(skipped, (der(self.old),))
        self.handshake(context, chain=[])
        self.stores['CA'].clear()
        updated, _ = secure_tls.client_context()
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.handshake(updated, chain=[])
        self.handshake(updated)
        self.stores['ROOT'] = [entry(self.root, {ssl.Purpose.CLIENT_AUTH.oid})]
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.handshake(secure_tls.client_context()[0], chain=[self.current, self.root])

    def test_rejects_invalid_chains(self):
        context, _ = secure_tls.client_context()
        for case, options in [
            ('expired leaf', dict(end=-1)),
            ('future leaf', dict(start=1)),
            ('wrong signature', dict(signer=ec.generate_private_key(ec.SECP256R1()))),
        ]:
            leaf = issue('api.test', self.key, self.issuer, ca=False, **options)
            with self.subTest(case=case), self.assertRaises(ssl.SSLCertVerificationError):
                self.handshake(context, leaf=leaf)
        for options in [
            dict(host='other.test'),
            dict(chain=[self.old]),
            dict(chain=[]),
            dict(leaf=issue('api.test', self.key, ca=False), chain=[]),
        ]:
            with self.subTest(options=options), self.assertRaises(ssl.SSLCertVerificationError):
                self.handshake(context, **options)

    def test_expired_root_preserved_and_never_accepted(self):
        key = ec.generate_private_key(ec.SECP256R1())
        root = issue('Expired Root', key, end=-1)
        self.stores['ROOT'] = [entry(root)]
        leaf = issue('api.test', self.key, (root, key), ca=False)
        context, skipped = secure_tls.client_context()
        self.assertIn(der(root), context.get_ca_certs(binary_form=True))
        self.assertNotIn(der(root), skipped)
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.handshake(context, leaf=leaf, chain=[])

    def test_custom_ca_file_is_reloaded(self):
        path = self.path / 'custom.pem'
        self.stores['ROOT'] = [entry(issue('Other Root', self.key))]
        with patch.dict(os.environ, {'SSL_CERT_FILE': str(path)}):
            path.write_bytes(self.root.public_bytes(serialization.Encoding.PEM))
            self.handshake(secure_tls.client_context()[0])
            path.write_bytes(issue('Replacement', self.key).public_bytes(serialization.Encoding.PEM))
            with self.assertRaises(ssl.SSLCertVerificationError):
                self.handshake(secure_tls.client_context()[0])

    def test_diagnostics_do_not_disclose_unrelated_issuers(self):
        self.stores['CA'].append(entry(issue('Private company', self.key, end=-1)))
        context, skipped = secure_tls.client_context()
        result = network_check.Check()
        result.chain = network_check.read_chain(self.handshake(context), 'get_verified_chain', result)
        network_check.note_excluded_cas(result, skipped)
        self.assertIn('已排除同名旧证书    Renewed CA', result.report())
        self.assertNotIn('Private company', result.report())

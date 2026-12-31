"""Select a transport within the China account service, never an account region."""

import json
import queue
import re
import socket
import threading
import time
from http.client import HTTPException
from urllib import error, request

from secure_tls import open_request

MAINLAND = 'https://api.r0browser.com'
OVERSEAS = 'https://api-global.r0browser.com'
PROBE_TIMEOUT = 2.0
CACHE_SECONDS = 600

# Keep payments, mail, diagnostics, updates and download trust checks on the
# canonical origin. The overseas edge doesn't serve the full domestic API.
READ_ONLY = frozenset({
    'auth/cli/key-status', 'client/api-key-leases/validate', 'client/launch-check',
    'me', 'me/entitlement', 'me/api-keys/default', 'me/api-keys/default/validate',
    'me/api-keys/default/reveal', 'client/fingerprint-templates',
})
ROUTED = READ_ONLY | {
    'auth/login', 'auth/logout', 'auth/refresh', 'auth/cli/exchange', 'auth/cli/key-exchange',
    'client/register', 'client/instances', 'client/profiles/reserve',
    'client/profiles/reserve-sampled', 'client/fingerprints/generate',
    'client/fingerprints/generate-v2', 'client/fingerprints/generate-v3',
}


def uses_china_transport(path):
    # The reserve, confirm and cancel steps belong to the same profile flow.
    return path in ROUTED or re.fullmatch(
        r'client/profiles/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}/(?:confirm|cancel)', path
    ) is not None


def _network():
    # Never persist or log proxy URLs, which can contain credentials.
    try:
        return hash((tuple(sorted(request.getproxies().items())), tuple(socket.if_nameindex())))
    except (AttributeError, OSError, ValueError):
        return None


def _ready(origin):
    req = request.Request(origin + '/api/v1/public/ready', headers={'Accept': 'application/json'})
    try:
        with open_request(req, timeout=PROBE_TIMEOUT) as res:
            if res.status != 200 or res.headers.get_content_type() != 'application/json':
                return False
            body = res.read(4097)
            if len(body) > 4096:
                return False
            data = json.loads(body)
            checks = data.get('checks') if isinstance(data, dict) else None
            return (
                isinstance(checks, dict) and data.get('status') == 'ready'
                and checks.get('database') == 'ok' and checks.get('signing') == 'ok'
            )
    except error.HTTPError as exc:
        exc.close()
    except (OSError, HTTPException, ValueError, RecursionError):
        pass
    return False


def _race():
    results = queue.Queue()
    deadline = time.monotonic() + PROBE_TIMEOUT

    def probe(origin):
        results.put(origin if _ready(origin) else None)

    # A slow resolver must not delay the winning request or keep a CLI alive.
    # Late completions can only write to this race's private queue.
    for origin in (MAINLAND, OVERSEAS):
        try:
            threading.Thread(target=probe, args=(origin,), daemon=True).start()
        except RuntimeError:
            results.put(None)
    for _ in range(2):
        try:
            winner = results.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            break
        if winner:
            return winner
    return None


class ChinaTransport:
    """Owned and serialized by one CloudAccount. No credentials or disk cache."""

    def __init__(self):
        self.current = MAINLAND
        self.network = None
        self.refresh_at = 0

    def select(self):
        network = _network()
        if network != self.network or time.monotonic() >= self.refresh_at:
            winner = _race()
            self.network = network
            # Health probes may be blocked while the authenticated API works.
            self.current = winner or self.current
            self.refresh_at = time.monotonic() + (CACHE_SECONDS if winner else 30)
        return self.current

    def failover(self):
        self.current = OVERSEAS if self.current == MAINLAND else MAINLAND
        return self.current

"""Offline-tolerant cache of the cloud entitlement / launch check.

The manager asks the service before every launch. When the service cannot
answer, a launch may still proceed on the last answer it gave, as long as that
answer is not older than :data:`STALE_GRACE_SECONDS`.

Nothing secret is ever written. An entry is keyed by a SHA-256 digest of the
identity of the entitlement holder - the API key when one is known, the
installation id otherwise - so the file on disk cannot be used to recover the
API key, a token or a password. Only a whitelist of scalar entitlement fields
is kept, and any field whose name looks like a credential is dropped even if
the service ever starts to send one.

A denial is recorded, but a recorded denial is never usable: it stays a
denial for as long as it is in the cache.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

CACHE_NAME = 'entitlement-cache.json'
CACHE_VERSION = 1

# A recorded allow is called fresh for an hour. Freshness is what the
# diagnostics report, and what the offline fallback reports as "not stale".
FRESH_TTL_SECONDS = 60 * 60
# The total age a recorded allow may reach while the service cannot be
# reached. 24 hours is the window CloakBrowser uses for the same situation,
# and it is long enough for a working day without a network.
STALE_GRACE_SECONDS = 24 * 60 * 60
# How many identities are kept. One desktop holds one account, the bound only
# stops the file from growing when accounts are switched repeatedly.
MAX_ENTRIES = 8
MAX_REASON_LENGTH = 500

# The only entitlement fields that are kept. Everything else is dropped, so a
# field the service adds later cannot end up on disk.
ENTITLEMENT_FIELDS = (
    'workspace_id',
    'plan_id',
    'plan_name',
    'registration_trial',
    'expires_at',
    'next_expiry',
    'device_limit',
    'instance_limit',
    'base_instances',
    'extra_instances',
    'total_instances',
    'used_instances',
    'active_connections',
    'launch_enabled',
    'revoked',
    'active',
)
_CREDENTIAL_HINTS = ('key', 'token', 'secret', 'password', 'authorization', 'credential')


def key_digest(value):
    """Stable digest used as the cache key and file entry name.

    The value is the API key or another identity of the entitlement holder.
    Only this digest is written, never the value itself.
    """
    return hashlib.sha256(str(value or '').encode('utf-8')).hexdigest()


def _safe_entitlement(entitlement):
    if not isinstance(entitlement, dict):
        return {}
    kept = {}
    for field in ENTITLEMENT_FIELDS:
        if field not in entitlement:
            continue
        value = entitlement[field]
        if isinstance(value, (str, int, float, bool)) or value is None:
            kept[field] = value[:200] if isinstance(value, str) else value
    return kept


def _drop_credentials(entry):
    for field in list(entry):
        lowered = field.lower()
        if any(hint in lowered for hint in _CREDENTIAL_HINTS):
            entry.pop(field)
    return entry


def _int(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class EntitlementCache:
    """The recorded answers of the service, one entry per identity digest."""

    def __init__(self, data_dir):
        self.path = Path(data_dir) / CACHE_NAME

    def _read(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict) or data.get('version') != CACHE_VERSION:
            return {}
        entries = data.get('entries')
        return entries if isinstance(entries, dict) else {}

    def _write(self, entries):
        if len(entries) > MAX_ENTRIES:
            newest = sorted(entries.items(), key=lambda item: item[1].get('checked_at', 0))
            entries = dict(newest[-MAX_ENTRIES:])
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix('.tmp')
            temp.write_text(
                json.dumps({'version': CACHE_VERSION, 'entries': entries}, ensure_ascii=False),
                encoding='utf-8',
            )
            temp.replace(self.path)
        except OSError:
            # A cache that cannot be written must not break a launch that the
            # service itself allowed.
            return False
        return True

    def load(self, identity):
        """The recorded entry of an identity, or None when there is none."""
        entry = self._read().get(key_digest(identity))
        if not isinstance(entry, dict):
            return None
        return _drop_credentials(entry)

    def record(self, identity, *, allowed, entitlement=None, reason='', status=None, now=None):
        """Replace the entry of an identity with the answer just received."""
        entries = self._read()
        entries[key_digest(identity)] = _drop_credentials(
            {
                'allowed': bool(allowed),
                'checked_at': float(time.time() if now is None else now),
                'status': _int(status),
                'reason': str(reason or '')[:MAX_REASON_LENGTH],
                'entitlement': _safe_entitlement(entitlement),
            }
        )
        return self._write(entries)

    def record_allow(self, identity, entitlement=None, *, now=None):
        return self.record(identity, allowed=True, entitlement=entitlement, now=now)

    def record_denial(self, identity, reason='', status=None, *, now=None):
        return self.record(identity, allowed=False, reason=reason, status=status, now=now)

    def evaluate(self, identity, *, now=None):
        """Decide what a launch may do when the service cannot be reached.

        Returns a dict with a stable ``state``: ``missing``, ``denied``,
        ``fresh``, ``stale`` or ``expired``. Only ``fresh`` and ``stale`` are
        usable, and only for a recorded allow.
        """
        entry = self.load(identity)
        if entry is None:
            return {
                'state': 'missing',
                'usable': False,
                'allowed': False,
                'stale': False,
                'age_seconds': None,
                'entry': None,
            }
        current = float(time.time() if now is None else now)
        # A clock that moved backwards must not make an entry look older than
        # it is, so the age never goes below zero.
        age = max(0.0, current - float(entry.get('checked_at') or 0.0))
        if not entry.get('allowed'):
            return {
                'state': 'denied',
                'usable': False,
                'allowed': False,
                'stale': False,
                'age_seconds': age,
                'entry': entry,
            }
        if age > STALE_GRACE_SECONDS:
            return {
                'state': 'expired',
                'usable': False,
                'allowed': True,
                'stale': True,
                'age_seconds': age,
                'entry': entry,
            }
        stale = age > FRESH_TTL_SECONDS
        return {
            'state': 'stale' if stale else 'fresh',
            'usable': True,
            'allowed': True,
            'stale': stale,
            'age_seconds': age,
            'entry': entry,
        }

    def clear(self):
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            return False
        return True

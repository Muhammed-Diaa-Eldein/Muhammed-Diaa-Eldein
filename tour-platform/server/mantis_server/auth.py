"""Passwords, signed sessions, and a brake on password guessing."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time

# scrypt cost. 2**15 with r=8 needs about 32 MB and a tenth of a second per try.
_N, _R, _P, _LEN = 2 ** 15, 8, 1, 32
_MAXMEM = 128 * 1024 * 1024
MIN_PASSWORD = 8


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=_N, r=_R, p=_P, dklen=_LEN, maxmem=_MAXMEM)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        kind, n, r, p, salt, digest = stored.split("$")
        if kind != "scrypt":
            return False
        salt, digest = _unb64(salt), _unb64(digest)
        found = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=int(n), r=int(r), p=int(p),
                               dklen=len(digest), maxmem=_MAXMEM)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(found, digest)


# Checked when the email is unknown, so a wrong email takes as long as a wrong password.
_DUMMY = hash_password(secrets.token_urlsafe(16))


def waste_time(password: str) -> None:
    verify_password(password, _DUMMY)


def new_password() -> str:
    """A password to hand to an owner: easy to read aloud, about 77 bits."""
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"      # no l, i, o, 0, 1
    groups = ["".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(4)]
    return "-".join(groups)


class Signer:
    """Makes and reads session tokens. The same token is the cookie and the phone app's bearer token."""

    def __init__(self, key: bytes):
        self._key = key

    def _sign(self, body: str) -> str:
        return _b64(hmac.new(self._key, body.encode("ascii"), hashlib.sha256).digest())

    def make(self, user_id: int, version: int, days: float) -> str:
        payload = {"u": user_id, "v": version, "e": int(time.time() + days * 86400), "n": secrets.token_hex(4)}
        body = _b64(json.dumps(payload, separators=(",", ":")).encode("ascii"))
        return f"{body}.{self._sign(body)}"

    def read(self, token: str) -> dict | None:
        """The payload, or None when the token is forged, damaged or out of date."""
        try:
            body, signature = token.split(".")
            if not hmac.compare_digest(signature, self._sign(body)):
                return None
            payload = json.loads(_unb64(body))
            if not isinstance(payload, dict) or payload["e"] < time.time():
                return None
            int(payload["u"]), int(payload["v"])
            return payload
        except (ValueError, KeyError, TypeError, UnicodeError):
            return None


class LoginBrake:
    """Counts wrong passwords per email and per address, and makes guessers wait."""

    def __init__(self, tries: int, tries_per_address: int, window: float):
        self.limits = {"email": tries, "address": tries_per_address}
        self.window = window
        self._failures: dict[tuple[str, str], list[float]] = {}
        self._lock = threading.Lock()

    def wait_seconds(self, email: str, address: str) -> int:
        """How long this sign-in must wait. 0 means it may go ahead."""
        now = time.time()
        wait = 0.0
        with self._lock:
            for key in (("email", email), ("address", address)):
                recent = [t for t in self._failures.get(key, []) if now - t < self.window]
                if recent:
                    self._failures[key] = recent
                else:
                    self._failures.pop(key, None)
                if len(recent) >= self.limits[key[0]]:
                    wait = max(wait, recent[0] + self.window - now)
        return int(wait) + 1 if wait > 0 else 0

    def failed(self, email: str, address: str) -> None:
        now = time.time()
        with self._lock:
            if len(self._failures) > 50_000:          # a flood of made-up emails must not eat the memory
                self._failures.clear()
            self._failures.setdefault(("email", email), []).append(now)
            self._failures.setdefault(("address", address), []).append(now)

    def succeeded(self, email: str) -> None:
        with self._lock:
            self._failures.pop(("email", email), None)

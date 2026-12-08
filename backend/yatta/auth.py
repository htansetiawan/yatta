"""Access keys and session cookies (standard library only).

Opening https://<host>/?key=<key> once, or typing the key on the sign-in page,
gives that browser a signed session cookie valid for 30 days. There are two
keys:

* the owner key, which sees and can change everything, and
* an optional guest key for reviewers, who see the curated slice described in
  ``yatta.showcase``.

    python -m yatta.auth                    # new random owner key
    python -m yatta.auth --key XYZ          # use your own owner key
    python -m yatta.auth --guest            # new random guest key
    python -m yatta.auth --guest --key XYZ  # use your own guest key
    python -m yatta.auth --no-guest         # remove the guest key

A new owner key signs every browser out and removes the guest key. A new guest
key, or --no-guest, signs every guest out; owner sessions stay signed in.

Key hashes (scrypt) and the session-signing secret live in
``settings.auth_file`` (default ~/.config/yatta/auth.json, mode 600), outside
the repository.
"""

import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
from pathlib import Path

from yatta.config import settings

AUTH_FILE = settings.auth_file
COOKIE = "yatta_session"
SESSION_SECONDS = 30 * 24 * 3600
SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}
OWNER, GUEST = "owner", "guest"


def hash_password(password: str, salt: bytes | None = None) -> dict:
    """Hashes a key with scrypt; returns hex ``{"salt": ..., "hash": ...}``.

    The salt is random unless ``salt`` is given.
    """
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **SCRYPT)
    return {"salt": salt.hex(), "hash": digest.hex()}


def verify_password(password: str, record: dict) -> bool:
    """Tells whether ``password`` matches a record from ``hash_password``."""
    digest = hashlib.scrypt(
        password.encode(), salt=bytes.fromhex(record["salt"]), **SCRYPT
    )
    return hmac.compare_digest(digest.hex(), record["hash"])


def make_token(
    secret: str,
    now: float | None = None,
    lifetime: int = SESSION_SECONDS,
    role: str = OWNER,
    scope: str = "",
) -> str:
    """Signs a session that expires after ``lifetime`` seconds.

    Owner tokens are ``<expires>.<signature>``. Guest tokens are
    ``<expires>.guest.<signature>`` and also sign ``scope`` (the guest key's
    salt), so replacing or removing the guest key ends every guest session.
    """
    expires = int((now or time.time()) + lifetime)
    head = str(expires) if role == OWNER else f"{expires}.{role}"
    message = head if role == OWNER else f"{head}.{scope}"
    signature = hmac.new(
        bytes.fromhex(secret), message.encode(), hashlib.sha256
    ).digest()
    return f"{head}.{base64.urlsafe_b64encode(signature).decode().rstrip('=')}"


def verify_token(
    secret: str,
    token: str,
    now: float | None = None,
    guest_scope: str | None = None,
) -> str | None:
    """Returns the role of a genuine, unexpired token, else None.

    The role is ``OWNER`` or ``GUEST``; guest tokens are valid only while
    ``guest_scope`` (the guest key's salt) matches the one they were signed
    with.
    """
    try:
        expires, rest = token.split(".", 1)
        role, _, _ = rest.rpartition(".")
        role = role or OWNER
        if role not in (OWNER, GUEST) or (role == GUEST and not guest_scope):
            return None
        expected = make_token(
            secret,
            now=int(expires) - SESSION_SECONDS,
            role=role,
            scope=guest_scope or "",
        )
        if hmac.compare_digest(expected, token) and int(expires) > (
            now or time.time()
        ):
            return role
    except (ValueError, AttributeError):
        pass
    return None


def guest_scope(config: dict) -> str | None:
    """Returns the guest key's salt, which guest tokens sign, or None."""
    return (config.get("guest") or {}).get("salt")


def role_for_key(key: str, config: dict) -> str | None:
    """Returns the role a typed key unlocks: ``OWNER``, ``GUEST`` or None."""
    if verify_password(key, config["password"]):
        return OWNER
    if config.get("guest") and verify_password(key, config["guest"]):
        return GUEST
    return None


def client_id(request) -> str:
    """Returns the client's IP address, which failed logins are counted by.

    Behind the Cloudflare tunnel every request comes from 127.0.0.1, so
    Cloudflare's ``CF-Connecting-IP`` header comes first.
    """
    return request.headers.get("cf-connecting-ip") or (
        request.client.host if request.client else "?"
    )


def session_role(request) -> str | None:
    """Returns the role of this request's session cookie, or None."""
    config = load()
    token = request.cookies.get(COOKIE)
    if not (config and token):
        return None
    return verify_token(
        config["secret"], token, guest_scope=guest_scope(config)
    )


def is_https(request) -> bool:
    """Tells whether the browser reached us over HTTPS, directly or via a proxy.

    Behind a Cloudflare tunnel or another reverse proxy the server itself sees
    plain HTTP, so the proxy's headers decide.
    """
    headers = request.headers
    return (
        request.url.scheme == "https"
        or headers.get("x-forwarded-proto", "").split(",")[0].strip() == "https"
        or '"https"' in headers.get("cf-visitor", "")
    )


def set_session(response, request, config: dict, role: str = OWNER) -> None:
    """Sets the signed session cookie for ``role`` on ``response``.

    The cookie is marked Secure whenever the browser used HTTPS, so it still
    works on a plain-HTTP address such as http://localhost or a LAN IP.
    """
    secure = is_https(request)
    token = make_token(
        config["secret"], role=role, scope=guest_scope(config) or ""
    )
    response.set_cookie(
        COOKIE,
        token,
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )


def load(path=None) -> dict | None:
    """Reads the key file; None if it is missing or unreadable."""
    path = path or AUTH_FILE
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def _write(config, path):
    path = Path(path or AUTH_FILE)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(config))
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def save_password(password: str, path=None) -> None:
    """Stores a new owner key and a fresh signing secret.

    This signs every browser out and drops the guest key.
    """
    _write(
        {"password": hash_password(password), "secret": secrets.token_hex(32)},
        path,
    )


def save_guest_key(password: str | None, path=None) -> None:
    """Sets the guest key, or removes it when ``password`` is None.

    Guest sessions end; owner sessions are kept.

    Raises:
        ValueError: There is no owner key yet.
    """
    config = load(path)
    if not config:
        raise ValueError("set the owner key first: python -m yatta.auth")
    config.pop("guest", None)
    if password is not None:
        config["guest"] = hash_password(password)
    _write(config, path)


class Throttle:
    """Counts failed logins per client to slow down key guessing."""

    def __init__(self, limit=10, window=900):
        """Blocks a client after ``limit`` failures in ``window`` seconds."""
        self.limit, self.window, self.failures = limit, window, {}

    def blocked(self, client: str, now: float | None = None) -> bool:
        """Tells whether ``client`` has used up its attempts for now."""
        now = now or time.time()
        recent = [
            t for t in self.failures.get(client, []) if now - t < self.window
        ]
        self.failures[client] = recent
        return len(recent) >= self.limit

    def fail(self, client: str, now: float | None = None) -> None:
        """Records a failed login by ``client``."""
        self.failures.setdefault(client, []).append(now or time.time())


def main() -> None:
    """Sets or removes a key from the command line; see the module docstring."""
    parser = argparse.ArgumentParser(
        description="Create or set the Yatta access keys."
    )
    parser.add_argument(
        "--key", help="use this key instead of a random one (8+ characters)"
    )
    parser.add_argument("--host", default=settings.canonical_host)
    role = parser.add_mutually_exclusive_group()
    role.add_argument(
        "--guest",
        action="store_true",
        help="set the guest key instead of the owner key",
    )
    role.add_argument(
        "--no-guest", action="store_true", help="remove the guest key"
    )
    args = parser.parse_args()
    if args.no_guest:
        save_guest_key(None)
        print(
            f"Guest key removed (saved to {AUTH_FILE}; guests are signed out)"
        )
        return
    key = args.key or secrets.token_urlsafe(9)
    if len(key) < 8:
        sys.exit("Use at least 8 characters.")
    if args.guest:
        try:
            save_guest_key(key)
        except ValueError as error:
            sys.exit(str(error))
        note = "guests are signed out; owner sessions are kept"
    else:
        save_password(key)
        note = "every browser is signed out"
    who = "Guest" if args.guest else "Owner"
    print(
        f"{who} key: {key}\n"
        f"Link: https://{args.host}/?key={key}\n"
        f"(saved to {AUTH_FILE}; {note})"
    )


if __name__ == "__main__":
    main()

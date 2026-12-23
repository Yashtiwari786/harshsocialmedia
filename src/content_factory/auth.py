"""Localhost dashboard authentication (PBKDF2-SHA256 + HMAC-SHA256 session tokens).

Uses Python stdlib only. On first run, creates `data/secrets/dashboard_auth.json`
(gitignored) with a random password unless DASHBOARD_PASSWORD is set in the environment.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path
from typing import Any

SESSION_COOKIE_NAME = "cf_session"
SESSION_TTL_SEC = 60 * 60 * 24  # 24 hours


class AuthStore:
    def __init__(self, auth_file: str | Path = "data/secrets/dashboard_auth.json") -> None:
        self.auth_file = Path(auth_file)
        self._ensure_initialized()

    def _hash_password(self, password: str, salt_hex: str) -> str:
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 200_000)
        return dk.hex()

    def _ensure_initialized(self) -> None:
        if self.auth_file.exists():
            return
        self.auth_file.parent.mkdir(parents=True, exist_ok=True)
        username = os.environ.get("DASHBOARD_USER", "admin").strip() or "admin"
        raw_pw = os.environ.get("DASHBOARD_PASSWORD", "").strip()
        generated = False
        if not raw_pw:
            raw_pw = secrets.token_urlsafe(12)
            generated = True

        salt_hex = secrets.token_hex(16)
        payload: dict[str, Any] = {
            "username": username,
            "salt": salt_hex,
            "password_hash": self._hash_password(raw_pw, salt_hex),
            "signing_secret": secrets.token_hex(32),
            "generated_password_hint": raw_pw if generated else None,
        }
        self.auth_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _load(self) -> dict[str, Any]:
        return json.loads(self.auth_file.read_text(encoding="utf-8"))

    def set_credentials(self, username: str, password: str) -> None:
        data = self._load()
        salt_hex = secrets.token_hex(16)
        data["username"] = username.strip()
        data["salt"] = salt_hex
        data["password_hash"] = self._hash_password(password, salt_hex)
        data["generated_password_hint"] = None
        self.auth_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def verify_credentials(self, username: str, password: str) -> bool:
        data = self._load()
        if not hmac.compare_digest(username.strip(), data.get("username", "")):
            return False
        expected = data.get("password_hash", "")
        actual = self._hash_password(password, data.get("salt", ""))
        return hmac.compare_digest(actual, expected)

    def create_session_token(self, username: str) -> str:
        data = self._load()
        secret = bytes.fromhex(data["signing_secret"])
        exp = int(time.time()) + SESSION_TTL_SEC
        payload = base64.urlsafe_b64encode(json.dumps({"u": username, "exp": exp}).encode("utf-8")).decode("ascii").rstrip("=")
        sig = hmac.new(secret, payload.encode("ascii"), hashlib.sha256).hexdigest()
        return f"{payload}.{sig}"

    def verify_session_token(self, token: str | None) -> str | None:
        if not token or "." not in token:
            return None
        payload, sig = token.split(".", 1)
        try:
            data = self._load()
            secret = bytes.fromhex(data["signing_secret"])
            expected_sig = hmac.new(secret, payload.encode("ascii"), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(sig, expected_sig):
                return None
            padded = payload + "=" * (-len(payload) % 4)
            decoded = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
            if int(decoded.get("exp", 0)) < int(time.time()):
                return None
            return str(decoded.get("u"))
        except Exception:
            return None

    def username(self) -> str:
        return str(self._load().get("username", "admin"))

    def initial_password_hint(self) -> str | None:
        val = self._load().get("generated_password_hint")
        return str(val) if val else None

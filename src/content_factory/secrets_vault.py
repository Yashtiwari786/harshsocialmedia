"""Encrypted local OAuth token vault using Fernet (AES-128-CBC + HMAC).

Stores the encryption key in `data/secrets/vault.key` and encrypted credentials
in `data/secrets/oauth_tokens.enc` (both gitignored). Never commits plaintext secrets.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet


class TokenVault:
    def __init__(
        self,
        vault_path: str | Path = "data/secrets/oauth_tokens.enc",
        key_path: str | Path = "data/secrets/vault.key",
    ) -> None:
        self.vault_path = Path(vault_path)
        self.key_path = Path(key_path)
        self.vault_path.parent.mkdir(parents=True, exist_ok=True)
        self._fernet = Fernet(self._load_or_create_key())

    def _load_or_create_key(self) -> bytes:
        env_key = os.environ.get("CF_VAULT_KEY", "").strip()
        if env_key:
            return env_key.encode("ascii")
        if self.key_path.exists():
            return self.key_path.read_bytes().strip()
        key = Fernet.generate_key()
        self.key_path.write_bytes(key)
        return key

    def _read_all(self) -> dict[str, dict[str, Any]]:
        if not self.vault_path.exists():
            return {}
        encrypted = self.vault_path.read_bytes()
        if not encrypted:
            return {}
        raw = self._fernet.decrypt(encrypted).decode("utf-8")
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}

    def _write_all(self, data: dict[str, dict[str, Any]]) -> None:
        payload = json.dumps(data, indent=2).encode("utf-8")
        encrypted = self._fernet.encrypt(payload)
        self.vault_path.write_bytes(encrypted)

    def set_platform(self, platform: str, credentials: dict[str, Any]) -> None:
        data = self._read_all()
        data[platform.lower()] = {
            **credentials,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        self._write_all(data)

    def get_platform(self, platform: str) -> dict[str, Any] | None:
        return self._read_all().get(platform.lower())

    def delete_platform(self, platform: str) -> None:
        data = self._read_all()
        data.pop(platform.lower(), None)
        self._write_all(data)

    def token_status(self, platform: str, warn_days: int = 7) -> dict[str, Any]:
        creds = self.get_platform(platform)
        if not creds or not creds.get("access_token"):
            return {"platform": platform, "configured": False, "warning": "Not configured"}
        expires_raw = creds.get("expires_at")
        if not expires_raw:
            return {"platform": platform, "configured": True, "expires_at": None, "warning": None}
        try:
            exp = datetime.fromisoformat(str(expires_raw).replace("Z", "+00:00"))
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            now = datetime.now(timezone.utc)
            if exp <= now:
                return {
                    "platform": platform,
                    "configured": True,
                    "expires_at": exp.isoformat(),
                    "expired": True,
                    "warning": f"{platform} token expired on {exp.date().isoformat()}. Reconnect OAuth.",
                }
            if exp <= now + timedelta(days=warn_days):
                return {
                    "platform": platform,
                    "configured": True,
                    "expires_at": exp.isoformat(),
                    "expired": False,
                    "warning": f"{platform} token expires soon ({exp.date().isoformat()}).",
                }
            return {
                "platform": platform,
                "configured": True,
                "expires_at": exp.isoformat(),
                "expired": False,
                "warning": None,
            }
        except Exception:
            return {
                "platform": platform,
                "configured": True,
                "expires_at": str(expires_raw),
                "warning": "Could not parse token expiry timestamp.",
            }

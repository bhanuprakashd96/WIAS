from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken

from .config import settings


def _etld_plus_1(url_or_host: str) -> str:
    raw = (url_or_host or "").strip().lower()
    host = (urlparse(raw).hostname or raw) if "://" in raw else raw
    host = host.split(":")[0].strip(".")
    if not host:
        return "default"
    parts = [p for p in host.split(".") if p]
    if len(parts) <= 2:
        clean = ".".join(parts)
    elif len(parts[-1]) == 2 and parts[-2] in {"co", "com", "org", "net", "gov", "edu"} and len(parts) >= 3:
        clean = ".".join(parts[-3:])
    else:
        clean = ".".join(parts[-2:])
    return re.sub(r"[^a-z0-9._-]", "_", clean) or "default"


def _safe_scope(scope: str | None) -> str:
    clean = re.sub(r"[^A-Za-z0-9_-]", "_", (scope or "default").strip())
    return clean[:80] or "default"


class AuthVault:
    """Fernet-encrypted Playwright storage_state vault (zero plaintext persistence)."""

    def _fernet(self) -> Fernet:
        raw_key = (getattr(settings, "wis_auth_fernet_key", "") or os.environ.get("WIS_AUTH_FERNET_KEY", "")).strip()
        if raw_key:
            key = raw_key.encode("utf-8")
            return Fernet(key)

        key_path = Path(settings.data_dir) / ".auth_key"
        key_path.parent.mkdir(parents=True, exist_ok=True)
        if key_path.is_file():
            key = key_path.read_bytes().strip()
            if key:
                return Fernet(key)
        key = Fernet.generate_key()
        key_path.write_bytes(key)
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
        return Fernet(key)

    def state_path(self, domain_or_url: str, scope: str = "default") -> Path:
        root = Path(settings.data_dir) / "auth_states" / _safe_scope(scope)
        root.mkdir(parents=True, exist_ok=True)
        return root / f"{_etld_plus_1(domain_or_url)}.enc"

    def save_storage_state(self, domain_or_url: str, storage_state: dict[str, Any], scope: str = "default") -> Path:
        payload = json.dumps(storage_state, ensure_ascii=False).encode("utf-8")
        token = self._fernet().encrypt(payload)
        path = self.state_path(domain_or_url, scope=scope)
        path.write_bytes(token)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return path

    def load_storage_state(self, domain_or_url: str, scope: str = "default") -> dict[str, Any] | None:
        path = self.state_path(domain_or_url, scope=scope)
        if not path.is_file():
            return None
        try:
            raw = self._fernet().decrypt(path.read_bytes())
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else None
        except (InvalidToken, ValueError, OSError):
            return None

    def list_domains(self, scope: str = "default") -> list[str]:
        root = Path(settings.data_dir) / "auth_states" / _safe_scope(scope)
        if not root.is_dir():
            return []
        return sorted(p.stem for p in root.glob("*.enc"))

    def delete_storage_state(self, domain_or_url: str, scope: str = "default") -> bool:
        path = self.state_path(domain_or_url, scope=scope)
        if path.is_file():
            path.unlink()
            return True
        return False


auth_vault = AuthVault()

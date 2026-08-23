"""Mode-0600 development key vault.

This is deliberately replaceable: production should provide the same interface
from KMS/HSM/Vault instead of copying this local-file implementation.
"""

from __future__ import annotations

import json
import os
import secrets
import threading
from pathlib import Path

from .crypto import generate_secret
from .util import b64url_decode, b64url_encode, new_id


class FileKeyVault:
    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory).expanduser().resolve()
        self.authority_path = self.directory / "authority.key"
        self.agent_keys_path = self.directory / "agent-keys.json"
        self.admin_token_path = self.directory / "admin.token"
        self._lock = threading.RLock()

    def initialize(self) -> dict[str, str]:
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            self.directory.chmod(0o700)
        except OSError:
            pass
        if not self.authority_path.exists():
            self._atomic_write(self.authority_path, b64url_encode(generate_secret()) + "\n")
        if not self.agent_keys_path.exists():
            self._atomic_write(self.agent_keys_path, "{}\n")
        if not self.admin_token_path.exists():
            self._atomic_write(self.admin_token_path, secrets.token_urlsafe(32) + "\n")
        return {
            "directory": str(self.directory),
            "authority_key": str(self.authority_path),
            "agent_keys": str(self.agent_keys_path),
            "admin_token": str(self.admin_token_path),
        }

    def _atomic_write(self, path: Path, content: str) -> None:
        temporary = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
        temporary.write_text(content, encoding="utf-8")
        try:
            temporary.chmod(0o600)
        except OSError:
            pass
        os.replace(temporary, path)
        try:
            path.chmod(0o600)
        except OSError:
            pass

    def authority_secret(self) -> bytes:
        self.initialize()
        return b64url_decode(self.authority_path.read_text(encoding="utf-8").strip())

    def admin_token(self) -> str:
        self.initialize()
        return self.admin_token_path.read_text(encoding="utf-8").strip()

    def agent_keys(self) -> dict[str, bytes]:
        self.initialize()
        raw = json.loads(self.agent_keys_path.read_text(encoding="utf-8"))
        return {key_id: b64url_decode(value) for key_id, value in raw.items()}

    def provision_agent_key(self) -> tuple[str, bytes]:
        self.initialize()
        with self._lock:
            raw = json.loads(self.agent_keys_path.read_text(encoding="utf-8"))
            key_id = new_id("key")
            secret = generate_secret()
            raw[key_id] = b64url_encode(secret)
            self._atomic_write(
                self.agent_keys_path,
                json.dumps(raw, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
            )
        return key_id, secret

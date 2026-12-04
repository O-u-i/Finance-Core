"""Local server key for owner-only access token retrieval."""
from __future__ import annotations

from base64 import urlsafe_b64encode
import hmac
import os
from pathlib import Path
import secrets
import stat


def reveal_key(path: Path, *, create: bool = False) -> bytes | None:
    # Only issuance may create the key; never read or overwrite an existing linked/invalid file.
    try:
        if create:
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, 'wb') as file:
                    file.write(secrets.token_bytes(32))
                    file.flush()
                    os.fsync(file.fileno())
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, 'st_file_attributes', 0) & 0x400
                or (os.name != 'nt' and info.st_mode & 0o077) or info.st_size != 32):
            return None
        key = path.read_bytes()
    except OSError:
        return None
    return key if len(key) == 32 else None


def recoverable_secret(key: bytes, token_id: str, prefix: str) -> str:
    # Preserve the existing token shape and digest lookup; neither secret nor key goes in SQLite.
    value = hmac.digest(key, f'finance-core/access-token/v1/{prefix}/{token_id}'.encode('ascii'), 'sha256')
    return prefix + urlsafe_b64encode(value).decode('ascii').rstrip('=')

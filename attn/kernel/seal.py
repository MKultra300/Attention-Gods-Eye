"""Locked files for the backup folder. Each file has its own key, made from the backup key, a fresh salt and the file's name.

The content is cut into pieces of 1 MiB. Every piece carries its number and whether it is the last one, so a file that was
cut short, reordered or renamed does not open. The backup key itself is locked with the owner's passphrase.
"""
from __future__ import annotations

import os
from pathlib import Path
from secrets import token_hex
from typing import BinaryIO, Callable, Iterable, Iterator

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .errors import Invalid

MAGIC = b"ATTNLCK1"
PIECE = 1 << 20


def _aead(key: bytes, salt: bytes, name: str) -> AESGCM:
    return AESGCM(HKDF(SHA256(), 32, salt, b"attn backup file: " + name.encode()).derive(key))


def _nonce(i: int, last: bool) -> bytes:
    return i.to_bytes(11, "big") + (b"\1" if last else b"\0")


def pieces(f: BinaryIO) -> Iterator[bytes]:
    while b := f.read(PIECE):
        yield b


def lock(key: bytes, name: str, content: Iterable[bytes], path: Path) -> int:
    """Write the locked file beside its target, flush it to disk, then swap it in. Returns its size."""
    path, salt = Path(path), os.urandom(16)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".{path.name}.{token_hex(6)}.part")
    a, i, held = _aead(key, salt, name), 0, b""
    try:
        with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(MAGIC + salt)
            for b in content:
                held += b
                while len(held) > PIECE:  # one piece is always held back, because the last one is marked
                    f.write(a.encrypt(_nonce(i, False), held[:PIECE], None))
                    held, i = held[PIECE:], i + 1
            f.write(a.encrypt(_nonce(i, True), held, None))
            f.flush()
            os.fsync(f.fileno())
        size = part.stat().st_size
        os.replace(part, path)
        d = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(d)
        finally:
            os.close(d)
        return size
    finally:
        part.unlink(missing_ok=True)


def unlock(key: bytes, name: str, path: Path) -> Iterator[bytes]:
    """Yield the content piece by piece. A damaged file raises before its damaged piece is handed out, and callers use nothing until the end."""
    with open(path, "rb") as f:
        head = f.read(len(MAGIC) + 16)
        if len(head) != len(MAGIC) + 16 or not head.startswith(MAGIC):
            raise Invalid("This is not a backup file.", "backup_damaged")
        a, i, cur = _aead(key, head[len(MAGIC):], name), 0, f.read(PIECE + 16)
        while True:
            nxt = f.read(PIECE + 16)
            try:
                yield a.decrypt(_nonce(i, not nxt), cur, None)
            except InvalidTag:
                raise Invalid("This backup file is damaged or incomplete.", "backup_damaged") from None
            if not nxt:
                return
            cur, i = nxt, i + 1


def wrap(key: bytes, phrase: str, kdf: Callable[[str, bytes, int], bytes], n: int) -> dict:
    """Lock the backup key with the passphrase. Only this small record is readable without it."""
    salt, nonce = os.urandom(16), os.urandom(12)
    return {"kdf": "scrypt", "n": n, "salt": salt.hex(), "nonce": nonce.hex(),
            "key": AESGCM(kdf(phrase, salt, n)).encrypt(nonce, key, b"attn backup key").hex()}


def unwrap(w: dict, phrase: str, kdf: Callable[[str, bytes, int], bytes]) -> bytes | None:
    """The backup key, or None when the passphrase is wrong."""
    if w.get("kdf") != "scrypt" or not 2 ** 10 <= int(w["n"]) <= 2 ** 20:
        raise Invalid("This backup is locked in a way this version does not know.", "backup_unknown")
    try:
        return AESGCM(kdf(phrase, bytes.fromhex(w["salt"]), int(w["n"]))).decrypt(bytes.fromhex(w["nonce"]), bytes.fromhex(w["key"]), b"attn backup key")
    except InvalidTag:
        return None

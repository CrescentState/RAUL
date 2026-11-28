"""Encrypted conversation records, durable action journal, and lossless cold storage."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import sqlite3
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

FORMAT_VERSION = b"RAUL-ARCHIVE-001"
SCRYPT_N, SCRYPT_R, SCRYPT_P = 131072, 8, 1
KEY_SIZE, SALT_SIZE = 32, 16
_VERIFIER = "raul-archive-verifier-v1"


class ArchiveError(RuntimeError):
    """Archive unavailable, damaged, locked, or unable to commit."""


def _derive_key(password: bytes, salt: bytes) -> bytes:
    return Scrypt(n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, salt=salt, length=KEY_SIZE).derive(password)


def _encrypt(key: bytes, record_id: str, plaintext: bytes) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(
        nonce, plaintext, FORMAT_VERSION + b"\0" + record_id.encode()
    )


def _decrypt(key: bytes, record_id: str, blob: bytes) -> bytes:
    return AESGCM(key).decrypt(blob[:12], blob[12:], FORMAT_VERSION + b"\0" + record_id.encode())


class ConversationArchive:
    def __init__(
        self,
        path: Path,
        *,
        passphrase: Callable[[], str] | None = None,
        key: bytes | None = None,
        audit=None,
    ) -> None:
        self._audit = audit
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        self.path.chmod(0o600)
        self._key = key
        self._active: dict[str, str] = {}
        self._last_compact = None
        self._conn = sqlite3.connect(str(path))
        self._conn.execute("PRAGMA auto_vacuum=INCREMENTAL")
        self._conn.execute("PRAGMA secure_delete=ON")
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=FULL")
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS archive_meta (key TEXT PRIMARY KEY,value BLOB NOT NULL)"
        )
        self._conn.execute("""CREATE TABLE IF NOT EXISTS archive_records (
            record_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, kind TEXT NOT NULL,
            tool TEXT, tool_args TEXT, payload BLOB NOT NULL,
            outcome TEXT, created_at TEXT NOT NULL,
            turn_id TEXT)""")
        columns = {r[1] for r in self._conn.execute("PRAGMA table_info(archive_records)")}
        if "turn_id" not in columns:
            self._conn.execute("ALTER TABLE archive_records ADD COLUMN turn_id TEXT")
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS private_notes ("
            "note_id TEXT PRIMARY KEY, note BLOB NOT NULL, created_at TEXT NOT NULL)"
        )
        self._conn.commit()

    def _event(self, operation, correlation="archive"):
        if self._audit is not None:
            self._audit.record_archive_operation(
                correlation_id=correlation, operation=operation, outcome="completed"
            )

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def close(self):
        self._key = None
        self._conn.close()

    def _meta(self, key):
        row = self._conn.execute("SELECT value FROM archive_meta WHERE key=?", (key,)).fetchone()
        return bytes(row[0]) if row else None

    def _set_meta(self, key, value):
        self._conn.execute("INSERT OR REPLACE INTO archive_meta VALUES (?,?)", (key, value))

    @property
    def initialized(self):
        return self._meta(b"verifier") is not None

    @property
    def keyring_identity(self):
        """Bind a remembered key to this archive and its current key generation."""
        if not self.initialized:
            return None
        return hashlib.sha256(
            str(self.path.resolve()).encode() + b"\0" + self._meta(b"verifier")
        ).hexdigest()

    def unlock_key(self, key):
        try:
            if self._meta(b"format_version") != FORMAT_VERSION:
                raise ValueError("Unsupported format")
            # Older derivations must still pass through passphrase unlock for upgrading.
            parameters = [
                self._meta(("kdf_" + name).encode()) for name in ("n", "r", "p", "length")
            ]
            if parameters != [str(SCRYPT_N).encode(), b"8", b"1", b"32"]:
                raise ValueError("Passphrase upgrade required")
            if _decrypt(key, _VERIFIER, self._meta(b"verifier")) != _VERIFIER.encode():
                raise ValueError("Invalid verifier")
            self._key = key
            self._migrate()
            self._event("unlock")
        except Exception as exc:
            self._key = None
            raise ArchiveError("Remembered archive key is invalid; use the passphrase") from exc

    def export_key(self):
        if self._key is None:
            raise ArchiveError("Archive is locked")
        return self._key

    def setup(self, passphrase):
        if (
            self.initialized
            or not passphrase
            or self._conn.execute("SELECT COUNT(*) FROM archive_records").fetchone()[0]
        ):
            raise ArchiveError("Archive already initialized or passphrase is empty")
        salt = os.urandom(SALT_SIZE)
        self._key = _derive_key(passphrase.encode(), salt)
        with self._conn:
            for key, value in {
                "format_version": FORMAT_VERSION,
                "kdf_salt": salt,
                "kdf_n": str(SCRYPT_N).encode(),
                "kdf_r": b"8",
                "kdf_p": b"1",
                "kdf_length": b"32",
                "verifier": _encrypt(self._key, _VERIFIER, _VERIFIER.encode()),
            }.items():
                self._set_meta(key.encode(), value)

        self._event("setup")

    def unlock(self, passphrase):
        try:
            if not self.initialized:
                raise ArchiveError("archive has not been initialised")
            if self._meta(b"format_version") != FORMAT_VERSION:
                raise ArchiveError("Unsupported archive format")
            n, r, p, length = [
                int(self._meta(("kdf_" + k).encode())) for k in ("n", "r", "p", "length")
            ]
            if n not in (16384, 131072) or (r, p, length) != (8, 1, 32):
                raise ArchiveError("Unsupported archive key parameters")
            key = Scrypt(n=n, r=r, p=p, length=length, salt=self._meta(b"kdf_salt")).derive(
                passphrase.encode()
            )
            if _decrypt(key, _VERIFIER, self._meta(b"verifier")) != _VERIFIER.encode():
                raise ArchiveError("Invalid archive verifier")
            self._key = key
            self._migrate()
            if n < SCRYPT_N:
                self._upgrade_key(passphrase)
            self._event("unlock")
        except Exception as exc:
            self._key = None
            raise ArchiveError("Archive unlock/integrity check failed; no reset performed") from exc

    def _upgrade_key(self, passphrase):
        salt = os.urandom(SALT_SIZE)
        key = _derive_key(passphrase.encode(), salt)
        rows = self._conn.execute("SELECT record_id,payload FROM archive_records").fetchall()
        with self._conn:
            for rid, payload in rows:
                plain = _decrypt(self._key, rid, payload)
                self._conn.execute(
                    "UPDATE archive_records SET payload=? WHERE record_id=?",
                    (_encrypt(key, rid, plain), rid),
                )
            self._set_meta(b"kdf_n", str(SCRYPT_N).encode())
            self._set_meta(b"kdf_salt", salt)
            self._set_meta(b"verifier", _encrypt(key, _VERIFIER, _VERIFIER.encode()))
        self._key = key

    def _migrate(self):
        # Authenticate and preserve old payloads before removing legacy plaintext columns.
        rows = self._conn.execute(
            "SELECT record_id,tool_args,outcome,payload,kind FROM archive_records"
        ).fetchall()
        with self._conn:
            for rid, args, outcome, payload, kind in rows:
                if kind == "compacted":
                    continue
                data = json.loads(_decrypt(self._key, rid, payload))
                if args:
                    data["args"] = json.loads(args)
                if outcome and outcome.startswith("{"):
                    data["outcome"] = json.loads(outcome)
                status = (
                    "unknown"
                    if outcome == "pending"
                    else (self._status(data["outcome"]) if "outcome" in data else outcome)
                )
                self._conn.execute(
                    "UPDATE archive_records SET payload=?,tool_args=NULL,outcome=? "
                    "WHERE record_id=?",
                    (_encrypt(self._key, rid, json.dumps(data).encode()), status, rid),
                )
        if any(args or (outcome and outcome.startswith("{")) for _, args, outcome, _, _ in rows):
            self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            self._conn.execute("VACUUM")
            self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    @staticmethod
    def _status(outcome):
        return (
            "denied"
            if not outcome.get("approved", True)
            else ("completed" if outcome.get("ok") else "failed")
        )

    def _private_key(self, purpose: str) -> bytes:
        hk = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=purpose.encode())
        return hk.derive(self._key + b"\0" + purpose.encode())

    def put_private_note(self, text: str) -> str:
        if self._key is None:
            raise ArchiveError("Archive is locked")
        note_id = uuid.uuid4().hex
        sealed = _encrypt(self._private_key("notes"), note_id, text.encode())
        with self._conn:
            self._conn.execute(
                "INSERT INTO private_notes (note_id, note, created_at) VALUES (?, ?, ?)",
                (note_id, sealed, datetime.now(UTC).isoformat()),
            )
        return note_id

    def private_notes(self, limit: int = 50) -> list[dict]:
        if self._key is None:
            raise ArchiveError("Archive is locked")
        rows = self._conn.execute(
            "SELECT note_id, note, created_at FROM private_notes ORDER BY created_at DESC LIMIT ?",
            (max(1, int(limit)),),
        ).fetchall()
        notes = []
        for note_id, sealed, created in rows:
            plain = _decrypt(self._private_key("notes"), note_id, sealed)
            notes.append({"note_id": note_id, "text": plain.decode(), "created_at": created})
        return notes

    def private_note(self, note_id: str) -> dict | None:
        if self._key is None:
            raise ArchiveError("Archive is locked")
        row = self._conn.execute(
            "SELECT note_id, note, created_at FROM private_notes WHERE note_id = ?", (note_id,)
        ).fetchone()
        if row is None:
            return None
        plain = _decrypt(self._private_key("notes"), note_id, bytes(row[1]))
        return {"note_id": note_id, "text": plain.decode(), "created_at": row[2]}

    def update_private_note(self, note_id: str, text: str) -> bool:
        if self._key is None:
            raise ArchiveError("Archive is locked")
        row = self._conn.execute(
            "SELECT note FROM private_notes WHERE note_id = ?", (note_id,)
        ).fetchone()
        if row is None:
            return False
        with self._conn:
            self._conn.execute(
                "UPDATE private_notes SET note=?, created_at=? WHERE note_id=?",
                (
                    _encrypt(self._private_key("notes"), note_id, text.encode()),
                    datetime.now(UTC).isoformat(),
                    note_id,
                ),
            )
        return True

    def private_stats(self) -> dict:
        return {"notes": self._conn.execute("SELECT COUNT(*) FROM private_notes").fetchone()[0]}

    def migrate_private_notes(self, source: Path, *, keep_source: bool = False) -> dict:
        if self._key is None:
            raise ArchiveError("Archive is locked")
        source = Path(source)
        if not source.is_file():
            return {
                "source": source.name,
                "migrated": False,
                "skipped": True,
                "notes": len(self.private_notes()),
            }
        raw = source.read_bytes()
        lines = [line for line in raw.decode("utf-8").splitlines() if line.strip()]
        migrated = json.loads(self._meta(b"private_migration") or b"null") or {}
        if migrated.get("source") == source.name and migrated.get("migrated"):
            return {
                "source": source.name,
                "migrated": True,
                "skipped": True,
                "notes": len(self.private_notes()),
            }
        stored = 0
        for line in lines:
            note_id = self.put_private_note(line)
            row = self._conn.execute(
                "SELECT note FROM private_notes WHERE note_id = ?", (note_id,)
            ).fetchone()
            plain = _decrypt(self._private_key("notes"), note_id, bytes(row[0])).decode()
            if plain != line:
                raise ArchiveError("Private note verification failed")
            stored += 1
        state = {"source": source.name, "migrated": True, "notes": len(self.private_notes())}
        self._set_meta(b"private_migration", json.dumps(state).encode())
        if not keep_source:
            source.unlink(missing_ok=True)
        return {"source": source.name, "migrated": True, "skipped": False, "stored": stored}

    def _write(self, session, kind, data, *, tool=None, outcome=None, turn_id=None):
        if self._key is None:
            raise ArchiveError("Archive is locked")
        rid = uuid.uuid4().hex
        turn_id = turn_id or self._active.get(session, rid)
        try:
            with self._conn:
                self._conn.execute(
                    "INSERT INTO archive_records VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        rid,
                        session,
                        kind,
                        tool,
                        None,
                        _encrypt(self._key, rid, json.dumps(data).encode()),
                        outcome,
                        datetime.now(UTC).isoformat(),
                        turn_id,
                    ),
                )
        except sqlite3.Error as exc:
            raise ArchiveError("Archive commit failed; execution stopped") from exc
        self._event(kind, turn_id)
        return rid

    def commit_user_request(self, session_id, text, turn_id=None):
        self._active[session_id] = turn_id or uuid.uuid4().hex
        return self._write(session_id, "user_request", {"text": text})

    def commit_answer(self, session_id, text):
        record_id = self._write(session_id, "answer", {"text": text})
        self._active.pop(session_id, None)
        return record_id

    def begin_tool(self, session_id, tool, args):
        return self._write(
            session_id, "tool_intended", {"tool": tool, "args": args}, tool=tool, outcome="pending"
        )

    def complete_tool(self, record_id, outcome):
        row = self._conn.execute(
            "SELECT payload FROM archive_records WHERE record_id=?", (record_id,)
        ).fetchone()
        if not row or self._key is None:
            raise ArchiveError("Archive tool journal unavailable")
        data = json.loads(_decrypt(self._key, record_id, row[0]))
        data["outcome"] = outcome
        try:
            with self._conn:
                self._conn.execute(
                    "UPDATE archive_records SET payload=?,outcome=? WHERE record_id=?",
                    (
                        _encrypt(self._key, record_id, json.dumps(data).encode()),
                        self._status(outcome),
                        record_id,
                    ),
                )
        except sqlite3.Error as exc:
            raise ArchiveError(
                "Outcome could not be saved; execution outcome is uncertain"
            ) from exc

        self._event("tool_outcome", record_id)

    def sessions(self):
        return [
            r[0]
            for r in self._conn.execute(
                "SELECT DISTINCT session_id FROM archive_records ORDER BY session_id"
            )
        ]

    def turns(self, session_id):
        if self._key is None:
            raise ArchiveError("Archive is locked")
        records = []
        for rid, kind, tool, _args, payload, outcome, created, tid in self._conn.execute(
            "SELECT record_id,kind,tool,tool_args,payload,outcome,created_at,turn_id "
            "FROM archive_records WHERE session_id=? ORDER BY created_at,rowid",
            (session_id,),
        ):
            raw = _decrypt(self._key, rid, payload)
            if kind == "compacted":
                records.extend(json.loads(gzip.decompress(raw)))
                continue
            data = json.loads(raw)
            records.append(
                {
                    "record_id": rid,
                    "session_id": session_id,
                    "turn_id": tid,
                    "kind": kind,
                    "tool": tool,
                    "tool_args": data.get("args"),
                    "outcome": data.get("outcome", {"status": outcome} if outcome else None),
                    "created_at": created,
                    "data": data,
                }
            )
        self._event("read", session_id)
        return sorted(records, key=lambda r: r["created_at"])

    def compact_session(self, session_id, older_than_days, now):
        cutoff = (now - timedelta(days=older_than_days)).isoformat()
        rows = self._conn.execute(
            "SELECT record_id,turn_id,kind,created_at,outcome "
            "FROM archive_records WHERE session_id=?",
            (session_id,),
        ).fetchall()
        groups = {}
        for row in rows:
            if row[2] != "compacted":
                groups.setdefault(row[1], []).append(row)
        ids = {
            row[0]
            for group in groups.values()
            if all(r[3] < cutoff and r[4] != "pending" for r in group)
            and any(r[2] == "answer" for r in group)
            for row in group
        }
        if not ids:
            return {"session_id": session_id, "removed": 0, "compacted": False, "saved_bytes": 0}
        records = [r for r in self.turns(session_id) if r["record_id"] in ids]
        raw = json.dumps(records).encode()
        compressed = gzip.compress(raw, compresslevel=9)
        if len(compressed) >= len(raw):
            return {"session_id": session_id, "removed": 0, "compacted": False, "saved_bytes": 0}
        before = sum(
            len(payload)
            for rid, payload in self._conn.execute(
                "SELECT record_id,payload FROM archive_records WHERE session_id=?", (session_id,)
            )
            if rid in ids
        )
        rid = uuid.uuid4().hex
        sealed = _encrypt(self._key, rid, compressed)
        if gzip.decompress(_decrypt(self._key, rid, sealed)) != raw:
            raise ArchiveError("Compaction verification failed")
        if len(sealed) >= before:
            return {"session_id": session_id, "removed": 0, "compacted": False, "saved_bytes": 0}
        with self._conn:
            self._conn.execute(
                "INSERT INTO archive_records VALUES (?,?,?,?,?,?,?,?,?)",
                (rid, session_id, "compacted", None, None, sealed, None, now.isoformat(), None),
            )
            self._conn.executemany(
                "DELETE FROM archive_records WHERE record_id=?", [(i,) for i in ids]
            )
        self._conn.execute("PRAGMA incremental_vacuum")
        self._event("compaction", session_id)
        return {
            "session_id": session_id,
            "removed": len(ids),
            "compacted": True,
            "saved_bytes": max(0, before - len(sealed)),
        }

    def compact_due(self, now=None):
        now = now or datetime.now(UTC)
        if self._last_compact == now.date():
            return []
        result = [self.compact_session(s, 30, now) for s in self.sessions()]
        self._last_compact = now.date()
        return result

    def delete_session(self, session_id):
        with self._conn:
            count = self._conn.execute(
                "DELETE FROM archive_records WHERE session_id=?", (session_id,)
            ).rowcount
        self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self._event("delete", session_id)
        return count

    def stats(self):
        result = dict(self._conn.execute("SELECT kind,COUNT(*) FROM archive_records GROUP BY kind"))
        return {**result, "sessions": len(self.sessions()), "bytes": self.path.stat().st_size}

"""Shared archive unlock policy; interfaces supply masked input and notices."""

from . import keyring
from .archive import ArchiveError


def unlock_archive(archive, *, passphrase, confirmation, notify=lambda _text: None):
    if archive.initialized:
        available, key = keyring.request("get", archive.keyring_identity)
        if available and key:
            try:
                archive.unlock_key(key)
            except ArchiveError:
                pass
            else:
                archive.compact_due()
                return
    old_identity = archive.keyring_identity
    password = passphrase()
    if password is None:
        raise ArchiveError("Archive unlock cancelled")
    if archive.initialized:
        archive.unlock(password)
    else:
        if password != confirmation():
            raise ArchiveError("Archive passphrases do not match")
        archive.setup(password)
    available, _ = keyring.request("set", archive.keyring_identity, archive.export_key())
    if available and old_identity and old_identity != archive.keyring_identity:
        keyring.request("forget", old_identity)
    if not available:
        notify("Desktop keyring unavailable; passphrase required next launch.")
    archive.compact_due()

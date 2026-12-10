"""Where snapshots go (docs/storage.md §6): the ``BackupProvider`` interface, which the
Google Drive (backup_google.py) and iCloud (backup_icloud.py) providers implement.

A provider holds the snapshots of one account in a space of the app's own (Drive's
appDataFolder, the CloudKit container), so every snapshot it lists is one of ours. ``list``
names them newest first; an id is the provider's own name for a snapshot.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from openweir.models.backup import Snapshot, SnapshotInfo


@dataclass(frozen=True)
class BackupEntry:
    id: str
    info: SnapshotInfo
    size: int  # bytes


class BackupProvider(Protocol):
    @property
    def kind(self) -> str:
        """Which provider it is, as backup targets store it."""
        ...

    async def sign_in(self) -> str:
        """Sign in, asking the user where the provider must; returns the account name."""
        ...

    async def sign_out(self) -> None:
        """Forget the account here; its snapshots stay where they are."""
        ...

    async def account(self) -> str | None:
        """The account signed in, or None."""
        ...

    async def upload(self, snapshot: Snapshot) -> BackupEntry: ...

    async def list(self) -> Sequence[BackupEntry]:
        """The snapshots, newest first."""
        ...

    async def download(self, entry_id: str) -> Snapshot:
        """Raises BackupError (``backup_missing``) for an id it does not hold."""
        ...

    async def delete(self, entry_id: str) -> None:
        """Delete a snapshot; one that is gone already is no error."""
        ...

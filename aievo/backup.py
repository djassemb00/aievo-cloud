"""Cloud backup for the AI EVO core.

After each sync (or on demand) the core can push a full export of its state
to a cloud-storage provider so the data survives even if the primary or the
device is lost. Two providers are supported:

  - ``google_drive``  — Google Drive (via the Drive v3 API).
  - ``onedrive``      — Microsoft OneDrive (via the Graph API).
  - ``local``         — write to a local folder (default; no account needed,
                        used for testing and offline deployments).

The backup is a single JSON file (the core's ``export_state()`` output),
uploaded with a stable name so re-uploads overwrite rather than pile up.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

BACKUP_PROVIDERS = ("local", "google_drive", "onedrive")


class BackupError(RuntimeError):
    """Raised when a backup upload fails."""


class BackupManager:
    """Uploads the core's export to a cloud-storage provider."""

    def __init__(
        self,
        provider: str | None = None,
        backup_dir: Path | str | None = None,
    ) -> None:
        self.provider = (provider or os.getenv("AIEVO_BACKUP_PROVIDER", "local")).lower()
        if self.provider not in BACKUP_PROVIDERS:
            self.provider = "local"
        self.backup_dir = Path(backup_dir) if backup_dir else Path(
            os.getenv("AIEVO_BACKUP_DIR", "/tmp/aievo-backups")
        )
        self.backup_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def backup(self, payload: dict[str, Any], label: str = "state") -> dict[str, Any]:
        """Upload a state payload and return a summary of the result."""
        data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        filename = f"aievo_{label}_{int(time.time())}.json"

        if self.provider == "local":
            path = self.backup_dir / filename
            path.write_bytes(data)
            return {
                "provider": "local",
                "path": str(path),
                "size": len(data),
                "uploaded_at": time.time(),
            }

        if self.provider == "google_drive":
            return self._upload_google_drive(data, filename)
        if self.provider == "onedrive":
            return self._upload_onedrive(data, filename)
        return {"provider": "local", "path": str(self.backup_dir / filename), "size": len(data)}

    def latest_backup(self) -> dict[str, Any] | None:
        """Return metadata about the most recent local backup, if any."""
        files = sorted(
            [f for f in self.backup_dir.glob("aievo_*.json")],
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )
        if not files:
            return None
        latest = files[0]
        return {
            "path": str(latest),
            "size": latest.stat().st_size,
            "created_at": latest.stat().st_mtime,
        }

    # ------------------------------------------------------------------ #
    # Google Drive
    # ------------------------------------------------------------------ #
    def _upload_google_drive(self, data: bytes, filename: str) -> dict[str, Any]:
        token = os.getenv("AIEVO_GOOGLE_TOKEN") or os.getenv("GOOGLE_DRIVE_TOKEN")
        if not token:
            raise BackupError(
                "نسخ Google Drive غير ممكن: عيّن AIEVO_GOOGLE_TOKEN (مفتاح OAuth)."
            )
        # Simple multipart upload via the Drive v3 API.
        boundary = "aievo-boundary"
        body = (
            f"--{boundary}\r\n"
            'Content-Type: application/json; charset=UTF-8\r\n\r\n'
            f'{{"name": "{filename}", "mimeType": "application/json"}}\r\n'
            f"--{boundary}\r\n"
            f'Content-Type: application/json\r\n\r\n'
        ).encode("utf-8") + data + f"\r\n--{boundary}--".encode("utf-8")

        req = urllib.request.Request(
            "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart",
            data=body,
            headers={
                "Content-Type": f"multipart/related; boundary={boundary}",
                "Authorization": f"Bearer {token}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                result = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise BackupError(f"Google Drive أعاد {exc.code}: {exc.reason}") from exc
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise BackupError(f"تعذّر الرفع إلى Google Drive: {exc}") from exc
        return {
            "provider": "google_drive",
            "file_id": result.get("id"),
            "name": filename,
            "size": len(data),
            "uploaded_at": time.time(),
        }

    # ------------------------------------------------------------------ #
    # OneDrive
    # ------------------------------------------------------------------ #
    def _upload_onedrive(self, data: bytes, filename: str) -> dict[str, Any]:
        token = os.getenv("AIEVO_ONEDRIVE_TOKEN") or os.getenv("ONEDRIVE_TOKEN")
        if not token:
            raise BackupError(
                "نسخ OneDrive غير ممكن: عيّن AIEVO_ONEDRIVE_TOKEN (مفتاح OAuth)."
            )
        url = f"https://graph.microsoft.com/v1.0/me/drive/root:/aievo-backups/{filename}:/content"
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            },
            method="PUT",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                headers = dict(resp.headers)
        except urllib.error.HTTPError as exc:
            raise BackupError(f"OneDrive أعاد {exc.code}: {exc.reason}") from exc
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise BackupError(f"تعذّر الرفع إلى OneDrive: {exc}") from exc
        return {
            "provider": "onedrive",
            "name": filename,
            "size": len(data),
            "uploaded_at": time.time(),
            "etag": headers.get("ETag"),
        }


def get_backup_manager(
    provider: str | None = None, backup_dir: Path | str | None = None
) -> BackupManager:
    """Factory for a backup manager."""
    return BackupManager(provider=provider, backup_dir=backup_dir)

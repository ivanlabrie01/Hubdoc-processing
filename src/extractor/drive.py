"""Stage 0 (optional): pull invoice PDFs straight from a Google Drive folder.

Uses OAuth (the client logs in once in the browser; the token is cached) so it
works against the client's own personal Drive — no folder sharing, no service
account. The Drive folder hierarchy is mirrored into data/raw/ so supplier
subfolders become supplier groups automatically. Idempotent: a PDF already
present locally with the same byte size is skipped.

Setup (one-time, done by the consultant):
  * Create a Google Cloud project, enable the Drive API.
  * Create an OAuth client ID of type "Desktop app"; download it as
    credentials.json into the repo root.
  * Add the client's Google account as a test user (or publish the app).
The client then just runs the tool and clicks "Allow" the first time.
"""

from __future__ import annotations

import io
import logging
from pathlib import Path

from tqdm import tqdm

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
FOLDER_MIME = "application/vnd.google-apps.folder"
PDF_MIME = "application/pdf"


def _get_service(credentials_path: Path, token_path: Path):
    """Authenticate via cached token, refreshing or running the consent flow as needed."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not credentials_path.exists():
                raise FileNotFoundError(
                    f"Google OAuth client file not found: {credentials_path}. See the "
                    "Google Drive section of the README to set it up."
                )
            flow = InstalledAppFlow.from_client_secrets_file(
                str(credentials_path), SCOPES
            )
            # Opens the browser; client picks their account and clicks Allow.
            creds = flow.run_local_server(port=0)
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(creds.to_json(), encoding="utf-8")

    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _list_children(service, folder_id: str) -> list[dict]:
    """All non-trashed direct children of a folder (handles My Drive and shared drives)."""
    files: list[dict] = []
    page_token = None
    query = f"'{folder_id}' in parents and trashed = false"
    while True:
        resp = (
            service.files()
            .list(
                q=query,
                fields="nextPageToken, files(id, name, mimeType, size)",
                pageToken=page_token,
                pageSize=1000,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            )
            .execute()
        )
        files.extend(resp.get("files", []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return files


def _collect_pdfs(service, folder_id: str, dest_dir: Path) -> list[tuple[dict, Path]]:
    """Recurse the folder tree, returning (file_meta, local_dir) for every PDF.

    Disambiguates same-named PDFs in the same folder by appending the Drive id.
    """
    jobs: list[tuple[dict, Path]] = []

    def walk(fid: str, local_dir: Path) -> None:
        seen: dict[str, str] = {}  # local filename -> drive id, for collision detection
        for f in _list_children(service, fid):
            if f["mimeType"] == FOLDER_MIME:
                walk(f["id"], local_dir / f["name"])
                continue
            is_pdf = f["mimeType"] == PDF_MIME or f["name"].lower().endswith(".pdf")
            if not is_pdf:
                continue
            name = f["name"]
            if not name.lower().endswith(".pdf"):
                name += ".pdf"
            if name in seen and seen[name] != f["id"]:
                stem = name[:-4]
                name = f"{stem}_{f['id'][:8]}.pdf"
            seen[name] = f["id"]
            jobs.append(({**f, "_local_name": name}, local_dir))

    walk(folder_id, dest_dir)
    return jobs


def _download(service, meta: dict, dest: Path) -> None:
    from googleapiclient.http import MediaIoBaseDownload

    dest.parent.mkdir(parents=True, exist_ok=True)
    request = service.files().get_media(fileId=meta["id"], supportsAllDrives=True)
    with io.FileIO(str(dest), "wb") as fh:
        downloader = MediaIoBaseDownload(fh, request, chunksize=5 * 1024 * 1024)
        done = False
        while not done:
            _, done = downloader.next_chunk()


def sync_drive_folder(
    folder_id: str,
    dest_dir: Path,
    credentials_path: Path,
    token_path: Path,
) -> dict[str, int]:
    """Mirror a Drive folder of PDFs into dest_dir. Returns counts; idempotent by size."""
    service = _get_service(credentials_path, token_path)
    log.info("Listing Drive folder %s ...", folder_id)
    jobs = _collect_pdfs(service, folder_id, dest_dir)

    stats = {"downloaded": 0, "skipped": 0, "total": len(jobs)}
    for meta, local_dir in tqdm(jobs, desc="Syncing Drive", unit="pdf"):
        dest = local_dir / meta["_local_name"]
        remote_size = int(meta.get("size", 0) or 0)
        if dest.exists() and remote_size and dest.stat().st_size == remote_size:
            stats["skipped"] += 1
            continue
        try:
            _download(service, meta, dest)
            stats["downloaded"] += 1
        except Exception as exc:  # noqa: BLE001 - keep going on per-file failures
            log.error("Failed to download %s: %s", meta.get("name"), exc)

    log.info(
        "Drive sync: %d downloaded, %d already present, %d total PDFs",
        stats["downloaded"],
        stats["skipped"],
        stats["total"],
    )
    return stats

import io
import re
import zipfile
from pathlib import Path

_PDF_MAGIC = b"%PDF-"
_ZIP_MAGIC = b"PK\x03\x04"  # .docx is a zip container
_MAX_ZIP_ENTRIES = 10_000


def check_zip(contents: bytes, max_uncompressed_bytes: int) -> str:
    """Inspect a zip (.docx) before anything decompresses it.

    Returns "ok", "invalid" (unreadable archive) or "too_large" (zip bomb: too
    many entries or too much unpacked data). Uses the sizes declared in the
    central directory, which is safe to trust here: Python's zipfile (used by
    docx2txt) never returns more bytes for an entry than its declared size.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(contents)) as zf:
            infos = zf.infolist()
    except (zipfile.BadZipFile, ValueError):
        return "invalid"
    if len(infos) > _MAX_ZIP_ENTRIES or sum(i.file_size for i in infos) > max_uncompressed_bytes:
        return "too_large"
    return "ok"


def sanitize_filename(name: str | None, max_len: int = 150) -> str:
    """Strip any directory components and control characters from a client filename."""
    base = Path((name or "").replace("\\", "/")).name
    base = re.sub(r"[\x00-\x1f\x7f]", "", base).strip()
    if not base:
        return "unknown"
    if len(base) > max_len:
        stem, suffix = Path(base).stem, Path(base).suffix
        base = stem[: max_len - len(suffix)] + suffix
    return base


def content_matches_extension(head: bytes, suffix: str) -> bool:
    """Check the file's leading bytes agree with its claimed extension."""
    if suffix == ".pdf":
        return _PDF_MAGIC in head[:1024]
    if suffix == ".docx":
        return head.startswith(_ZIP_MAGIC)
    if suffix in {".txt", ".md"}:
        return b"\x00" not in head
    return False

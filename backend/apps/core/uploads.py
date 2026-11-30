"""Secure file upload validation (extension allow-list, magic-byte sniffing, size limits)."""
import os

from django.conf import settings
from rest_framework.exceptions import ValidationError

ALLOWED = {
    "image": {".jpg": [b"\xff\xd8\xff"], ".jpeg": [b"\xff\xd8\xff"], ".png": [b"\x89PNG"], ".webp": [b"RIFF"], ".gif": [b"GIF8"]},
    "document": {".pdf": [b"%PDF"], ".txt": [], ".csv": [], ".docx": [b"PK"], ".xlsx": [b"PK"]},
    "video": {".mp4": [], ".webm": [b"\x1a\x45\xdf\xa3"]},
}


def validate_upload(f, kinds=("image", "document"), max_mb=None):
    max_mb = max_mb or settings.NETPILOT_MAX_UPLOAD_MB
    if f.size > max_mb * 1024 * 1024:
        raise ValidationError(f"File too large (max {max_mb} MB).")
    ext = os.path.splitext(f.name)[1].lower()
    allowed = {}
    for k in kinds:
        allowed.update(ALLOWED.get(k, {}))
    if kinds == ("any",):
        return ext
    if ext not in allowed:
        raise ValidationError(f"File type {ext or '(none)'} is not allowed.")
    signatures = allowed[ext]
    if signatures:
        head = f.read(16)
        f.seek(0)
        if not any(head.startswith(sig) for sig in signatures):
            raise ValidationError("File content does not match its extension.")
    return ext

import re

from django.core.exceptions import ValidationError

KE_PHONE_RE = re.compile(r"^2547\d{8}$|^2541\d{8}$")


def normalize_ke_phone(raw: str) -> str:
    """Normalise Kenyan numbers to the 2547XXXXXXXX / 2541XXXXXXXX format used by M-Pesa.

    Accepts 07XXXXXXXX, 01XXXXXXXX, +2547XXXXXXXX, 2547XXXXXXXX, 7XXXXXXXX.
    Non-Kenyan international numbers (starting with + and another code) are kept as digits.
    """
    if not raw:
        return raw
    digits = re.sub(r"\D", "", str(raw))
    if digits.startswith("0") and len(digits) == 10:
        digits = "254" + digits[1:]
    elif len(digits) == 9 and digits[0] in "71":
        digits = "254" + digits
    return digits


def validate_ke_phone(value):
    if not KE_PHONE_RE.match(normalize_ke_phone(value) or ""):
        raise ValidationError("Enter a valid Kenyan phone number, e.g. 0712345678.")


PHONE_LIKE_RE = re.compile(r"^\+?[\d\s-]{4,}$")


def phone_search_part(text):
    """What to look for in stored numbers (2547…) when someone searches for a phone the way they'd type it:
    "0712 345" → "712345", "+254712345678" → "712345678". "" when the text isn't a phone number."""
    t = str(text or "").strip()
    if not PHONE_LIKE_RE.match(t):
        return ""
    d = re.sub(r"\D", "", t)
    if d.startswith("254"):
        d = d[3:]
    return d.lstrip("0")[-9:]

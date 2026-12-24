"""Bangladeshi mobile phone normalization to E.164 (FR-04, PRD Section 9.1).

The same normalization is applied identically to order rows and webhook
events, so ``01711000001``, ``+8801711000001`` and ``8801711000001`` resolve
to one identity: ``+8801711000001``. The four accepted formats and the
operator prefix validation are recorded in ED-40. Normalization failures
raise :class:`InvalidPhoneError` and never invent a number.
"""

import re

from src.domain.errors import InvalidPhoneError

ACCEPTED_FORMAT_DIGITS: str = r"\d"
PLUS_FORM_PATTERN: str = r"^\+880(\d{10})$"
BARE_COUNTRY_FORM_PATTERN: str = r"^880(\d{10})$"
LOCAL_FORM_PATTERN: str = r"^0(\d{10})$"
HYPHEN_LOCAL_FORM_PATTERN: str = r"^0(\d{2})-(\d{8})$"

NORMALIZED_E164_PATTERN: str = r"^\+8801[3-9]\d{8}$"
"""+880 followed by a 1, an allocated operator digit (3 to 9) and 8 digits."""


def normalize_bangladeshi_phone(raw_phone: str) -> str:
    """Normalize one of the four accepted formats to E.164 +880 form.

    Raises InvalidPhoneError for anything else: malformed input never
    becomes an identity (EC-M-08).
    """
    candidate = raw_phone.strip().replace("-", "").replace(" ", "")
    digits = None
    for pattern in (PLUS_FORM_PATTERN, BARE_COUNTRY_FORM_PATTERN, LOCAL_FORM_PATTERN):
        match = re.fullmatch(pattern, candidate)
        if match:
            digits = match.group(1)
            break
    else:
        hyphen_match = re.fullmatch(HYPHEN_LOCAL_FORM_PATTERN, raw_phone.strip())
        if hyphen_match:
            digits = hyphen_match.group(1) + hyphen_match.group(2)
    if digits is None:
        raise InvalidPhoneError(f"phone is not in an accepted format: {raw_phone!r}")
    normalized = f"+880{digits}"
    if not re.fullmatch(NORMALIZED_E164_PATTERN, normalized):
        raise InvalidPhoneError(
            f"phone does not carry an allocated operator prefix: {raw_phone!r}"
        )
    return normalized

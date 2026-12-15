"""Keyset cursors shared by the paginated lists (an account's events and its snapshots).

Each list sorts newest first on (a timestamp, id), so a cursor is the last row's pair.
"""

import base64
import binascii
from datetime import datetime

from fastapi import HTTPException, status

# ids are BIGINT. An id past its range would fail in Postgres as a 500, so reject it as a 422.
BIGINT_MAX = 2**63 - 1


def encode_cursor(sorted_at: datetime, row_id: int) -> str:
    """The last row's sort key. Opaque to clients, so its format can change without breaking them."""
    raw = f"{sorted_at.isoformat()}|{row_id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, int]:
    invalid = HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "cursor is not valid.")
    try:
        sorted_at_text, id_text = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
        sorted_at = datetime.fromisoformat(sorted_at_text)
        row_id = int(id_text)
    except (binascii.Error, UnicodeError, ValueError) as exc:
        raise invalid from exc
    # A naive time would take the session's time zone, and an id past BIGINT would be a 500.
    if sorted_at.tzinfo is None or not 1 <= row_id <= BIGINT_MAX:
        raise invalid
    return sorted_at, row_id

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from database import db_session


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_field(row: Any) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "size_acres": float(row["size_acres"]),
        "crop_type": row["crop_type"],
        "location": row["location"],
        "created_at": row["created_at"],
    }


def _row_to_booking(row: Any) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "booking_code": row["booking_code"],
        "field_id": row["field_id"],
        "field_name": row["field_name"],
        "field_size_acres": float(row["field_size_acres"]),
        "scheduled_date": row["scheduled_date"],
        "scheduled_time": row["scheduled_time"],
        "status": row["status"],
        "notes": row["notes"] or "",
        "is_simulated": bool(row["is_simulated"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_fields(db_path: str | None = None) -> List[Dict[str, Any]]:
    with db_session(db_path) as conn:
        rows = conn.execute("SELECT * FROM fields ORDER BY id ASC").fetchall()
        return [_row_to_field(r) for r in rows]


def get_field_by_id(field_id: int, db_path: str | None = None) -> Optional[Dict[str, Any]]:
    with db_session(db_path) as conn:
        row = conn.execute("SELECT * FROM fields WHERE id = ?", (field_id,)).fetchone()
        return _row_to_field(row) if row else None


def find_field_by_query(query: str, db_path: str | None = None) -> Optional[Dict[str, Any]]:
    if not query:
        return None
    fields = list_fields(db_path)
    q = query.lower().strip()

    # 1. Exact or substring match on field name
    for f in fields:
        if f["name"].lower() in q or q in f["name"].lower():
            return f

    # 2. Match by acreage mentioned in text (e.g., "2 acre", "two-acre", "do acre", "1 acre", "ek acre")
    acre_patterns = [
        (r"\b(2|2\.0|two|do|दो)\s*[- ]?\s*(acre|acres|ekad|एकड़|एकड)\b", 2.0),
        (r"\b(1|1\.0|one|ek|एक)\s*[- ]?\s*(acre|acres|ekad|एकड़|एकड)\b", 1.0),
    ]
    for pattern, target_acres in acre_patterns:
        if re.search(pattern, q):
            for f in fields:
                if abs(f["size_acres"] - target_acres) < 0.01:
                    return f

    # Generic numeric acre extraction
    num_match = re.search(r"(\d+(?:\.\d+)?)\s*[- ]?\s*(acre|acres|ekad|एकड़)", q)
    if num_match:
        val = float(num_match.group(1))
        for f in fields:
            if abs(f["size_acres"] - val) < 0.01:
                return f

    # 3. Keyword hints ("first", "pehla", "vegetable", "sabzi", "field 1", "field 2")
    if any(k in q for k in ["first", "pehla", "pahla", "पहला", "field 1", "khet 1", "wheat", "gehu", "गेहूं"]):
        if len(fields) >= 1:
            return fields[0]
    if any(k in q for k in ["vegetable", "sabzi", "sabji", "सब्जी", "second", "doosra", "dusra", "दूसरा", "field 2", "khet 2"]):
        if len(fields) >= 2:
            return fields[1]

    return None


def _generate_next_booking_code(conn: Any) -> str:
    row = conn.execute("SELECT MAX(id) AS max_id FROM bookings").fetchone()
    next_num = (row["max_id"] or 0) + 1
    return f"AGR{next_num:03d}"


def list_bookings(db_path: str | None = None) -> List[Dict[str, Any]]:
    with db_session(db_path) as conn:
        rows = conn.execute("SELECT * FROM bookings ORDER BY id DESC").fetchall()
        return [_row_to_booking(r) for r in rows]


def get_booking(booking_identifier: str | int, db_path: str | None = None) -> Optional[Dict[str, Any]]:
    with db_session(db_path) as conn:
        ident_str = str(booking_identifier).strip()
        row = None
        if ident_str.isdigit():
            row = conn.execute("SELECT * FROM bookings WHERE id = ?", (int(ident_str),)).fetchone()
        if row is None:
            row = conn.execute(
                "SELECT * FROM bookings WHERE UPPER(booking_code) = UPPER(?)",
                (ident_str,),
            ).fetchone()
        return _row_to_booking(row) if row else None


def get_latest_booking(db_path: str | None = None) -> Optional[Dict[str, Any]]:
    with db_session(db_path) as conn:
        row = conn.execute("SELECT * FROM bookings ORDER BY id DESC LIMIT 1").fetchone()
        return _row_to_booking(row) if row else None


def get_latest_active_booking(db_path: str | None = None) -> Optional[Dict[str, Any]]:
    with db_session(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM bookings WHERE status != 'Cancelled' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return _row_to_booking(row) if row else None


def create_booking(
    field_id: Optional[int],
    field_name: str,
    field_size_acres: float,
    scheduled_date: str,
    scheduled_time: str = "Morning (09:00 AM)",
    notes: str = "",
    confirmed: bool = False,
    db_path: str | None = None,
) -> Dict[str, Any]:
    now = _utc_now_iso()
    status = "Confirmed (Simulated)" if confirmed else "Pending Confirmation"
    with db_session(db_path) as conn:
        booking_code = _generate_next_booking_code(conn)
        cursor = conn.execute(
            """
            INSERT INTO bookings (
                booking_code, field_id, field_name, field_size_acres,
                scheduled_date, scheduled_time, status, notes,
                is_simulated, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                booking_code,
                field_id,
                field_name,
                field_size_acres,
                scheduled_date,
                scheduled_time,
                status,
                notes,
                now,
                now,
            ),
        )
        new_id = cursor.lastrowid
        row = conn.execute("SELECT * FROM bookings WHERE id = ?", (new_id,)).fetchone()
        return _row_to_booking(row)


def confirm_booking(
    booking_identifier: str | int,
    notes: Optional[str] = None,
    db_path: str | None = None,
) -> Optional[Dict[str, Any]]:
    existing = get_booking(booking_identifier, db_path)
    if not existing:
        return None
    now = _utc_now_iso()
    new_notes = notes if notes is not None else existing["notes"]
    with db_session(db_path) as conn:
        conn.execute(
            """
            UPDATE bookings
            SET status = 'Confirmed (Simulated)', notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_notes, now, existing["id"]),
        )
        row = conn.execute("SELECT * FROM bookings WHERE id = ?", (existing["id"],)).fetchone()
        return _row_to_booking(row)


def cancel_booking(booking_identifier: str | int, db_path: str | None = None) -> Optional[Dict[str, Any]]:
    existing = get_booking(booking_identifier, db_path)
    if not existing:
        return None
    now = _utc_now_iso()
    with db_session(db_path) as conn:
        conn.execute(
            """
            UPDATE bookings
            SET status = 'Cancelled', updated_at = ?
            WHERE id = ?
            """,
            (now, existing["id"]),
        )
        row = conn.execute("SELECT * FROM bookings WHERE id = ?", (existing["id"],)).fetchone()
        return _row_to_booking(row)

import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

import requests

from config import settings
from services.booking_service import find_field_by_query


INTENT_BOOK_DRONE = "BOOK_DRONE_SCAN"
INTENT_CHECK_BOOKING = "CHECK_BOOKING"
INTENT_CANCEL_BOOKING = "CANCEL_BOOKING"
INTENT_LIST_FIELDS = "LIST_FIELDS"
INTENT_SELECT_FIELD = "SELECT_FIELD"
INTENT_CONFIRM_YES = "CONFIRM_YES"
INTENT_CONFIRM_NO = "CONFIRM_NO"
INTENT_UNKNOWN = "UNKNOWN"

VALID_INTENTS = {
    INTENT_BOOK_DRONE,
    INTENT_CHECK_BOOKING,
    INTENT_CANCEL_BOOKING,
    INTENT_LIST_FIELDS,
    INTENT_SELECT_FIELD,
    INTENT_CONFIRM_YES,
    INTENT_CONFIRM_NO,
    INTENT_UNKNOWN,
}


@dataclass
class IntentResult:
    intent: str
    field_id: Optional[int] = None
    field_name: Optional[str] = None
    scheduled_date: Optional[str] = None
    scheduled_time: Optional[str] = None
    booking_code: Optional[str] = None
    is_affirmative: bool = False
    is_negative: bool = False
    source: str = "rules"


def _normalize_date_text(raw: str, today: Optional[date] = None) -> Optional[str]:
    if not raw:
        return None
    today = today or date.today()
    text = raw.lower().strip()

    if any(w in text for w in ["day after tomorrow", "parso", "parson", "परसों", "परसो"]):
        return (today + timedelta(days=2)).isoformat()
    if any(w in text for w in ["tomorrow", "kal", "कल"]):
        return (today + timedelta(days=1)).isoformat()
    if any(w in text for w in ["today", "aaj", "आज"]):
        return today.isoformat()

    iso_match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
    if iso_match:
        return iso_match.group(1)

    # Check weekday names
    weekdays = {
        "monday": 0, "somwar": 0, "somvar": 0, "सोमवार": 0,
        "tuesday": 1, "mangalwar": 1, "mangalvar": 1, "मंगलवार": 1,
        "wednesday": 2, "budhwar": 2, "budhvar": 2, "बुधवार": 2,
        "thursday": 3, "guruwar": 3, "veerwar": 3, "गुरुवार": 3,
        "friday": 4, "shukrawar": 4, "shukravar": 4, "शुक्रवार": 4,
        "saturday": 5, "shaniwar": 5, "shanivar": 5, "शनिवार": 5,
        "sunday": 6, "raviwar": 6, "ravivar": 6, "रविवार": 6,
    }
    for day_word, target_wd in weekdays.items():
        if day_word in text:
            delta = (target_wd - today.weekday()) % 7
            if delta == 0:
                delta = 7
            return (today + timedelta(days=delta)).isoformat()

    # Check "in X days" / "X din baad"
    days_match = re.search(r"\b(\d+)\s*(?:days?|din)\b", text)
    if days_match:
        return (today + timedelta(days=int(days_match.group(1)))).isoformat()

    # Check DD/MM or DD-MM or "5 December" / "5 tarikh"
    tarikh_match = re.search(r"\b(\d{1,2})\s*(?:tarikh|tareekh|तारीख)\b", text)
    if tarikh_match:
        day_num = int(tarikh_match.group(1))
        if 1 <= day_num <= 31:
            try:
                candidate = today.replace(day=day_num)
                if candidate < today:
                    month = today.month + 1
                    year = today.year + (1 if month > 12 else 0)
                    month = 1 if month > 12 else month
                    candidate = date(year, month, day_num)
                return candidate.isoformat()
            except ValueError:
                pass

    return None


def _extract_time_text(raw: str) -> Optional[str]:
    if not raw:
        return None
    text = raw.lower()
    if any(w in text for w in ["morning", "subah", "savere", "सुबह", "सवेरे"]):
        return "Morning (09:00 AM)"
    if any(w in text for w in ["afternoon", "dopahar", "दोपहर"]):
        return "Afternoon (02:00 PM)"
    if any(w in text for w in ["evening", "shaam", "sham", "शाम"]):
        return "Evening (05:00 PM)"
    time_match = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|baje|बजे)\b", text)
    if time_match:
        hr = time_match.group(1)
        mins = time_match.group(2) or "00"
        suffix = time_match.group(3).upper()
        if suffix in ("BAJE", "बजे"):
            return f"{hr}:{mins}"
        return f"{hr}:{mins} {suffix}"
    return None


def _extract_booking_code(raw: str) -> Optional[str]:
    match = re.search(r"\b(AGR\s*\d{1,4})\b", raw, re.IGNORECASE)
    if match:
        return re.sub(r"\s+", "", match.group(1).upper())
    return None


def _is_affirmative(text: str) -> bool:
    t = re.sub(r"[^\w\s\u0900-\u097F]", " ", text.lower()).strip()
    if not t:
        return False
    yes_phrases = [
        "yes", "yeah", "yep", "yup", "ok", "okay", "sure", "confirm",
        "haan", "han", "ha", "haanji", "hanji", "ji", "ji haan",
        "theek hai", "thik hai", "kar do", "kardo", "kar dijiye",
        "book kar do", "confirm kar do", "bilkul", "sahi hai",
        "हाँ", "हां", "जी", "जी हां", "जी हाँ", "ठीक है", "कर दो",
        "कन्फर्म", "बिल्कुल", "सही है",
    ]
    tokens = t.split()
    if any(phrase == t or (len(tokens) <= 5 and phrase in t) for phrase in yes_phrases):
        return True
    return False


def _is_negative(text: str) -> bool:
    t = re.sub(r"[^\w\s\u0900-\u097F]", " ", text.lower()).strip()
    if not t:
        return False
    no_phrases = [
        "no", "nope", "nah", "nahi", "nahin", "mat", "mat karo",
        "rehne do", "chhodo", "don't", "dont", "stop", "abort",
        "नहीं", "ना", "मत", "मत करो", "रहने दो", "छोड़ो",
    ]
    tokens = t.split()
    if any(phrase == t or (len(tokens) <= 5 and phrase in t) for phrase in no_phrases):
        return True
    return False


def _detect_with_rules(
    text: str,
    context: Dict[str, Any],
    fields: List[Dict[str, Any]],
) -> IntentResult:
    t = text.lower().strip()
    matched_field = find_field_by_query(text)
    extracted_date = _normalize_date_text(text)
    extracted_time = _extract_time_text(text)
    booking_code = _extract_booking_code(text)
    affirmative = _is_affirmative(text)
    negative = _is_negative(text)

    pending_intent = context.get("pending_intent")
    awaiting_confirmation = bool(context.get("awaiting_confirmation"))
    last_question_slot = context.get("last_question_slot")

    # 1. Explicit confirmation handling when awaiting confirmation
    if awaiting_confirmation:
        if negative or ("cancel" in t and "confirm" not in t):
            return IntentResult(
                intent=INTENT_CONFIRM_NO,
                is_negative=True,
                source="rules",
            )
        if affirmative:
            return IntentResult(
                intent=INTENT_CONFIRM_YES,
                is_affirmative=True,
                source="rules",
            )

    # 2. If currently filling booking slots
    if pending_intent == INTENT_BOOK_DRONE:
        if negative and len(t.split()) <= 4:
            return IntentResult(intent=INTENT_CONFIRM_NO, is_negative=True, source="rules")
        # If assistant suggested tomorrow and user answered "haan"/"yes"
        if last_question_slot == "date" and affirmative and not extracted_date:
            extracted_date = (date.today() + timedelta(days=1)).isoformat()
            return IntentResult(
                intent=INTENT_BOOK_DRONE,
                scheduled_date=extracted_date,
                scheduled_time=extracted_time,
                is_affirmative=True,
                source="rules",
            )

    # 3. Check explicit top-level intents
    cancel_keywords = [
        "cancel", "radd", "rad", "hatao", "रद्द", "कैंसिल", "हटाओ",
    ]
    if any(k in t for k in cancel_keywords):
        return IntentResult(
            intent=INTENT_CANCEL_BOOKING,
            booking_code=booking_code,
            source="rules",
        )

    status_keywords = [
        "status", "kab aayega", "kab hoga", "when will", "where is",
        "check booking", "my booking", "meri booking", "drone booking",
        "stithi", "kya hua", "arrive", "kab tak",
        "स्टेटस", "कब आएगा", "कब होगा", "मेरी बुकिंग", "बुकिंग का", "ड्रोन कब",
    ]
    if any(k in t for k in status_keywords) or (booking_code and "book" not in t):
        return IntentResult(
            intent=INTENT_CHECK_BOOKING,
            booking_code=booking_code,
            source="rules",
        )

    list_field_keywords = [
        "kitne khet", "list fields", "list my fields", "my fields", "show fields",
        "mere khet", "khet dikhao", "khet batao", "kaun kaun se khet",
        "कितने खेत", "मेरे खेत", "खेत दिखाओ", "खेत बताओ", "खेतों की",
    ]
    if any(k in t for k in list_field_keywords) and not any(
        b in t for b in ["book", "scan", "बुक", "स्कैन", "select", "चुन", "सेलेक्ट"]
    ):
        return IntentResult(intent=INTENT_LIST_FIELDS, source="rules")

    select_keywords = ["select", "choose", "chuno", "चुनो", "सेलेक्ट"]
    if any(k in t for k in select_keywords) and matched_field and "book" not in t:
        return IntentResult(
            intent=INTENT_SELECT_FIELD,
            field_id=matched_field["id"],
            field_name=matched_field["name"],
            source="rules",
        )

    booking_keywords = [
        "book", "drone", "scan", "spray", "karwana", "karna", "schedule",
        "बुक", "ड्रोन", "स्कैन", "करवाना", "करना",
    ]
    if any(k in t for k in booking_keywords) or pending_intent == INTENT_BOOK_DRONE:
        if matched_field or extracted_date or any(k in t for k in booking_keywords):
            return IntentResult(
                intent=INTENT_BOOK_DRONE,
                field_id=matched_field["id"] if matched_field else None,
                field_name=matched_field["name"] if matched_field else None,
                scheduled_date=extracted_date,
                scheduled_time=extracted_time,
                is_affirmative=affirmative,
                source="rules",
            )

    # If user just named a field without pending intent, treat as SELECT_FIELD
    if matched_field:
        return IntentResult(
            intent=INTENT_SELECT_FIELD,
            field_id=matched_field["id"],
            field_name=matched_field["name"],
            scheduled_date=extracted_date,
            scheduled_time=extracted_time,
            source="rules",
        )

    return IntentResult(
        intent=INTENT_UNKNOWN,
        scheduled_date=extracted_date,
        scheduled_time=extracted_time,
        booking_code=booking_code,
        is_affirmative=affirmative,
        is_negative=negative,
        source="rules",
    )


def _detect_with_sarvam_llm(
    text: str,
    context: Dict[str, Any],
    fields: List[Dict[str, Any]],
) -> Optional[IntentResult]:
    if not settings.has_sarvam_key:
        return None

    fields_summary = ", ".join(
        f"(id={f['id']}, name='{f['name']}', size={f['size_acres']} acres, crop={f['crop_type']})"
        for f in fields
    )
    today_iso = date.today().isoformat()
    tomorrow_iso = (date.today() + timedelta(days=1)).isoformat()

    system_prompt = (
        "You are an NLU intent and slot extractor for an Indian farmer drone-booking assistant. "
        "Understand Hindi, Hinglish, and English naturally. "
        f"Today is {today_iso}; tomorrow is {tomorrow_iso}. "
        f"Available farm fields: [{fields_summary}]. "
        f"Current conversation context: {json.dumps(context, ensure_ascii=False)}. "
        "Return ONLY a JSON object with keys: "
        '"intent" (one of BOOK_DRONE_SCAN, CHECK_BOOKING, CANCEL_BOOKING, LIST_FIELDS, SELECT_FIELD, CONFIRM_YES, CONFIRM_NO, UNKNOWN), '
        '"field_id" (integer or null), '
        '"field_query" (string or null), '
        '"scheduled_date" (YYYY-MM-DD or relative word like tomorrow/today/parso or null), '
        '"scheduled_time" (string like "Morning (09:00 AM)" or null), '
        '"booking_code" (string like "AGR001" or null), '
        '"is_affirmative" (boolean), '
        '"is_negative" (boolean). '
        "Rules: "
        "- If awaiting_confirmation is true and user says haan/yes/ok/theek hai/confirm -> intent=CONFIRM_YES. "
        "- If awaiting_confirmation is true and user says nahi/no/cancel/mat karo -> intent=CONFIRM_NO. "
        "- If user wants to book a drone or is answering a missing field/date slot during BOOK_DRONE_SCAN -> intent=BOOK_DRONE_SCAN. "
        "- If last_question_slot is 'date' and user says yes/haan -> scheduled_date=" + tomorrow_iso + "."
    )

    headers = {
        "api-subscription-key": settings.SARVAM_API_KEY,
        "Content-Type": "application/json",
    }
    payload = {
        "model": settings.SARVAM_LLM_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": text},
        ],
        "temperature": 0.1,
        "max_tokens": 250,
        "response_format": {"type": "json_object"},
    }

    try:
        resp = requests.post(
            settings.SARVAM_CHAT_URL,
            headers=headers,
            json=payload,
            timeout=6,
        )
        if resp.status_code >= 400:
            return None
        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        parsed = json.loads(content)
    except Exception:
        return None

    intent = parsed.get("intent", INTENT_UNKNOWN)
    if intent not in VALID_INTENTS:
        intent = INTENT_UNKNOWN

    field_id = parsed.get("field_id")
    field_name = None
    if isinstance(field_id, int):
        matched = next((f for f in fields if f["id"] == field_id), None)
        if matched:
            field_name = matched["name"]
        else:
            field_id = None
    if field_id is None and parsed.get("field_query"):
        matched = find_field_by_query(str(parsed["field_query"]))
        if matched:
            field_id = matched["id"]
            field_name = matched["name"]
    if field_id is None:
        matched = find_field_by_query(text)
        if matched:
            field_id = matched["id"]
            field_name = matched["name"]

    raw_date = parsed.get("scheduled_date")
    norm_date = _normalize_date_text(str(raw_date)) if raw_date else _normalize_date_text(text)
    if norm_date is None and isinstance(raw_date, str) and re.match(r"^20\d{2}-\d{2}-\d{2}$", raw_date):
        norm_date = raw_date

    sched_time = parsed.get("scheduled_time") or _extract_time_text(text)
    booking_code = parsed.get("booking_code") or _extract_booking_code(text)

    return IntentResult(
        intent=intent,
        field_id=field_id,
        field_name=field_name,
        scheduled_date=norm_date,
        scheduled_time=sched_time,
        booking_code=booking_code,
        is_affirmative=bool(parsed.get("is_affirmative")) or _is_affirmative(text),
        is_negative=bool(parsed.get("is_negative")) or _is_negative(text),
        source="sarvam-llm",
    )


def detect_intent(
    text: str,
    context: Optional[Dict[str, Any]] = None,
    fields: Optional[List[Dict[str, Any]]] = None,
    use_llm: bool = True,
) -> IntentResult:
    context = context or {}
    fields = fields or []

    # Fast deterministic rule-based matching first (<1ms) for common farmer commands
    rule_res = _detect_with_rules(text, context, fields)
    if rule_res.intent != INTENT_UNKNOWN:
        return rule_res

    # Fall back to Sarvam LLM only for complex/unrecognized natural language utterances
    if use_llm and settings.has_sarvam_key:
        llm_res = _detect_with_sarvam_llm(text, context, fields)
        if llm_res is not None and llm_res.intent != INTENT_UNKNOWN:
            return llm_res

    return rule_res

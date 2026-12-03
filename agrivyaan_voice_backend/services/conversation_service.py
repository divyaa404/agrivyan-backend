import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from database import db_session
from services import booking_service
from services.intent_service import (
    INTENT_BOOK_DRONE,
    INTENT_CANCEL_BOOKING,
    INTENT_CHECK_BOOKING,
    INTENT_CONFIRM_NO,
    INTENT_CONFIRM_YES,
    INTENT_LIST_FIELDS,
    INTENT_SELECT_FIELD,
    INTENT_UNKNOWN,
    detect_intent,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _lang_bucket(language: str) -> str:
    lang = (language or "hi-IN").strip().lower()
    if lang in ("en", "en-in", "english"):
        return "en"
    if lang in ("hinglish", "en-hi", "hi-en"):
        return "hinglish"
    return "hi"


def _format_friendly_date(iso_date: str, lang: str) -> str:
    try:
        d = date.fromisoformat(iso_date)
    except ValueError:
        return iso_date
    today = date.today()
    if d == today:
        return {"hi": f"आज ({iso_date})", "hinglish": f"Aaj ({iso_date})", "en": f"Today ({iso_date})"}[lang]
    if d == today + timedelta(days=1):
        return {"hi": f"कल ({iso_date})", "hinglish": f"Kal ({iso_date})", "en": f"Tomorrow ({iso_date})"}[lang]
    if d == today + timedelta(days=2):
        return {"hi": f"परसों ({iso_date})", "hinglish": f"Parso ({iso_date})", "en": f"Day after tomorrow ({iso_date})"}[lang]
    return iso_date


def get_session_context(session_id: str, db_path: str | None = None) -> Dict[str, Any]:
    with db_session(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM conversation_sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if not row:
            return {
                "session_id": session_id,
                "pending_intent": None,
                "selected_field_id": None,
                "selected_field_name": None,
                "selected_field_size": None,
                "scheduled_date": None,
                "scheduled_time": None,
                "awaiting_confirmation": False,
                "last_question_slot": None,
                "history": [],
            }
        return {
            "session_id": row["session_id"],
            "pending_intent": row["pending_intent"],
            "selected_field_id": row["selected_field_id"],
            "selected_field_name": row["selected_field_name"],
            "selected_field_size": row["selected_field_size"],
            "scheduled_date": row["scheduled_date"],
            "scheduled_time": row["scheduled_time"],
            "awaiting_confirmation": bool(row["awaiting_confirmation"]),
            "last_question_slot": row["last_question_slot"],
            "history": json.loads(row["history_json"] or "[]"),
        }


def save_session_context(ctx: Dict[str, Any], db_path: str | None = None) -> None:
    history = ctx.get("history", [])[-12:]
    with db_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO conversation_sessions (
                session_id, pending_intent, selected_field_id, selected_field_name,
                selected_field_size, scheduled_date, scheduled_time,
                awaiting_confirmation, last_question_slot, history_json, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                pending_intent = excluded.pending_intent,
                selected_field_id = excluded.selected_field_id,
                selected_field_name = excluded.selected_field_name,
                selected_field_size = excluded.selected_field_size,
                scheduled_date = excluded.scheduled_date,
                scheduled_time = excluded.scheduled_time,
                awaiting_confirmation = excluded.awaiting_confirmation,
                last_question_slot = excluded.last_question_slot,
                history_json = excluded.history_json,
                updated_at = excluded.updated_at
            """,
            (
                ctx["session_id"],
                ctx.get("pending_intent"),
                ctx.get("selected_field_id"),
                ctx.get("selected_field_name"),
                ctx.get("selected_field_size"),
                ctx.get("scheduled_date"),
                ctx.get("scheduled_time"),
                1 if ctx.get("awaiting_confirmation") else 0,
                ctx.get("last_question_slot"),
                json.dumps(history, ensure_ascii=False),
                _utc_now_iso(),
            ),
        )


def reset_session_context(session_id: str, db_path: str | None = None) -> None:
    with db_session(db_path) as conn:
        conn.execute("DELETE FROM conversation_sessions WHERE session_id = ?", (session_id,))


def _clear_booking_flow(ctx: Dict[str, Any], keep_field: bool = False) -> None:
    ctx["pending_intent"] = None
    ctx["scheduled_date"] = None
    ctx["scheduled_time"] = None
    ctx["awaiting_confirmation"] = False
    ctx["last_question_slot"] = None
    if not keep_field:
        ctx["selected_field_id"] = None
        ctx["selected_field_name"] = None
        ctx["selected_field_size"] = None


def _build_field_list_text(fields: List[Dict[str, Any]], lang: str) -> str:
    if lang == "hi":
        return ", ".join(f"{f['name']} ({f['size_acres']:g} एकड़)" for f in fields)
    if lang == "hinglish":
        return ", ".join(f"{f['name']} ({f['size_acres']:g} acre)" for f in fields)
    return ", ".join(f"{f['name']} ({f['size_acres']:g} acres)" for f in fields)


def handle_user_turn(
    text: str,
    language: str = "hi-IN",
    session_id: str = "default",
    selected_field_id: Optional[int] = None,
    use_llm: bool = True,
    db_path: str | None = None,
) -> Dict[str, Any]:
    lang = _lang_bucket(language)
    ctx = get_session_context(session_id, db_path)
    fields = booking_service.list_fields(db_path)

    if selected_field_id is not None and not ctx.get("selected_field_id"):
        preselected = booking_service.get_field_by_id(selected_field_id, db_path)
        if preselected:
            ctx["selected_field_id"] = preselected["id"]
            ctx["selected_field_name"] = preselected["name"]
            ctx["selected_field_size"] = preselected["size_acres"]

    detected = detect_intent(text, context=ctx, fields=fields, use_llm=use_llm)
    intent = detected.intent

    # Record user message
    ctx["history"].append({"role": "user", "text": text})

    state = "completed"
    action = "none"
    action_result: Optional[Dict[str, Any]] = None
    needs_confirmation = False
    suggestions: List[str] = []

    # 1. Handle confirmation responses when awaiting booking confirmation
    if ctx.get("awaiting_confirmation"):
        if intent == INTENT_CONFIRM_YES:
            field_name = ctx.get("selected_field_name") or "My First Field"
            field_size = ctx.get("selected_field_size") or 2.0
            field_id = ctx.get("selected_field_id")
            sched_date = ctx.get("scheduled_date") or (date.today() + timedelta(days=1)).isoformat()
            sched_time = ctx.get("scheduled_time") or "Morning (09:00 AM)"

            created = booking_service.create_booking(
                field_id=field_id,
                field_name=field_name,
                field_size_acres=field_size,
                scheduled_date=sched_date,
                scheduled_time=sched_time,
                notes="Simulated prototype booking via voice assistant",
                confirmed=True,
                db_path=db_path,
            )
            _clear_booking_flow(ctx, keep_field=True)
            intent = INTENT_BOOK_DRONE
            action = "booking_confirmed"
            state = "completed"
            action_result = created

            date_label = _format_friendly_date(created["scheduled_date"], lang)
            code = created["booking_code"]
            if lang == "hi":
                response_text = (
                    f"आपकी ड्रोन बुकिंग सफलतापूर्वक कन्फर्म हो गई है। "
                    f"आपकी बुकिंग आईडी {code} है। "
                    f"खेत: {field_name} ({field_size:g} एकड़), तारीख: {date_label}, समय: {sched_time}। "
                    f"नोट: यह एक सिम्युलेटेड बुकिंग है।"
                )
            elif lang == "hinglish":
                response_text = (
                    f"Aapki drone booking successfully confirm ho gayi hai. "
                    f"Aapki booking ID {code} hai. "
                    f"Field: {field_name} ({field_size:g} acre), Date: {date_label}, Time: {sched_time}. "
                    f"Note: Yeh ek simulated booking hai."
                )
            else:
                response_text = (
                    f"Your drone booking is confirmed! Your booking ID is {code}. "
                    f"Field: {field_name} ({field_size:g} acres), Date: {date_label}, Time: {sched_time}. "
                    f"Note: This is a simulated prototype booking."
                )
            suggestions = (
                ["मेरी बुकिंग का स्टेटस बताओ", "मेरे खेत दिखाओ"]
                if lang == "hi"
                else ["Meri booking ka status batao", "Mere khet dikhao"]
                if lang == "hinglish"
                else ["Check my booking status", "List my fields"]
            )

        elif intent == INTENT_CONFIRM_NO:
            _clear_booking_flow(ctx, keep_field=False)
            intent = INTENT_BOOK_DRONE
            action = "booking_cancelled_before_save"
            state = "idle"
            if lang == "hi":
                response_text = "ठीक है, मैंने यह ड्रोन बुकिंग रद्द कर दी है। आप जब चाहें नई बुकिंग कर सकते हैं।"
            elif lang == "hinglish":
                response_text = "Theek hai, maine yeh drone booking cancel kar di hai. Jab chahein nayi booking kar sakte hain."
            else:
                response_text = "Okay, I did not create the booking. Let me know whenever you want to book a drone."

        else:
            # User neither confirmed nor declined clearly; re-prompt politely
            state = "waiting_for_confirmation"
            needs_confirmation = True
            action = "awaiting_confirmation"
            if lang == "hi":
                response_text = "कृपया हाँ या नहीं बोलकर बताएं — क्या मैं आपकी यह ड्रोन बुकिंग कन्फर्म कर दूं?"
            elif lang == "hinglish":
                response_text = "Kripya Haan ya Nahi bolkar batayein — kya main aapki yeh drone booking confirm kar doon?"
            else:
                response_text = "Please say Yes or No — should I confirm this drone booking?"
            suggestions = (
                ["हाँ, कन्फर्म करो", "नहीं, रहने दो"]
                if lang == "hi"
                else ["Haan, confirm kar do", "Nahi, cancel karo"]
                if lang == "hinglish"
                else ["Yes, confirm", "No, cancel"]
            )

    # 2. LIST_FIELDS
    elif intent == INTENT_LIST_FIELDS:
        _clear_booking_flow(ctx, keep_field=True)
        action = "list_fields"
        state = "completed"
        action_result = {"fields": fields}
        summary = _build_field_list_text(fields, lang)
        if lang == "hi":
            response_text = f"आपके पास {len(fields)} खेत दर्ज हैं: {summary}। आप किस खेत के लिए बुकिंग करना चाहते हैं?"
        elif lang == "hinglish":
            response_text = f"Aapke paas {len(fields)} khet registered hain: {summary}. Aap kis khet ke liye booking karna chahte hain?"
        else:
            response_text = f"You have {len(fields)} registered fields: {summary}. Which field would you like to select?"
        suggestions = [f["name"] for f in fields]

    # 3. SELECT_FIELD
    elif intent == INTENT_SELECT_FIELD:
        matched = booking_service.get_field_by_id(detected.field_id, db_path) if detected.field_id else None
        if matched:
            ctx["selected_field_id"] = matched["id"]
            ctx["selected_field_name"] = matched["name"]
            ctx["selected_field_size"] = matched["size_acres"]
            action = "select_field"
            state = "completed"
            action_result = {"selected_field": matched}
            if lang == "hi":
                response_text = (
                    f"मैंने {matched['name']} ({matched['size_acres']:g} एकड़) चुन लिया है। "
                    f"क्या आप इस खेत के लिए ड्रोन स्कैन बुक करना चाहते हैं?"
                )
            elif lang == "hinglish":
                response_text = (
                    f"Maine {matched['name']} ({matched['size_acres']:g} acre) select kar liya hai. "
                    f"Kya aap is khet ke liye drone scan book karna chahte hain?"
                )
            else:
                response_text = (
                    f"Selected {matched['name']} ({matched['size_acres']:g} acres). "
                    f"Would you like to book a drone scan for this field?"
                )
            suggestions = (
                ["कल ड्रोन बुक करो"]
                if lang == "hi"
                else ["Kal drone book kar do"]
                if lang == "hinglish"
                else ["Book a drone for tomorrow"]
            )
        else:
            action = "field_not_found"
            summary = _build_field_list_text(fields, lang)
            if lang == "hi":
                response_text = f"मुझे वह खेत नहीं मिला। उपलब्ध खेत: {summary}।"
            elif lang == "hinglish":
                response_text = f"Mujhe woh khet nahi mila. Available fields: {summary}."
            else:
                response_text = f"I could not find that field. Available fields: {summary}."

    # 4. CHECK_BOOKING
    elif intent == INTENT_CHECK_BOOKING:
        _clear_booking_flow(ctx, keep_field=True)
        action = "check_booking"
        state = "completed"
        booking = (
            booking_service.get_booking(detected.booking_code, db_path)
            if detected.booking_code
            else booking_service.get_latest_booking(db_path)
        )
        if not booking:
            action_result = {"booking": None}
            if lang == "hi":
                response_text = "अभी आपकी कोई ड्रोन बुकिंग दर्ज नहीं है। क्या आप नई ड्रोन बुकिंग करना चाहेंगे?"
            elif lang == "hinglish":
                response_text = "Abhi aapki koi drone booking nahi hai. Kya aap nayi drone booking karna chahenge?"
            else:
                response_text = "You do not have any drone bookings yet. Would you like to book one?"
        else:
            action_result = {"booking": booking}
            date_label = _format_friendly_date(booking["scheduled_date"], lang)
            if lang == "hi":
                response_text = (
                    f"आपकी बुकिंग {booking['booking_code']} ({booking['field_name']}, {booking['field_size_acres']:g} एकड़) "
                    f"का स्टेटस '{booking['status']}' है। तारीख: {date_label}, समय: {booking['scheduled_time']}।"
                )
            elif lang == "hinglish":
                response_text = (
                    f"Aapki booking {booking['booking_code']} ({booking['field_name']}, {booking['field_size_acres']:g} acre) "
                    f"ka status '{booking['status']}' hai. Date: {date_label}, Time: {booking['scheduled_time']}."
                )
            else:
                response_text = (
                    f"Your booking {booking['booking_code']} for {booking['field_name']} ({booking['field_size_acres']:g} acres) "
                    f"has status '{booking['status']}', scheduled for {date_label} at {booking['scheduled_time']}."
                )

    # 5. CANCEL_BOOKING
    elif intent == INTENT_CANCEL_BOOKING:
        _clear_booking_flow(ctx, keep_field=True)
        action = "cancel_booking"
        state = "completed"
        target = (
            booking_service.get_booking(detected.booking_code, db_path)
            if detected.booking_code
            else booking_service.get_latest_active_booking(db_path)
        )
        if not target:
            action_result = {"booking": None}
            if lang == "hi":
                response_text = "रद्द करने के लिए कोई सक्रिय बुकिंग नहीं मिली।"
            elif lang == "hinglish":
                response_text = "Cancel karne ke liye koi active booking nahi mili."
            else:
                response_text = "No active booking found to cancel."
        else:
            cancelled = booking_service.cancel_booking(target["booking_code"], db_path)
            action_result = {"booking": cancelled}
            if lang == "hi":
                response_text = f"आपकी बुकिंग {cancelled['booking_code']} ({cancelled['field_name']}) रद्द कर दी गई है।"
            elif lang == "hinglish":
                response_text = f"Aapki booking {cancelled['booking_code']} ({cancelled['field_name']}) cancel kar di gayi hai."
            else:
                response_text = f"Your booking {cancelled['booking_code']} for {cancelled['field_name']} has been cancelled."

    # 6. BOOK_DRONE_SCAN (multi-turn slot filling + explicit confirmation)
    elif intent == INTENT_BOOK_DRONE:
        ctx["pending_intent"] = INTENT_BOOK_DRONE

        if detected.field_id:
            matched = booking_service.get_field_by_id(detected.field_id, db_path)
            if matched:
                ctx["selected_field_id"] = matched["id"]
                ctx["selected_field_name"] = matched["name"]
                ctx["selected_field_size"] = matched["size_acres"]

        if detected.scheduled_date:
            ctx["scheduled_date"] = detected.scheduled_date
        if detected.scheduled_time:
            ctx["scheduled_time"] = detected.scheduled_time

        # Ask clearly for missing info: Field -> Date & Time -> Confirmation
        if not ctx.get("selected_field_id"):
            ctx["last_question_slot"] = "field"
            state = "waiting_for_field"
            action = "ask_field"
            summary = _build_field_list_text(fields, lang)
            if lang == "hi":
                response_text = (
                    f"बिल्कुल! आप किस खेत के लिए ड्रोन बुक करना चाहते हैं ({summary}), "
                    f"और किस तारीख व समय पर?"
                )
            elif lang == "hinglish":
                response_text = (
                    f"Bilkul! Aap kis khet ke liye drone book karna chahte hain ({summary}), "
                    f"aur kis date aur time par?"
                )
            else:
                response_text = (
                    f"Sure! Which field would you like to book ({summary}), "
                    f"and what date and time?"
                )
            suggestions = [f["name"] for f in fields]

        elif not ctx.get("scheduled_date"):
            ctx["last_question_slot"] = "date"
            state = "waiting_for_date"
            action = "ask_date"
            if lang == "hi":
                response_text = (
                    f"ठीक है, {ctx['selected_field_name']} के लिए। "
                    f"आपको ड्रोन किस तारीख और किस समय पर बुक करना है? (जैसे: कल सुबह 9 बजे)"
                )
            elif lang == "hinglish":
                response_text = (
                    f"Theek hai, {ctx['selected_field_name']} ke liye. "
                    f"Aapko drone kis date aur kis time par book karna hai? (Jaise: kal subah 9 baje)"
                )
            else:
                response_text = (
                    f"Got it, for {ctx['selected_field_name']}. "
                    f"When would you like to book the drone — please tell me the date and time (e.g., tomorrow morning 9 AM)?"
                )
            suggestions = (
                ["कल सुबह 9 बजे", "आज शाम 5 बजे", "परसों दोपहर 2 बजे"]
                if lang == "hi"
                else ["Kal subah 9 baje", "Aaj shaam 5 baje", "Parso dopahar 2 baje"]
                if lang == "hinglish"
                else ["Tomorrow morning 9 AM", "Today evening 5 PM", "Day after tomorrow"]
            )

        elif not ctx.get("scheduled_time"):
            ctx["last_question_slot"] = "time"
            state = "waiting_for_date"
            action = "ask_time"
            date_label = _format_friendly_date(ctx["scheduled_date"], lang)
            if lang == "hi":
                response_text = (
                    f"ठीक है, {date_label} को {ctx['selected_field_name']} के लिए। "
                    f"आप किस समय ड्रोन चाहते हैं — सुबह, दोपहर या शाम?"
                )
            elif lang == "hinglish":
                response_text = (
                    f"Theek hai, {date_label} ko {ctx['selected_field_name']} ke liye. "
                    f"Aap kis time par drone chahte hain — subah, dopahar ya shaam?"
                )
            else:
                response_text = (
                    f"Got it, {date_label} for {ctx['selected_field_name']}. "
                    f"What time do you prefer — morning, afternoon, or evening?"
                )
            suggestions = (
                ["सुबह 9 बजे", "दोपहर 2 बजे", "शाम 5 बजे"]
                if lang == "hi"
                else ["Subah 9 baje", "Dopahar 2 baje", "Shaam 5 baje"]
                if lang == "hinglish"
                else ["Morning 9 AM", "Afternoon 2 PM", "Evening 5 PM"]
            )

        else:
            # All required details collected -> summarize and ask for explicit confirmation
            ctx["awaiting_confirmation"] = True
            ctx["last_question_slot"] = "confirmation"
            if not ctx.get("scheduled_time"):
                ctx["scheduled_time"] = "Morning (09:00 AM)"
            state = "waiting_for_confirmation"
            action = "ask_confirmation"
            needs_confirmation = True

            date_label = _format_friendly_date(ctx["scheduled_date"], lang)
            fname = ctx["selected_field_name"]
            fsize = ctx["selected_field_size"]
            stime = ctx["scheduled_time"]
            action_result = {
                "draft_booking": {
                    "field_id": ctx["selected_field_id"],
                    "field_name": fname,
                    "field_size_acres": fsize,
                    "scheduled_date": ctx["scheduled_date"],
                    "scheduled_time": stime,
                    "status": "Awaiting Farmer Confirmation",
                    "is_simulated": True,
                }
            }
            if lang == "hi":
                response_text = (
                    f"बुकिंग विवरण: खेत {fname} ({fsize:g} एकड़), तारीख {date_label}, समय {stime}। "
                    f"क्या मैं आपकी ड्रोन बुकिंग कन्फर्म कर दूं?"
                )
            elif lang == "hinglish":
                response_text = (
                    f"Booking details: {fname} ({fsize:g} acre), Date {date_label}, Time {stime}. "
                    f"Kya main aapki drone booking confirm kar doon?"
                )
            else:
                response_text = (
                    f"Booking summary: {fname} ({fsize:g} acres) on {date_label} at {stime}. "
                    f"Should I confirm this drone booking?"
                )
            suggestions = (
                ["हाँ, कन्फर्म करो", "नहीं"]
                if lang == "hi"
                else ["Haan", "Nahi"]
                if lang == "hinglish"
                else ["Yes, confirm", "No"]
            )

    # 7. UNKNOWN
    else:
        action = "none"
        state = "idle"
        if lang == "hi":
            response_text = (
                "माफ कीजिए, मैं ठीक से समझ नहीं पाया। "
                "आप कह सकते हैं: 'मेरे खेत के लिए ड्रोन बुक कर दो', 'मेरी बुकिंग का स्टेटस बताओ', या 'मेरे कितने खेत हैं'।"
            )
        elif lang == "hinglish":
            response_text = (
                "Maaf kijiye, main samajh nahi paaya. "
                "Aap bol sakte hain: 'Mere khet ke liye drone book kar do', 'Meri booking ka status batao', ya 'Mere kitne khet hain'."
            )
        else:
            response_text = (
                "Sorry, I did not understand that. "
                "You can say: 'Book a drone for my farm', 'Check my booking status', or 'List my fields'."
            )
        suggestions = (
            ["मेरे खेत के लिए ड्रोन बुक कर दो", "मेरी बुकिंग का स्टेटस बताओ", "मेरे कितने खेत हैं"]
            if lang == "hi"
            else ["Mere khet ke liye drone book kar do", "Meri booking ka status batao", "Mere kitne khet hain"]
            if lang == "hinglish"
            else ["Book a drone for my farm", "Check my booking", "List my fields"]
        )

    ctx["history"].append({"role": "assistant", "text": response_text})
    save_session_context(ctx, db_path)

    return {
        "session_id": session_id,
        "intent": intent,
        "state": state,
        "action": action,
        "action_result": action_result,
        "response_text": response_text,
        "response": response_text,
        "language": language,
        "needs_confirmation": needs_confirmation,
        "context": {
            "pending_intent": ctx.get("pending_intent"),
            "selected_field_id": ctx.get("selected_field_id"),
            "selected_field_name": ctx.get("selected_field_name"),
            "selected_field_size": ctx.get("selected_field_size"),
            "scheduled_date": ctx.get("scheduled_date"),
            "scheduled_time": ctx.get("scheduled_time"),
            "awaiting_confirmation": ctx.get("awaiting_confirmation"),
            "nlu_source": detected.source,
        },
        "suggestions": suggestions,
    }

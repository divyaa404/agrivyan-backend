import time
from typing import List, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from config import settings
from database import init_db
from models import (
    AssistantResponse,
    BookingConfirmRequest,
    BookingCreateRequest,
    BookingOut,
    CommandRequest,
    ConversationResetRequest,
    FieldOut,
)
from services import booking_service
from services.conversation_service import handle_user_turn, reset_session_context
from services.sarvam_stt import SarvamAPIError, SarvamConfigError, transcribe_audio
from services.sarvam_tts import synthesize_speech

init_db()

app = FastAPI(
    title=settings.APP_TITLE,
    version=settings.APP_VERSION,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def home():
    return {
        "message": "AgriVyaan Voice AI Backend is running!",
        "version": settings.APP_VERSION,
        "sarvam_configured": settings.has_sarvam_key,
    }


@app.get("/health")
def health():
    fields = booking_service.list_fields()
    return {
        "status": "healthy",
        "database": "connected",
        "fields_count": len(fields),
        "sarvam_configured": settings.has_sarvam_key,
        "stt_model": settings.SARVAM_STT_MODEL,
        "tts_model": settings.SARVAM_TTS_MODEL,
    }


@app.post("/command", response_model=AssistantResponse)
def process_command(command: CommandRequest):
    result = handle_user_turn(
        text=command.text,
        language=command.language,
        session_id=command.session_id,
        selected_field_id=command.selected_field_id,
    )

    audio_base64: Optional[str] = None
    audio_format: Optional[str] = None
    tts_error: Optional[str] = None

    if command.generate_audio:
        try:
            audio_base64, audio_format = synthesize_speech(
                result["response_text"],
                language=command.language,
            )
        except (SarvamConfigError, SarvamAPIError) as exc:
            tts_error = str(exc)

    return AssistantResponse(
        **result,
        transcript=command.text,
        audio_base64=audio_base64,
        audio_format=audio_format,
        tts_error=tts_error,
    )


@app.post("/voice", response_model=AssistantResponse)
async def process_voice(
    file: UploadFile = File(...),
    language: str = Form("hi-IN"),
    session_id: str = Form("default"),
    selected_field_id: Optional[int] = Form(None),
    generate_audio: bool = Form(True),
):
    if not settings.has_sarvam_key:
        raise HTTPException(
            status_code=503,
            detail=(
                "SARVAM_API_KEY is not configured in agrivyaan_voice_backend/.env. "
                "Please add your Sarvam API key to use voice input/output, or use /command for text testing."
            ),
        )

    t0 = time.perf_counter()
    audio_bytes = await file.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Uploaded audio file is empty.")

    print(
        f"[VOICE] Received {len(audio_bytes)} bytes ({file.filename}, {file.content_type}), lang={language}",
        flush=True,
    )

    try:
        transcript = await run_in_threadpool(
            transcribe_audio,
            audio_bytes=audio_bytes,
            filename=file.filename or "recording.m4a",
            language=language,
            content_type=file.content_type,
        )
    except SarvamConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except SarvamAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    t_stt = time.perf_counter()
    print(f"[VOICE] STT ({t_stt - t0:.2f}s): {transcript!r}", flush=True)

    result = await run_in_threadpool(
        handle_user_turn,
        text=transcript,
        language=language,
        session_id=session_id,
        selected_field_id=selected_field_id,
    )
    t_nlu = time.perf_counter()
    print(
        f"[VOICE] NLU ({t_nlu - t_stt:.2f}s): intent={result['intent']} state={result['state']}",
        flush=True,
    )

    audio_base64: Optional[str] = None
    audio_format: Optional[str] = None
    tts_error: Optional[str] = None

    if generate_audio:
        try:
            audio_base64, audio_format = await run_in_threadpool(
                synthesize_speech,
                result["response_text"],
                language=language,
            )
            print(f"[VOICE] TTS ({time.perf_counter() - t_nlu:.2f}s) ready", flush=True)
        except (SarvamConfigError, SarvamAPIError) as exc:
            tts_error = str(exc)
            print(f"[VOICE] TTS error: {tts_error}", flush=True)

    return AssistantResponse(
        **result,
        transcript=transcript,
        audio_base64=audio_base64,
        audio_format=audio_format,
        tts_error=tts_error,
    )


@app.post("/conversation/reset")
def reset_conversation(req: ConversationResetRequest):
    reset_session_context(req.session_id)
    return {"status": "reset", "session_id": req.session_id}


@app.get("/fields", response_model=List[FieldOut])
def get_fields():
    return booking_service.list_fields()


@app.get("/bookings", response_model=List[BookingOut])
def get_bookings():
    return booking_service.list_bookings()


@app.get("/bookings/{booking_id}", response_model=BookingOut)
def get_booking(booking_id: str):
    booking = booking_service.get_booking(booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail=f"Booking '{booking_id}' not found.")
    return booking


@app.post("/bookings", response_model=BookingOut)
def create_booking(payload: BookingCreateRequest):
    field = None
    if payload.field_id is not None:
        field = booking_service.get_field_by_id(payload.field_id)
    elif payload.field_name:
        field = booking_service.find_field_by_query(payload.field_name)

    if field is None:
        raise HTTPException(
            status_code=400,
            detail="Valid field_id or matching field_name is required.",
        )

    return booking_service.create_booking(
        field_id=field["id"],
        field_name=field["name"],
        field_size_acres=field["size_acres"],
        scheduled_date=payload.scheduled_date,
        scheduled_time=payload.scheduled_time,
        notes=payload.notes,
        confirmed=payload.confirmed,
    )


@app.post("/bookings/{booking_id}/confirm", response_model=BookingOut)
def confirm_booking(booking_id: str, payload: Optional[BookingConfirmRequest] = None):
    notes = payload.notes if payload else None
    booking = booking_service.confirm_booking(booking_id, notes=notes)
    if not booking:
        raise HTTPException(status_code=404, detail=f"Booking '{booking_id}' not found.")
    return booking


@app.post("/bookings/{booking_id}/cancel", response_model=BookingOut)
def cancel_booking(booking_id: str):
    booking = booking_service.cancel_booking(booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail=f"Booking '{booking_id}' not found.")
    return booking

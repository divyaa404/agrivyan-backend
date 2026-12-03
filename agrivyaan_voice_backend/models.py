from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class CommandRequest(BaseModel):
    text: str = Field(..., min_length=1, description="Farmer command text")
    language: str = Field(
        default="hi-IN",
        description="Language preference: hi-IN, en-IN, or hinglish",
    )
    session_id: str = Field(
        default="default",
        description="Conversation session identifier for context retention",
    )
    selected_field_id: Optional[int] = Field(
        default=None,
        description="Optional field ID pre-selected in the app UI",
    )
    generate_audio: bool = Field(
        default=False,
        description="Whether to synthesize TTS audio for the response",
    )


class ConversationResetRequest(BaseModel):
    session_id: str = Field(default="default")


class FieldOut(BaseModel):
    id: int
    name: str
    size_acres: float
    crop_type: str
    location: str
    created_at: str


class BookingCreateRequest(BaseModel):
    field_id: Optional[int] = None
    field_name: Optional[str] = None
    scheduled_date: str = Field(..., min_length=1)
    scheduled_time: str = Field(default="Morning (09:00 AM)")
    notes: str = Field(default="")
    confirmed: bool = Field(
        default=False,
        description="If false, booking is saved as Pending Confirmation",
    )


class BookingConfirmRequest(BaseModel):
    notes: Optional[str] = None


class BookingOut(BaseModel):
    id: int
    booking_code: str
    field_id: Optional[int]
    field_name: str
    field_size_acres: float
    scheduled_date: str
    scheduled_time: str
    status: str
    notes: str
    is_simulated: bool
    created_at: str
    updated_at: str


class AssistantResponse(BaseModel):
    session_id: str
    transcript: Optional[str] = None
    intent: str
    state: str
    action: str
    action_result: Optional[Dict[str, Any]] = None
    response_text: str
    response: str
    language: str
    needs_confirmation: bool = False
    audio_base64: Optional[str] = None
    audio_format: Optional[str] = None
    tts_error: Optional[str] = None
    context: Dict[str, Any] = Field(default_factory=dict)
    suggestions: List[str] = Field(default_factory=list)

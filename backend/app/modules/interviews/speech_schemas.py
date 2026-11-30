from pydantic import BaseModel, Field


class SpeechTicketInput(BaseModel):
    question_turn_id: str = Field(min_length=1, max_length=100)
    attempt_id: str = Field(min_length=1, max_length=100)
    session_version: int = Field(ge=0)


class SpeechTicketOutput(BaseModel):
    ticket: str
    expires_in: int = 60
    sample_rate: int = 24000
    protocol: str = "openai_realtime_transcription_ga"

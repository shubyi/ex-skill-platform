from pydantic import BaseModel, Field


class CharacterCreate(BaseModel):
    slug: str = Field(min_length=1, max_length=120)
    display_name: str = Field(min_length=1, max_length=120)
    description: str | None = None
    relationship_type: str | None = None
    avatar_url: str | None = None
    metadata: dict = Field(default_factory=dict)


class CharacterRead(BaseModel):
    id: str
    slug: str
    display_name: str
    description: str | None
    relationship_type: str | None
    avatar_url: str | None = None
    status: str
    visibility: str
    metadata: dict
    response_style: str = "auto"


class PasteSourceCreate(BaseModel):
    source_type: str = "pasted_memory"
    content: str = Field(min_length=1)
    filename: str | None = None


class ChatAttachment(BaseModel):
    kind: str  # "image" | "file" | "voice" | "video"
    url: str
    name: str | None = None
    size: int | None = None
    mime: str | None = None


class ChatMessageCreate(BaseModel):
    content: str = Field(default="", max_length=20000)
    conversation_id: str | None = None
    stream: bool = False
    attachments: list[ChatAttachment] = Field(default_factory=list)


class ChatMessageRead(BaseModel):
    conversation_id: str
    message_id: str
    content: str
    retrieval_context: dict = Field(default_factory=dict)


class JobRead(BaseModel):
    id: str
    job_type: str
    state: str
    progress: int
    result: dict
    error: str | None
    created_at: str | None
    finished_at: str | None


class CorrectionCreate(BaseModel):
    user_feedback: str = Field(min_length=1)
    original_assistant_message: str | None = None
    conversation_id: str | None = None
    message_id: str | None = None


class CorrectionRead(BaseModel):
    id: str
    rule_type: str
    correction_rule: str | None
    user_feedback: str
    strength: int
    status: str
    created_at: str | None


class TopupRequest(BaseModel):
    user_id: str
    credits: int = Field(gt=0)
    reason: str | None = None

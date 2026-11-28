"""Pydantic contracts shared by worker and control plane."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class JobKind(str, Enum):
    RESEARCH = "research"
    EXTRACT = "extract"
    GENERATE = "generate"


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class RecordKind(str, Enum):
    SCHOLARSHIP = "scholarship"
    GRANT = "grant"
    RESOURCE = "resource"


class RecordStatus(str, Enum):
    VERIFIED = "verified"
    FLAGGED = "flagged"
    DROPPED = "dropped"


class Eligibility(str, Enum):
    YES = "yes"
    NO = "no"
    UNKNOWN = "unknown"


class JobSubmitRequest(BaseModel):
    question: str = Field(min_length=1)
    kind: JobKind = JobKind.RESEARCH
    profile: dict[str, Any] = Field(default_factory=dict)


class JobSubmitResponse(BaseModel):
    job_id: str
    status: JobStatus


class Job(BaseModel):
    id: str
    kind: JobKind
    question: str | None = None
    status: JobStatus
    stage: str | None = None
    created_at: datetime
    finished_at: datetime | None = None


class Source(BaseModel):
    id: str
    url: str | None = None
    accessed_at: datetime
    sha256: str
    s3_key: str | None = None
    domain: str | None = None
    is_primary: bool = False


class ExtractedRecord(BaseModel):
    """Fixed LLM extraction schema. Prompts must demand exactly this shape."""

    title: str = Field(min_length=1)
    sponsor: str | None = None
    deadline: str | None = None  # ISO date; validated by verify stage
    eligibility: dict[str, Any] = Field(default_factory=dict)
    amount: str | None = None
    quote: str = Field(min_length=1)  # sentence that must occur in source text


class Record(BaseModel):
    id: str
    job_id: str
    kind: RecordKind
    title: str
    sponsor: str | None = None
    deadline: str | None = None
    eligibility_json: str = "{}"
    amount: str | None = None
    source_id: str
    quote: str
    status: RecordStatus
    eligibility_decision: Eligibility = Eligibility.UNKNOWN
    eligibility_confidence: float | None = None
    flag_reason: str | None = None


class Document(BaseModel):
    id: str
    filename: str
    format: str
    sha256: str
    original_key: str
    extracted_key: str | None = None
    uploaded_at: datetime


class Artifact(BaseModel):
    id: str
    job_id: str
    s3_key: str
    kind: str  # pdf | docx | xlsx | png | json | md
    sha256: str
    bytes: int
    created_at: datetime


class Notification(BaseModel):
    id: str
    job_id: str
    channel: str  # slack | pushover | email
    status: str  # pending | sent | failed
    external_id: str | None = None

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ..ai import Provider

Difficulty = Literal["beginner", "intermediate", "advanced"]
QuestionKind = Literal["choice", "boolean", "short", "blank"]
Rating = Literal["again", "hard", "good", "easy"]
Kind = Literal["notes", "quiz", "cards", "topics"]


def valid_unicode(value: str) -> str:
    if "\x00" in value:
        raise ValueError("NUL is unsupported")
    value.encode("utf-8")
    return value


def bounded(maximum, minimum=1, *, strip=True):
    return Annotated[str, StringConstraints(strip_whitespace=strip, min_length=minimum, max_length=maximum),
                     AfterValidator(valid_unicode)]


Title = bounded(120)
Description = bounded(1000, 0)
AnswerText = bounded(1500, 0, strip=False)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Citation(BaseModel):
    chunk_id: UUID
    material_id: UUID
    revision_id: UUID
    available: bool
    filename: str | None = None
    locator: dict | None = None
    excerpt: str | None = None


class NoteSummary(BaseModel):
    id: UUID
    title: str
    revision: int
    updated_at: datetime


class Note(NoteSummary):
    document: dict
    citations: list[Citation]


class Attachment(BaseModel):
    id: UUID
    display_name: str


class NewNote(Input):
    title: Title = "Untitled note"
    document: dict | None = None
    draft_id: UUID | None = None
    tutor_turn_id: UUID | None = None
    duplicate_id: UUID | None = None

    @model_validator(mode="after")
    def exclusive(self):
        if sum(value is not None for value in (self.draft_id, self.tutor_turn_id, self.duplicate_id)) > 1:
            raise ValueError("Select one origin")
        return self


class NoteEdit(Input):
    title: Title
    document: dict
    revision: int = Field(ge=1, le=2**31 - 2)
    mutation_id: UUID
    draft_id: UUID | None = None


class TopicEdit(Input):
    name: bounded(100)
    description: Description = ""
    parent_id: UUID | None = None
    objectives: list[bounded(240)] = Field(default_factory=list, max_length=16)
    source_ids: list[UUID] | None = Field(default=None, max_length=16)


class TopicMerge(Input):
    target_id: UUID


class RetryGeneration(Input):
    request_id: UUID
    consent: bool = False


class Generation(Input):
    consent: bool = False
    provider: Provider | None = None
    model: str | None = Field(default=None, max_length=100)
    kind: Kind
    request_id: UUID
    language: bounded(40) = "English"
    mode: Literal["summary", "lecture", "revision", "concepts", "formulas"] = "summary"
    detail: Literal["brief", "standard", "extended"] = "standard"
    difficulty: Difficulty = "intermediate"
    question_types: list[QuestionKind] = Field(default_factory=lambda: ["choice", "boolean", "short", "blank"], min_length=1, max_length=4)
    count: int = Field(default=5, ge=5, le=20)
    source_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=24)
    topic_ids: list[UUID] = Field(default_factory=list, max_length=12)
    objective_ids: list[UUID] = Field(default_factory=list, max_length=16)
    instructions: Description = ""


class Draft(BaseModel):
    title: str
    document: dict
    citations: list[Citation]


class TopicProposal(BaseModel):
    name: str
    description: str
    objectives: list[str]
    citations: list[Citation]


class JobResult(BaseModel):
    artifact_id: UUID | None = None
    draft: Draft | None = None
    topics: list[TopicProposal] | None = None


class Job(BaseModel):
    id: UUID
    kind: Literal["notes", "quiz", "cards", "topics", "grade"]
    status: Literal["pending", "complete", "failed", "canceled"]
    result: JobResult | None = None
    error_code: str | None
    model: str | None
    input_tokens: int
    output_tokens: int
    elapsed_ms: int | None
    created_at: datetime


class Quiz(BaseModel):
    id: UUID
    title: str
    language: str
    created_at: datetime


class Grade(BaseModel):
    method: Literal["objective", "rubric", "ungradable"]
    awarded_points: float
    maximum_points: float
    explanation: str
    missing_concepts: list[str]
    misconceptions: list[str]


class PublicQuestion(BaseModel):
    id: UUID
    topic_id: UUID
    objective_id: UUID | None
    ordinal: int
    kind: QuestionKind
    prompt: str
    options: list[str]
    difficulty: Difficulty
    answer: str
    flagged: bool
    grade: Grade | None = None
    accepted: list[str] | None = None
    explanation: str | None = None
    citations: list[Citation] | None = None


class AttemptStart(Input):
    request_id: UUID


class AttemptSummary(BaseModel):
    id: UUID
    quiz_id: UUID
    status: Literal["in_progress", "grading", "submitted"]
    revision: int
    score: float | None
    created_at: datetime
    submitted_at: datetime | None


class Attempt(AttemptSummary):
    questions: list[PublicQuestion]
    grading_job_id: UUID | None
    grading_error: str | None


class AnswerEdit(Input):
    revision: int = Field(ge=1, le=2**31 - 2)
    answer: AnswerText
    flagged: bool = False


class AttemptSubmit(Input):
    consent: bool = False
    revision: int = Field(ge=1, le=2**31 - 2)
    request_id: UUID


class DeckEdit(Input):
    title: Title
    topic_id: UUID | None = None


class CardEdit(Input):
    front: bounded(1200)
    back: bounded(2400)


class Objective(BaseModel):
    id: UUID
    topic_id: UUID
    description: str


class Topic(BaseModel):
    id: UUID
    name: str
    description: str
    parent_id: UUID | None
    citations: list[Citation]
    objectives: list[Objective]


class Deck(BaseModel):
    id: UUID
    title: str
    topic_id: UUID | None
    created_at: datetime


class Card(BaseModel):
    id: UUID
    front: str
    back: str
    due_at: datetime
    citations: list[Citation]


class ReviewSession(BaseModel):
    id: UUID
    deck_id: UUID
    created_at: datetime
    finished_at: datetime | None


class Review(BaseModel):
    id: UUID
    card_id: UUID
    rating: Rating
    reviewed_at: datetime
    due_at: datetime


class ReviewEdit(Input):
    rating: Rating


class Mastery(BaseModel):
    id: UUID
    name: str
    score: int | None
    level: Literal["no_evidence", "weak", "developing", "proficient", "strong"]
    graded_questions: int
    attempts: int
    review_count: int
    last_assessment: datetime | None
    last_practice: datetime | None
    quiz_average: float | None
    review_average: float | None
    first_objective: int
    repeated_questions: int
    rubric_questions: int
    flagged_questions: int
    ungradable_questions: int


class Mistake(BaseModel):
    attempt_id: UUID
    question_id: UUID
    prompt: str
    answer: str
    accepted: list[str]
    explanation: str
    citations: list[Citation]
    grade: Grade
    topic: str
    objective: str | None
    submitted_at: datetime


class AttemptActivity(BaseModel):
    id: UUID
    quiz_id: UUID
    title: str
    score: float | None
    submitted_at: datetime


class ReviewActivity(BaseModel):
    id: UUID
    deck_id: UUID
    title: str
    rating: Rating
    reviewed_at: datetime
    due_at: datetime


class Progress(BaseModel):
    version: int
    topics: list[Mastery]
    attempts: list[AttemptActivity]
    reviews: list[ReviewActivity]
    course_score: int | None
    assessed_topics: int
    total_topics: int

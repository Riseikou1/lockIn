from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from ai_buddy.errors import AppError
from ai_buddy.knowledge.providers import ProviderError
from ai_buddy.learning.assessment import INTERVALS, mastery, objective, rubric_results
from ai_buddy.learning.contracts import Generation
from ai_buddy.learning.documents import document
from ai_buddy.learning.generation import (ExerciseOutput, GradingOutput, NoteOutput, build_exercises, build_notes,
                                          offline_generate, preview_context)

STUDY_TEXT = (
    "An ecosystem is a network of living organisms and their physical surroundings.\n"
    "Primary succession begins on newly exposed rock without developed soil.\n"
    "A keystone species has an unusually large impact on community structure.\n"
    "Carrying capacity is the maximum population the available resources can support.\n"
    "Biodiversity includes genetic variation, species richness, and ecosystem diversity.\n"
    "A trophic level describes the feeding position of an organism in a food web.\n"
    "The nitrogen cycle transfers nitrogen between organisms, soil, water, and the atmosphere.\n"
    "An ecological niche describes the conditions and resources a species uses to survive.\n"
    "Photosynthesis converts light energy into chemical energy stored in sugars.\n"
    "The growth equation is $N = N_0 e^{rt}$.\n"
)


def offered(text=STUDY_TEXT, **options):
    row = {"chunk_id": uuid4(), "material_id": uuid4(), "revision_id": uuid4(), "content": text}
    config = Generation(request_id=uuid4(), **options)
    data, sources = preview_context(config, [row], {}, 12_000)
    return config, data, sources


def test_note_schema_and_math():
    raw = {"type": "doc", "content": [{"type": "paragraph", "content": [
        {"type": "inlineMath", "attrs": {"latex": r"\frac{1}{2}"}},
        {"type": "text", "text": '<img src=x onerror="throw 1">' , "marks": [{"type": "highlight", "attrs": {"color": None}}]},
    ]}, {"type": "blockMath", "attrs": {"latex": "x^2"}}]}
    assert document(raw)["content"][0]["content"][1]["marks"] == [{"type": "highlight"}]


@pytest.mark.parametrize("malicious", [
    {"type": "image", "attrs": {"src": "javascript:alert(1)"}},
    {"type": "text", "text": "link", "marks": [{"type": "link", "attrs": {"href": "javascript:alert(1)"}}]},
    {"type": "inlineMath", "attrs": {"latex": "xyz", "onclick": "script"}},
    {"type": "text", "text": "malformed", "marks": [{"type": []}]},
    {"type": "text", "text": "a\x00b"},
])
def test_note_schema_rejects_active_content(malicious):
    with pytest.raises(AppError, match="unsupported"):
        document({"type": "doc", "content": [{"type": "paragraph", "content": [malicious]}]})


def test_extracts_grounded_formula_and_rejects_fabrication():
    config, data, sources = offered(kind="notes", mode="formulas")
    body = NoteOutput.model_validate(offline_generate(data))
    result = build_notes(body, config, sources)
    assert result["citations"]
    assert any(node.get("type") == "inlineMath" for block in result["document"]["content"] for node in block.get("content", []))
    body.sections[0].quote = "The growth equation is $N = 7$."
    with pytest.raises(ProviderError, match="invalid_learning_citation"):
        build_notes(body, config, sources)


@pytest.mark.parametrize("defect,code", [
    ("fabricated", "invalid_learning_citation"), ("missing", "insufficient_learning_evidence"),
    ("duplicate", "duplicate_learning_question"), ("options", "invalid_learning_output"),
    ("answer", "invalid_learning_output"), ("rubric_answer_exposed", "invalid_learning_output"),
])
def test_generated_quiz_validation(defect, code):
    config, data, sources = offered(kind="quiz")
    output = ExerciseOutput.model_validate(offline_generate(data))
    assert len(build_exercises(output, config, sources, {})) == 5
    if defect == "fabricated":
        output.items[0].chunk = str(uuid4())
    elif defect == "missing":
        output.items.pop()
    elif defect == "duplicate":
        output.items[1] = output.items[0]
    elif defect == "options":
        output.items[0].distractors = ["Wrong", " wrong ", "Wrong"]
    elif defect == "answer":
        output.items[0].answer = "Unrelated answer"
    else:
        output.items[0].answer = "e"
    with pytest.raises(ProviderError, match=code):
        build_exercises(output, config, sources, {})


def test_provider_output_and_request_fail_closed():
    with pytest.raises(ValidationError):
        ExerciseOutput.model_validate({"items": [{"answer": "text", "unknown": "not accepted"}]})
    with pytest.raises(ValidationError):
        Generation(kind="quiz", request_id=uuid4(), count=21)
    with pytest.raises(ValidationError):
        Generation(kind="quiz", request_id=uuid4(), language="English\x00")


@pytest.mark.parametrize("answer,expected", [
    ("the  rock.", 1), ("THE ROCK", 1), ("rock", 0), ("the rock or the clouds", 0), ("", 0),
])
def test_deterministic_text_grading(answer, expected):
    assert objective({"answer": answer, "accepted": ["the rock"], "rubric": [], "explanation": "evidence"})["awarded_points"] == expected


def test_math_grade_does_not_collapse_distinct_expressions():
    question = {"answer": "x2", "accepted": ["x²"], "rubric": [], "explanation": "evidence"}
    assert objective(question)["awarded_points"] == 0
    assert objective({**question, "flagged": True})["maximum_points"] == 0


def test_short_answer_contract():
    question = {"answer": "a plausible paraphrase", "accepted": ["the exact supported claim"],
                "rubric": ["the exact supported claim"], "explanation": "evidence"}
    assert objective(question) is None
    result = {"question": "id", "points": 1, "ungradable": False, "explanation": "Names one step.",
              "missing_concepts": ["last step"], "misconceptions": []}
    assert rubric_results(GradingOutput.model_validate({"grades": [result]}), {"id"})["id"]["maximum_points"] == 2
    for bad in ({**result, "question": "other"}, {**result, "points": 3}, {**result, "ungradable": True}):
        with pytest.raises(ProviderError, match="invalid_rubric_output"):
            rubric_results(GradingOutput.model_validate({"grades": [bad]}), {"id"})
    with pytest.raises(ValidationError):
        GradingOutput.model_validate({"grades": [{**result, "points": "1"}]})


@pytest.mark.parametrize("quiz,review,attempts,expected", [
    (None, "1", 0, (None, "no_evidence")),
    ("0", "1", 3, (15, "weak")),
    ("1", "0", 1, (84, "proficient")),
    ("1", None, 2, (94, "strong")),
    ("1", "1", 3, (100, "strong")),
    (".40", None, 3, (40, "developing")),
    (".65", None, 3, (65, "proficient")),
    (".85", None, 3, (85, "strong")),
])
def test_mastery_bounds_and_evidence_weights(quiz, review, attempts, expected):
    assert mastery({"quiz": None if quiz is None else Decimal(quiz),
                    "reviews": None if review is None else Decimal(review), "attempts": attempts}) == expected


def test_review_intervals():
    assert INTERVALS == {"again": timedelta(minutes=10), "hard": timedelta(days=1), "good": timedelta(days=3),
                         "easy": timedelta(days=7)}


def test_localized_labels_keep_source_text():
    config, data, sources = offered(kind="notes", language="es")
    output = NoteOutput.model_validate(offline_generate(data))
    note = build_notes(output, config, sources)
    assert note["title"] == "Resumen"
    assert output.sections[0].quote in STUDY_TEXT


async def test_external_adapter_enforces_structured_schema():
    import json

    import httpx

    from ai_buddy.config import KnowledgeSettings
    from ai_buddy.knowledge.providers import OpenAI

    malformed = False

    def transport(request):
        sent = json.loads(request.content)
        assert sent["store"] is False and sent["max_completion_tokens"] == 400
        schema = sent["response_format"]["json_schema"]
        assert schema["strict"] is True and schema["schema"]["additionalProperties"] is False
        content = {"sections": [{"heading": "Section", "chunk": "a", "quote": "Source statement."}]}
        if malformed:
            content["unexpected"] = True
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(content)}}],
                                         "usage": {"prompt_tokens": 100, "completion_tokens": 20}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        provider = OpenAI(KnowledgeSettings(_env_file=None, openai_api_key="synthetic-test-key"), client)
        usage = await provider.structured("notes", NoteOutput, "synthetic", {}, 400, offline_generate)
        assert usage[0].sections[0].quote == "Source statement." and usage[2:] == (100, 20)
        malformed = True
        with pytest.raises(ProviderError, match="provider_invalid_output"):
            await provider.structured("notes", NoteOutput, "synthetic", {}, 400, offline_generate)

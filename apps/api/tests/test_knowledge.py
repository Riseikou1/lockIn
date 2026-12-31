import json
import os
from uuid import uuid4

import httpx
import pytest

from ai_buddy.config import KnowledgeSettings
from ai_buddy.knowledge.chunks import MAX_CHUNK_BYTES, make_chunks
from ai_buddy.knowledge.parser import ProcessingError, text_document
from ai_buddy.knowledge.providers import (
    DIMENSION, Answer, Offline, OpenAI, ProviderError, ResponseBody, Segment, Reference, check_vectors, embed_batches,
)
from ai_buddy.knowledge.retrieval import context
from ai_buddy.knowledge.tutor import validate_answer


def test_text_structure_and_bounded_chunk_provenance():
    document = text_document("# Week One\n\n" + "Quantum mechanics. " * 340 + "\n\n"
                             "# Week Two\n\n| Group | Score |\n| --- | --- |\n| A | 27 |\n\n"
                             "$$\nx = 2\n$$\n\n한국어 수업입니다.", "md")
    assert [block.kind for block in document.blocks] == ["heading", "paragraph", "heading", "table", "formula", "paragraph"]
    chunks = make_chunks(document.blocks, 500, 80)
    assert 2 < len(chunks) < 20
    assert all(len(chunk.text.encode()) <= MAX_CHUNK_BYTES for chunk in chunks)
    assert all(chunk.locator.kind == "paragraph" for chunk in chunks)
    assert all("Week Two" not in chunk.text for chunk in chunks if chunk.locator.section == "Week One")
    assert "A | 27" in chunks[-1].text and "x = 2" in chunks[-1].text
    with pytest.raises(ProcessingError, match="no_extractable_text"):
        text_document(" \n ", "txt")


def test_context_utf8_limit_and_citation_validation():
    rows = [{"chunk_id": uuid4(), "content": "한국 학술 자료. " * 130} for _ in range(8)]
    envelope, selected = context("질문?" * 300, "guide", ["Korean OCR"] * 6, rows, 2800)
    assert len(json.dumps(envelope, ensure_ascii=False).encode()) <= 2800
    assert 0 < len(selected) < len(rows) and len(envelope["previous_questions"]) <= 3
    source = next(iter(selected))
    quote = "한국 학술 자료."
    good = Answer(ResponseBody(sufficient=True, segments=[
        Segment(text="학술 자료입니다.", evidence=[Reference(id=source, quote=quote)]),
    ]), "test", 30, 10)
    text, citations = validate_answer(good, selected)
    assert text.endswith("[1]") and citations[0][1:] == (0, len(quote))
    good.body.segments[0].evidence[0].quote = "A quote that never appeared"
    with pytest.raises(ProviderError, match="unverified_answer"):
        validate_answer(good, selected)


async def test_offline_determinism_and_embedding_scope():
    provider = Offline()
    calls = 0
    async def check():
        nonlocal calls
        calls += 1
    vectors = await embed_batches(provider, ["calculus", "calculus", "생물학"], check)
    assert vectors[0] == vectors[1] and len(vectors[0]) == DIMENSION and calls == 1
    assert check_vectors(vectors, 3) == vectors
    with pytest.raises(ProviderError, match="embedding_dimension"):
        check_vectors([[0.3]], 1)


async def test_openai_requests_use_bounded_contracts():
    requests = []
    def transport(request):
        requests.append(json.loads(request.content))
        if request.url.path.endswith("/embeddings"):
            return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.01] * DIMENSION}]})
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": '{"sufficient":false,"segments":[]}',
        }}], "model": "gpt-4.1-mini", "usage": {"prompt_tokens": 101, "completion_tokens": 14}})
    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        provider = OpenAI(KnowledgeSettings(openai_api_key="mock-key", knowledge_provider="openai"), client)
        await provider.embed(["a source"])
        response = await provider.answer({"question": "Does the source mention Saturn?", "sources": []})
        assert not response.body.sufficient and response.input_tokens == 101
        assert requests[0]["dimensions"] == 1536
        assert requests[1]["store"] is False and requests[1]["max_completion_tokens"] == 900
        assert requests[1]["response_format"]["json_schema"]["strict"]
        assert "untrusted" in requests[1]["messages"][0]["content"]
        assert requests[1]["messages"][1]["role"] == "user"


@pytest.mark.skipif(os.environ.get("RUN_LOCKIN_OPENAI_SMOKE") != "1",
                    reason="explicit authorization required for a paid live OpenAI request")
async def test_live_openai_synthetic_smoke():
    settings = KnowledgeSettings(knowledge_provider="openai")
    assert settings.openai_api_key and settings.openai_api_key.get_secret_value()
    async with httpx.AsyncClient(trust_env=False, timeout=18) as client:
        provider = OpenAI(settings, client)
        snippet = "The synthetic fixture has a green notebook."
        assert len((await provider.embed([snippet]))[0]) == DIMENSION
        chunk_id = str(uuid4())
        envelope = {"question": "What color is the notebook?", "mode": "explain", "previous_questions": [],
                    "sources": [{"id": chunk_id, "text": snippet}]}
        result = await provider.answer(envelope)
        text, links = validate_answer(result, {chunk_id: {"offered": snippet}})
        assert links and "green" in text.lower()


def test_repeated_headings_and_commonmark_heading_text():
    document = text_document("# C#\n\nFirst section.\n\nC#\n===\n\nSecond section.", "md")
    chunks = make_chunks(document.searchable)
    assert [chunk.locator.section for chunk in chunks] == ["C#", "C#"]
    assert ["First section." in chunks[0].text, "Second section." in chunks[1].text] == [True, True]

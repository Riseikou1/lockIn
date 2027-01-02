"""Deterministic transport shared by API and browser tests. Never used by production."""
import asyncio
import json

import httpx
from pydantic import SecretStr

from ai_buddy.config import Settings
from ai_buddy.learning.generation import offline_generate
from ai_buddy.main import create_app

TEST_ENCRYPTION = SecretStr("TgBi-7cElNGTT5JkxBY2m0CG37Rv75cVo-6ycR_d0uY=")
TEST_KEY = "synthetic-test-key-1234"


def events(host, first, second):
    if host == "api.openai.com":
        return [
            {"type": "response.output_text.delta", "delta": first},
            {"type": "response.output_text.delta", "delta": second},
            {"type": "response.completed", "response": {"usage": {"input_tokens": 8, "output_tokens": 12}}},
        ]
    if host == "api.anthropic.com":
        return [
            {"type": "message_start", "message": {"usage": {"input_tokens": 8}}},
            {"type": "content_block_delta", "delta": {"type": "text_delta", "text": first}},
            {"type": "content_block_delta", "delta": {"type": "text_delta", "text": second}},
            {"type": "message_delta", "usage": {"output_tokens": 12}},
            {"type": "message_stop"},
        ]
    return [
        {"candidates": [{"content": {"parts": [{"text": first}]}}]},
        {"candidates": [{"content": {"parts": [{"text": second}]}, "finishReason": "STOP"}],
         "usageMetadata": {"promptTokenCount": 8, "candidatesTokenCount": 12}},
    ]


class StreamingFixture(httpx.AsyncByteStream):
    def __init__(self, frames, delay):
        self.frames = frames
        self.delay = delay

    async def __aiter__(self):
        for frame in self.frames:
            await asyncio.sleep(self.delay)
            yield f"data: {json.dumps(frame, ensure_ascii=False)}\n\n".encode()


class MockProviders:
    def __init__(self):
        self.requests = []

    async def handle(self, request: httpx.Request):
        assert request.url.host in {"api.openai.com", "api.anthropic.com", "generativelanguage.googleapis.com"}
        key = (request.headers.get("Authorization", "").removeprefix("Bearer ")
               or request.headers.get("x-api-key") or request.headers.get("x-goog-api-key"))
        assert key and key not in str(request.url)
        if not key.startswith("synthetic-"):
            return httpx.Response(401, json={"message": key})
        if request.method == "GET":
            assert request.content == b""
            self.requests.append((request.url.host, "validate", {}))
            return httpx.Response(200, json={"id": request.url.path.rsplit("/", 1)[1]})
        body = json.loads(request.content)
        self.requests.append((request.url.host, "generate", body))
        if "input" in body:
            message = body["input"][-1]["content"][0]["text"]
            system = body["instructions"]
        elif "messages" in body:
            message = body["messages"][-1]["content"][0]["text"]
            system = body["system"]
        else:
            message = body["contents"][-1]["parts"][0]["text"]
            system = body["systemInstruction"]["parts"][0]["text"]
        try:
            data = json.loads(message)
        except ValueError:
            data = {"question": message}
        question = data.get("question", "")
        if "limit-test" in question:
            return httpx.Response(429, json={"message": key})
        if "echo-test" in question:
            answer = "Private value " + key + " ends here."
        elif "comprehension_question" in system:
            original = (data["blocks"][0]["text"] if data["blocks"] else "")[:120]
            korean = data["language"] == "ko"
            answer = json.dumps({"summary": "이 페이지의 핵심 개념을 정리한 테스트 설명입니다." if korean else
                "Mock explanation of the study material.", "concepts": [], "definitions": [],
                "equations": [], "visual_interpretation": [], "supplementary_example": "", "remember": [],
                "comprehension_question": "핵심 개념은 무엇인가요?" if korean else "What is the main concept?",
                "quote": original}, ensure_ascii=False)
        elif "Return only valid JSON" in system:
            answer = json.dumps(offline_generate(data), ensure_ascii=False)
        elif data.get("file_summaries"):
            answer = "## Folder study guide\n\n" + "\n".join(f"- {item['file']}: {item['coverage']}" for item in data["file_summaries"])
        elif data.get("study_data"):
            answer = "The study material explains the key concept [S1]. The example formula is $x^2$."
        else:
            answer = "Here is a mock study answer.\n\n```python\nprint(1)\n```"
        split = (answer.find(key) + len(key) // 2) if "echo-test" in question else len(answer) // 2
        frames = events(request.url.host, answer[:split], answer[split:])
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              stream=StreamingFixture(frames, .6 if "slow-test" in question else .025))


def create_browser_app():
    settings = Settings()
    if not settings.supabase_url.startswith(("http://127.0.0.1:", "http://localhost:")):
        raise RuntimeError("Mock provider browser tests require a disposable local Supabase stack.")
    return create_app(settings.model_copy(update={"byok_encryption_key": TEST_ENCRYPTION,
        "dodo_api_key": None, "dodo_webhook_key": None, "openai_api_key": None}),
                      model_transport=httpx.MockTransport(MockProviders().handle))

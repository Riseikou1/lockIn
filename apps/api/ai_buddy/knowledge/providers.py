import re
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

STOP = frozenset("""the an a and or of is are what which who where when why how does do can could did has have
                    in to for from on with be please this that it my your according source sources materials
                    explain tell about describe me""".split())
TERM_PATTERN = re.compile(r"[^\W_]+|[=²³∑∫πΔ±×÷]+", re.UNICODE)


class ProviderError(Exception):
    def __init__(self, code: str, *, transient: bool = False):
        super().__init__(code)
        self.code = code
        self.transient = transient


class Reference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    quote: str


class Segment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    evidence: list[Reference]


class ResponseBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sufficient: bool
    segments: list[Segment]


@dataclass(frozen=True)
class Answer:
    body: ResponseBody
    model: str
    input_tokens: int
    output_tokens: int


def terms(text: str) -> list[str]:
    return list(dict.fromkeys(token for token in TERM_PATTERN.findall(text.casefold()) if token not in STOP))

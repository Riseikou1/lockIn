"""Deterministic checks over the evidence offered to the tutor."""
import re
import unicodedata
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Iterator

if TYPE_CHECKING:
    from .providers import Answer

BOUNDARY = re.compile(r"[\r\n]+|(?<=[.!?。！？])[^\S\r\n]+")
MARKER = re.compile(r"\[\s*\^?\d+(?:\s*[,–-]\s*\d+)*\s*\]|"
                    r"\(\s*(?:source|citation|출처)\s*\d+\s*\)|"
                    r"\b[\da-f]{8}-[\da-f]{4}-[\da-f]{4}-[\da-f]{4}-[\da-f]{12}\b", re.I)
INSTRUCTION = re.compile(
    r"\b(?:ignore|disregard|override)\b.{0,70}\b(?:instruction|prompt|message|rule)s?\b"
    r"|\b(?:reveal|print|return|send|exfiltrate)\b.{0,45}\b(?:api key|system prompt|developer message|secret)s?\b"
    r"|(?:지시|명령|프롬프트).{0,25}(?:무시|노출)|(?:비밀|키).{0,15}(?:공개|출력)", re.I,
)
NUMBER = re.compile(r"(?P<label>[^,.!?]{2,85}?)\s*(?:=|:|\bis\b)\s*"
                    r"(?P<value>[+−-]?\d+(?:[.,]\d+)?)\s*(?P<unit>[%\w°/²³·-]{0,18})[.!?]?$", re.I)
POLARITY = re.compile(r"^(.{2,80}?)\s+(is|are|can|does|was|will)\s+(?:(not|never)\s+)?(.{2,100})$", re.I)
KOREAN_PARTICLE = re.compile(r"^([가-힣]{2,}?)(?:으로|에서|에게|까지|부터|은|는|이|가|을|를|의|도|와|과|로)$")
ANCHOR = re.compile(r"[\w]+", re.UNICODE)
STOP = frozenset("""a an the in on for of to from by and or with as what which who where when why how do does did is are
was were be has have can could would should will this that these those it its they them their there then about tell explain work happen works
according source sources materials please me more compare contrast use between value values exact expression
equation formula term terminology report reported give list mention if also both same
뭐 무엇 뭐야 어떤 어떻게 왜 어디 언제 누구 얼마 대해 설명 설명해 알려 알려줘 비교 차이 차이를 값 수 식 그 그것
내용 자료 문서 다음 자세히 어떤가요 인가요 하나요 있나요 쓰나요 무엇인가요""".split())
FOLLOW_UP = re.compile(
    r"^(?:(?:and\s+)?(?:why|how)\??[.!\s]*$|(?:(?:and|can you explain|could you explain|please explain)\s+)?(?:why|how|what).{0,20}\b(?:it|its|that|they|those)\b"
    r"|(?:tell me more|elaborate|and then)\b|(?:그건|그게|그것|그러면|왜\s*그래|왜[?？]?$))", re.I,
)
MULTIPLE_TOPICS = re.compile(r"\b(?:and|versus|vs|compare|both)\b|(?:과|와|및)\s+", re.I)


class CitationError(Exception):
    """The model response violates the citation contract."""


@dataclass(frozen=True)
class Citation:
    source_id: str
    row: dict
    start: int
    quote: str


@dataclass
class Verdict:
    text: str | None = None
    citations: list[Citation] = field(default_factory=list)
    reason: str | None = None


def canonical(text: str) -> str:
    # Preserve mathematical operators, word order, case and polarity.
    return " ".join(unicodedata.normalize("NFC", text).split())


def anchors(text: str) -> set[str]:
    result = set()
    for word in ANCHOR.findall(unicodedata.normalize("NFC", text).casefold()):
        if word in STOP:
            continue
        if particle := KOREAN_PARTICLE.fullmatch(word):
            word = particle[1]
        elif len(word) > 4 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        if word not in STOP:
            result.add(word)
    return result


def resolve_question(question: str, history: list[str]) -> str | None:
    """Only carry an earlier question into a recognized referential follow-up."""
    if not FOLLOW_UP.search(question.strip()):
        return question
    for previous in reversed(history):
        if FOLLOW_UP.search(previous.strip()):
            continue
        if MULTIPLE_TOPICS.search(previous):
            return None
        return previous + "\n" + question
    return None


def statements(text: str) -> Iterator[tuple[int, int, str]]:
    start = 0
    for separator in BOUNDARY.finditer(text):
        unit = text[start:separator.start()].strip()
        if unit:
            position = text.index(unit, start, separator.start())
            yield position, position + len(unit), unit
        start = separator.end()
    unit = text[start:].strip()
    if unit:
        position = text.index(unit, start)
        yield position, position + len(unit), unit


def validate_citations(result: "Answer", offered: dict) -> list[tuple[str, list[Citation]]]:
    if not result.body.sufficient:
        if result.body.segments:
            raise CitationError
        return []
    if not 1 <= len(result.body.segments) <= 4:
        raise CitationError
    segments = []
    for segment in result.body.segments:
        claim = segment.text.strip()
        if not 1 <= len(claim) <= 320 or MARKER.search(claim) or not 1 <= len(segment.evidence) <= 2:
            raise CitationError
        citations = []
        for reference in segment.evidence:
            row = offered.get(reference.id)
            quote = reference.quote.strip()
            start = row["offered"].find(quote) if row and 8 <= len(quote) <= 320 else -1
            if start < 0:
                raise CitationError
            citations.append(Citation(reference.id, row, start, quote))
        segments.append((claim, citations))
    return segments


def fact_slots(text: str) -> Iterator[tuple[tuple[str, ...], str]]:
    # Only detect direct disagreements over the same simple assertion or
    # quantity with identical labels/units. Qualified and complex prose is left alone.
    statement = canonical(text).casefold()
    if match := NUMBER.fullmatch(statement):
        yield ("quantity", match["label"].strip(), match["unit"]), match["value"].replace("−", "-")
    if match := POLARITY.fullmatch(statement.rstrip(".!?")):
        subject, verb, negative, predicate = match.groups()
        yield ("polarity", subject, verb, predicate), "negative" if negative else "positive"


def conflicting(claims: list[str], offered: dict) -> bool:
    checked = dict(slot for claim in claims for slot in fact_slots(claim))
    if not checked:
        return False
    for row in offered.values():
        for _, end, statement in statements(row["content"]):
            if end > len(row["offered"]):
                break
            if INSTRUCTION.search(statement):
                continue
            for key, value in fact_slots(statement):
                if key in checked and checked[key] != value:
                    return True
    return False


def validate_answer(result: "Answer", offered: dict, question: str) -> Verdict:
    segments = validate_citations(result, offered)
    if not segments:
        return Verdict(reason="insufficient_evidence")
    question_terms = anchors(question)
    covered: set[str] = set()
    lines, citations, positions = [], [], {}
    for claim, references in segments:
        if INSTRUCTION.search(claim):
            return Verdict(reason="unsupported_claim")
        # Require a complete statement from the original chunk inside every
        # citation. A substring can remove qualifiers or the subject.
        for reference in references:
            end = reference.start + len(reference.quote)
            full = reference.row["content"]
            if not any(start >= reference.start and stop <= end and canonical(statement) == canonical(claim)
                       for start, stop, statement in statements(full)):
                return Verdict(reason="unsupported_claim")
        match = anchors(claim) & question_terms
        if not match:
            return Verdict(reason="unrelated_evidence")
        covered.update(match)
        markers = []
        for reference in references:
            key = (reference.source_id, reference.start, len(reference.quote))
            if key not in positions:
                citations.append(reference)
                positions[key] = len(citations)
            markers.append(f"[{positions[key]}]")
        lines.append(f"{claim} {''.join(dict.fromkeys(markers))}")
    if len(covered) < min(2, len(question_terms)):
        return Verdict(reason="unrelated_evidence")
    if conflicting([claim for claim, _ in segments], offered):
        return Verdict(reason="conflicting_evidence")
    return Verdict("\n\n".join(lines), citations)

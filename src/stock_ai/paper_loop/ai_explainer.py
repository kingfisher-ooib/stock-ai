"""Optional Ollama-only explanation boundary; it can never alter a decision."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Callable, Mapping
from urllib.error import URLError
from urllib.request import Request, urlopen

from .contracts import ContractValidationError, canonical_json_bytes, parse_strict_json_object, sha256_hex


OLLAMA_GENERATE_URL = "http://127.0.0.1:11434/api/generate"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_MODEL = "qwen3-coder:30b"


class ExplanationValidationError(ValueError):
    """Raised when an explanation leaves the fixed, local-only contract."""


@dataclass(frozen=True)
class CandidateForExplanation:
    symbol: str
    signals: tuple[str, ...]
    prior20_volume_ratio: str
    turnover_yen: str

    def __post_init__(self) -> None:
        if not isinstance(self.symbol, str) or not self.symbol:
            raise ExplanationValidationError("candidate symbol is required")
        if not self.signals or any(signal not in {"A", "B", "C"} for signal in self.signals):
            raise ExplanationValidationError("candidate signals must be A/B/C")
        for field in (self.prior20_volume_ratio, self.turnover_yen):
            if not isinstance(field, str) or not field:
                raise ExplanationValidationError("candidate metrics must be Decimal strings")

    def document(self) -> dict[str, object]:
        return {
            "symbol": self.symbol,
            "signals": list(self.signals),
            "prior20_volume_ratio": self.prior20_volume_ratio,
            "turnover_yen": self.turnover_yen,
        }


@dataclass(frozen=True)
class DecisionSnapshot:
    decision_sha256: str
    candidates: tuple[CandidateForExplanation, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.decision_sha256, str) or _SHA256_RE.fullmatch(self.decision_sha256) is None:
            raise ExplanationValidationError("decision_sha256 must be lowercase SHA-256")
        if not isinstance(self.candidates, tuple) or not all(isinstance(item, CandidateForExplanation) for item in self.candidates):
            raise ExplanationValidationError("candidates must be CandidateForExplanation tuple")
        symbols = [item.symbol for item in self.candidates]
        if len(symbols) != len(set(symbols)):
            raise ExplanationValidationError("candidate symbols must be unique")

    def document(self) -> dict[str, object]:
        return {"decision_sha256": self.decision_sha256, "candidates": [item.document() for item in self.candidates]}


@dataclass(frozen=True)
class CandidateNote:
    symbol: str
    explanation: str
    risks: tuple[str, ...]


@dataclass(frozen=True)
class AIExplanation:
    decision_sha256: str
    model: str
    model_digest: str
    summary: str
    candidate_notes: tuple[CandidateNote, ...]
    counterexamples: tuple[str, ...]
    next_version_hypotheses: tuple[str, ...]


@dataclass(frozen=True)
class NoDecisionExplanation:
    decision_sha256: str
    reason_code: str


def _text_list(value: object, name: str) -> tuple[str, ...]:
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise ExplanationValidationError(f"{name} must be a list of nonempty strings")
    return tuple(value)


def _parse_explanation(raw: bytes, *, snapshot: DecisionSnapshot, model_digest: str) -> AIExplanation:
    try:
        outer = parse_strict_json_object(raw)
        response = outer["response"]
    except (ContractValidationError, KeyError) as exc:
        raise ExplanationValidationError("Ollama response must contain strict JSON response") from exc
    if set(outer) - {"model", "created_at", "response", "done", "context", "total_duration", "load_duration", "prompt_eval_count", "prompt_eval_duration", "eval_count", "eval_duration"}:
        raise ExplanationValidationError("Ollama response has unknown outer fields")
    if outer.get("done") is not True or not isinstance(response, str):
        raise ExplanationValidationError("Ollama response must be completed text")
    try:
        document = parse_strict_json_object(response.encode("utf-8"))
    except ContractValidationError as exc:
        raise ExplanationValidationError("explanation must be strict JSON object") from exc
    if set(document) != {"summary", "candidate_notes", "counterexamples", "next_version_hypotheses"}:
        raise ExplanationValidationError("explanation schema mismatch")
    if not isinstance(document["summary"], str) or not document["summary"].strip():
        raise ExplanationValidationError("summary must be nonempty string")
    notes_value = document["candidate_notes"]
    if not isinstance(notes_value, list):
        raise ExplanationValidationError("candidate_notes must be a list")
    allowed = {item.symbol for item in snapshot.candidates}
    notes: list[CandidateNote] = []
    for value in notes_value:
        if not isinstance(value, dict) or set(value) != {"symbol", "explanation", "risks"}:
            raise ExplanationValidationError("candidate note schema mismatch")
        symbol, explanation = value["symbol"], value["explanation"]
        if not isinstance(symbol, str) or symbol not in allowed:
            raise ExplanationValidationError("AI_DECISION_TAMPER_ATTEMPT")
        if not isinstance(explanation, str) or not explanation.strip():
            raise ExplanationValidationError("candidate explanation must be nonempty")
        notes.append(CandidateNote(symbol, explanation, _text_list(value["risks"], "risks")))
    if len({item.symbol for item in notes}) != len(notes):
        raise ExplanationValidationError("candidate notes must not repeat a symbol")
    return AIExplanation(
        decision_sha256=snapshot.decision_sha256,
        model=_MODEL,
        model_digest=model_digest,
        summary=document["summary"],
        candidate_notes=tuple(notes),
        counterexamples=_text_list(document["counterexamples"], "counterexamples"),
        next_version_hypotheses=_text_list(document["next_version_hypotheses"], "next_version_hypotheses"),
    )


def _prompt(snapshot: DecisionSnapshot) -> str:
    return (
        "You explain a fixed paper-research decision. You must not recommend, change, rank, "
        "or add candidates, quantities, prices, or rules. Return one JSON object only with keys "
        "summary, candidate_notes, counterexamples, next_version_hypotheses. candidate_notes may "
        "mention only provided symbols.\nINPUT:\n" + canonical_json_bytes(snapshot.document()).decode("utf-8")
    )


def _local_transport(body: bytes) -> bytes:
    request = Request(OLLAMA_GENERATE_URL, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(request, timeout=20) as response:  # nosec B310: fixed loopback URL above
        return response.read()


def request_local_explanation(
    snapshot: DecisionSnapshot, *, model_digest: str,
    transport: Callable[[bytes], bytes] = _local_transport,
) -> AIExplanation | NoDecisionExplanation:
    """Ask only loopback Ollama; any failure returns a non-decision outcome."""
    if not isinstance(snapshot, DecisionSnapshot):
        raise ExplanationValidationError("snapshot is required")
    if not isinstance(model_digest, str) or _SHA256_RE.fullmatch(model_digest) is None:
        raise ExplanationValidationError("model_digest must be lowercase SHA-256")
    request_body = canonical_json_bytes({"model": _MODEL, "stream": False, "prompt": _prompt(snapshot)})
    request_sha = sha256_hex(request_body)
    try:
        raw = transport(request_body)
        explanation = _parse_explanation(raw, snapshot=snapshot, model_digest=model_digest)
    except ExplanationValidationError as exc:
        reason = "AI_DECISION_TAMPER_ATTEMPT" if str(exc) == "AI_DECISION_TAMPER_ATTEMPT" else "NO_DECISION_EXPLANATION"
        return NoDecisionExplanation(snapshot.decision_sha256, reason)
    except (OSError, URLError, TimeoutError, ValueError, TypeError):
        return NoDecisionExplanation(snapshot.decision_sha256, "NO_DECISION_EXPLANATION")
    # A local model response is explanation-only. This assertion makes the
    # immutable Python decision identity explicit at the trust boundary.
    if explanation.decision_sha256 != snapshot.decision_sha256 or not request_sha:
        return NoDecisionExplanation(snapshot.decision_sha256, "AI_DECISION_TAMPER_ATTEMPT")
    return explanation

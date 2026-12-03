"""Conservative Vietnamese real-estate transaction classification rules."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
import re
import unicodedata
from typing import Any


TRANSACTION_CLASSIFIER_VERSION = "vn-real-estate-transaction-rules-1.0"
TRANSACTION_LABELS = ("SALE", "RENT", "AMBIGUOUS", "UNKNOWN")
MIN_CLASS_SUPPORT = 200
MIN_PRECISION = 0.99
MIN_RECALL = 0.95
MIN_PRECISION_WILSON_LOWER_95 = 0.97

_CUES = {
    "SALE": (
        "chinh chu dang ban", "chinh chu ban", "dang can ban", "can ban",
        "ban gap", "ban nhanh", "rao ban", "gia ban", "ban nha", "nha ban",
        "ban dat", "dat ban", "ban can ho", "can ho ban", "ban chung cu",
        "chung cu ban", "ban chcc", "ban biet thu", "ban shophouse",
        "ban lo dat", "vua ban",
    ),
    "RENT": (
        "chinh chu cho thue", "dang cho thue", "can cho thue", "cho thue",
        "gia thue", "nha cho thue", "phong cho thue", "mat bang cho thue",
        "dang can thue", "can thue phong", "can thue can ho", "tim phong thue",
        "tim mat bang thue",
    ),
}
_CUE_PATTERN = re.compile(
    r"(?<!\w)(?P<sale>" + "|".join(
        re.escape(phrase)
        for phrase in sorted(set(_CUES["SALE"]), key=len, reverse=True)
    ) + r")(?!\w)|(?<!\w)(?P<rent>" + "|".join(
        re.escape(phrase)
        for phrase in sorted(set(_CUES["RENT"]), key=len, reverse=True)
    ) + r")(?!\w)"
)
_NEGATION = re.compile(
    r"(?<!\w)(?:khong|chua|dung|cam)"
    r"(?:\s+(?:co|can|muon|phai|la|nhu|cau|y|dinh|tiep|con|duoc)){0,5}\s*$"
)
_NEGATION_EXCEPTIONS = ("khong chi ", "khong nhung ")
_CONTEXT_ONLY = re.compile(r"(?<!\w)mua\s+ban(?!\w)")
_QUOTE_PAIRS = {"“": "”", "‘": "’", "«": "»", "\"": "\"", "'": "'"}


def _normalize_with_offsets(text: str) -> tuple[str, list[int]]:
    normalized: list[str] = []
    offsets: list[int] = []
    for source_index, character in enumerate(text):
        expanded = unicodedata.normalize("NFKD", character).casefold().replace("đ", "d")
        for item in expanded:
            if unicodedata.combining(item):
                continue
            if item.isspace():
                if normalized and normalized[-1] != " ":
                    normalized.append(" ")
                    offsets.append(source_index)
            else:
                normalized.append(item)
                offsets.append(source_index)
    while normalized and normalized[-1] == " ":
        normalized.pop()
        offsets.pop()
    return "".join(normalized), offsets


def _inside_quotes(text: str, start: int, end: int) -> bool:
    open_quote: str | None = None
    expected_close: str | None = None
    for index, character in enumerate(text[:end]):
        if expected_close is not None:
            if character == expected_close:
                if index >= start:
                    return True
                open_quote = None
                expected_close = None
            continue
        closing = _QUOTE_PAIRS.get(character)
        if closing is not None:
            if index >= start:
                return True
            open_quote = character
            expected_close = closing
    return open_quote is not None and expected_close is not None


def _is_negated(normalized: str, start: int) -> bool:
    prefix = normalized[max(0, start - 64):start]
    if any(prefix.endswith(exception) for exception in _NEGATION_EXCEPTIONS):
        return False
    return _NEGATION.search(prefix) is not None


def _field_evidence(field: str, value: str) -> list[dict[str, Any]]:
    normalized, offsets = _normalize_with_offsets(value)
    evidence: list[dict[str, Any]] = []
    for match in _CUE_PATTERN.finditer(normalized):
        if not offsets:
            continue
        label = "SALE" if match.group("sale") is not None else "RENT"
        start = offsets[match.start()]
        end = offsets[match.end() - 1] + 1
        evidence.append({
            "field": field,
            "start": start,
            "end": end,
            "cue": match.group().strip(),
            "label": label,
            "negated": _is_negated(normalized, match.start()),
            "quoted": _inside_quotes(value, start, end),
            "context_only": False,
        })
    for match in re.finditer(r"(?<!\w)ban(?!\w)", normalized):
        prefix = normalized[max(0, match.start() - 5):match.start()]
        if (match.start() > 0 and not prefix.strip().endswith((".", "!", "?", ":", "\n"))
                and prefix.strip() != ""):
            continue
        if not offsets:
            continue
        start = offsets[match.start()]
        end = offsets[match.end() - 1] + 1
        evidence.append({
            "field": field,
            "start": start,
            "end": end,
            "cue": "ban",
            "label": "SALE",
            "negated": _is_negated(normalized, match.start()),
            "quoted": _inside_quotes(value, start, end),
            "context_only": False,
        })
    for match in _CONTEXT_ONLY.finditer(normalized):
        if offsets:
            evidence.append({
                "field": field,
                "start": offsets[match.start()],
                "end": offsets[match.end() - 1] + 1,
                "cue": "mua ban",
                "label": None,
                "negated": _is_negated(normalized, match.start()),
                "quoted": _inside_quotes(
                    value, offsets[match.start()], offsets[match.end() - 1] + 1,
                ),
                "context_only": True,
            })

    evidence.sort(key=lambda item: (item["field"], item["start"], -(item["end"] - item["start"])))
    selected: list[dict[str, Any]] = []
    for item in evidence:
        duplicate = any(
            previous["field"] == item["field"]
            and previous["label"] == item["label"]
            and previous["context_only"] == item["context_only"]
            and previous["start"] <= item["start"] < previous["end"]
            for previous in selected
        )
        if not duplicate:
            selected.append(item)
    return selected


def _source_label(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized, _ = _normalize_with_offsets(value.strip())
    if normalized in {"sale", "sell", "for sale", "ban", "can ban"}:
        return "SALE"
    if normalized in {"rent", "rental", "for rent", "cho thue"}:
        return "RENT"
    return None


def validate_inference_policy(policy: Any) -> Mapping[str, Any]:
    """Validate an explicit governance approval for using inferred labels."""
    if not isinstance(policy, Mapping) or policy.get("status") != "approved":
        raise ValueError("An approved transaction-classification policy is required.")
    if policy.get("classifier_version") != TRANSACTION_CLASSIFIER_VERSION:
        raise ValueError("The approved transaction-classification version does not match.")
    for field in ("evaluation_reference", "approval_reference"):
        if not isinstance(policy.get(field), str) or not policy[field].strip():
            raise ValueError(f"Transaction-classification policy requires {field}.")
    reviewed_at = policy.get("reviewed_at")
    if not isinstance(reviewed_at, str):
        raise ValueError("Transaction-classification policy timestamp is required.")
    try:
        timestamp = datetime.fromisoformat(reviewed_at.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("Transaction-classification policy timestamp is invalid.") from error
    if timestamp.tzinfo is None or timestamp.timestamp() > datetime.now().timestamp():
        raise ValueError("Transaction-classification policy timestamp must be aware and not future.")
    if policy.get("independent_labels_reviewed") is not True:
        raise ValueError("Independent holdout labels have not been approved.")
    if policy.get("test_set_scope") != "held_out":
        raise ValueError("Transaction-classification evaluation must use a held-out set.")
    for label in ("sale", "rent"):
        support = policy.get(f"{label}_support")
        precision = policy.get(f"{label}_precision")
        recall = policy.get(f"{label}_recall")
        precision_lower = policy.get(f"{label}_precision_wilson_lower_95")
        if (type(support) is not int or support < MIN_CLASS_SUPPORT
                or not _finite_metric(precision, MIN_PRECISION)
                or not _finite_metric(recall, MIN_RECALL)
                or not _finite_metric(
                    precision_lower, MIN_PRECISION_WILSON_LOWER_95,
                )):
            raise ValueError(
                f"Transaction-classification {label} holdout quality is below policy."
            )
    independent_test_size = policy.get("independent_test_size")
    if (type(independent_test_size) is not int
            or independent_test_size < 2 * MIN_CLASS_SUPPORT):
        raise ValueError("Transaction-classification holdout set is too small.")
    return policy


def _finite_metric(value: Any, minimum: float) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and 0 <= value <= 1
        and value >= minimum
    )


def classify_transaction_type(
    *,
    name: Any = None,
    description: Any = None,
    transaction_type_source: Any = None,
    inference_policy: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Classify explicit text evidence; abstain on conflict, quotes, or no signal.

    Scores are deliberately uncalibrated. A policy-approved selective rule may
    clear review only after an independently labeled evaluation is approved.
    """
    fields = (
        ("name", name),
        ("description", description),
    )
    evidence: list[dict[str, Any]] = []
    for field, value in fields:
        if isinstance(value, str) and value.strip():
            evidence.extend(_field_evidence(field, value))

    source_label = _source_label(transaction_type_source)
    active_labels = {
        item["label"] for item in evidence
        if item["label"] is not None and not item["negated"] and not item["quoted"]
    }
    quoted = any(item["quoted"] for item in evidence)
    negated_labels = {
        item["label"] for item in evidence
        if item["label"] is not None and item["negated"]
    }
    contextual = any(
        item["context_only"] and not item["negated"] for item in evidence
    )
    polarity_conflict = bool(active_labels.intersection(negated_labels))
    source_conflict = source_label is not None and (
        len(active_labels) > 1
        or bool(active_labels and source_label not in active_labels)
    )
    text_ambiguous = (
        len(active_labels) > 1
        or quoted
        or polarity_conflict
        or (contextual and not active_labels)
    )
    if text_ambiguous:
        inferred = "AMBIGUOUS"
    elif len(active_labels) == 1:
        inferred = next(iter(active_labels))
    else:
        inferred = "UNKNOWN"

    if (len(active_labels) > 1 or quoted or polarity_conflict or source_conflict
            or (contextual and not active_labels and source_label is None)):
        category = "AMBIGUOUS"
        quality_status = "CONFLICT_OR_QUOTED_EVIDENCE"
        method = "source_and_text_rules" if source_label else "deterministic_phrase_rules"
        review_required = True
    elif source_label is not None:
        category = source_label
        quality_status = "SOURCE_FIELD_UNVERIFIED"
        method = "source_field"
        review_required = True
    elif len(active_labels) == 1:
        category = next(iter(active_labels))
        method = "deterministic_phrase_rules"
        if inference_policy is not None:
            validate_inference_policy(inference_policy)
            quality_status = "POLICY_APPROVED_HEURISTIC"
            review_required = False
        else:
            quality_status = "HEURISTIC_UNCALIBRATED"
            review_required = True
    else:
        category = "UNKNOWN"
        quality_status = "INSUFFICIENT_TRANSACTION_EVIDENCE"
        method = "none"
        review_required = True

    canonical = (
        category.lower()
        if category in {"SALE", "RENT"}
        and (source_label is not None or not review_required)
        else None
    )
    return {
        "classification_result": category,
        "transaction_type": canonical,
        "transaction_type_source": source_label,
        "transaction_type_inferred": inferred,
        "classification_method": method,
        "evidence_fields": sorted({item["field"] for item in evidence}),
        "evidence_spans": evidence,
        "confidence": None,
        "quality_status": quality_status,
        "classifier_version": TRANSACTION_CLASSIFIER_VERSION,
        "review_required": review_required,
    }


def evaluate_transaction_classifier(
    cases: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Measure a separately supplied labeled set; never infer or download labels."""
    labels = tuple(TRANSACTION_LABELS)
    matrix = {actual: {predicted: 0 for predicted in labels} for actual in labels}
    for case in cases:
        actual = case.get("classification_expected", case.get("expected"))
        if actual not in labels:
            raise ValueError("Evaluation cases require a valid expected label.")
        result = classify_transaction_type(
            name=case.get("name"),
            description=case.get("description"),
            transaction_type_source=case.get("transaction_type_source"),
        )
        matrix[actual][result["classification_result"]] += 1
    per_class: dict[str, dict[str, float | int | None]] = {}
    for label in labels:
        true_positive = matrix[label][label]
        support = sum(matrix[label].values())
        predicted_count = sum(matrix[actual][label] for actual in labels)
        per_class[label] = {
            "support": support,
            "precision": true_positive / predicted_count if predicted_count else None,
            "recall": true_positive / support if support else None,
        }
    return {
        "labels": list(labels),
        "confusion_matrix_actual_by_predicted": matrix,
        "per_class": per_class,
        "sample_count": len(cases),
    }

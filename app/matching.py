"""Deterministic SKU matching: unit/attribute normalization, attribute-aware
scoring against the structured catalog, and escalation-reason detection.

Matching is intentionally NOT an LLM call (see plan rationale): the PRD's
acceptance criteria are exact numeric contracts (>=0.7 threshold, cap at
0.65 on a <=0.1 top-two gap, zero false-confident-matches on the labelled
set), which only a deterministic, reproducible scorer can reliably satisfy.
"""
import re
from dataclasses import dataclass, field
from typing import Optional

from rapidfuzz import fuzz

from app.config import ESCALATION_ATTR_PRIORITY, MATCH_THRESHOLD

ATTR_WEIGHTS = {
    "size": 0.30,
    "material": 0.25,
    "thread_type": 0.20,
    "pressure_rating": 0.15,
    "schedule": 0.10,
}

# --- Normalization -----------------------------------------------------

MM_TO_TOKEN = {
    15: "1/2in", 20: "3/4in", 25: "1in", 32: "1-1/4in",
    40: "1-1/2in", 50: "2in", 80: "3in", 100: "4in",
}

_SIZE_TEXT_TO_TOKEN = {
    "1/2": "1/2in", "0.5": "1/2in",
    "3/4": "3/4in", "0.75": "3/4in",
    "1": "1in",
    "1-1/4": "1-1/4in", "1 1/4": "1-1/4in", "1.25": "1-1/4in",
    "1-1/2": "1-1/2in", "1 1/2": "1-1/2in", "1.5": "1-1/2in",
    "2": "2in",
    "3": "3in",
    "4": "4in",
}

_SIZE_INCH_RE = re.compile(
    r"(\d+(?:[\-\s]\d/\d)?|\d+/\d+|\d+\.\d+)\s*(?:\"|in\b|inch(?:es)?\b)", re.IGNORECASE
)
_SIZE_MM_RE = re.compile(r"(\d+(?:\.\d+)?)\s*mm\b", re.IGNORECASE)


def normalize_size_token(text: str) -> Optional[str]:
    """Extracts a nominal pipe size from free text and returns the
    canonical token (e.g. '2in'), or None if no size is found. Handles
    inch variants (2", 2in, 2 inch) and millimetre variants (50mm)."""
    mm_match = _SIZE_MM_RE.search(text)
    if mm_match:
        mm_val = round(float(mm_match.group(1)))
        nearest = min(MM_TO_TOKEN.keys(), key=lambda k: abs(k - mm_val))
        if abs(nearest - mm_val) <= 3:
            return MM_TO_TOKEN[nearest]

    inch_match = _SIZE_INCH_RE.search(text)
    if inch_match:
        raw = inch_match.group(1).strip().replace(" ", "-")
        if raw in _SIZE_TEXT_TO_TOKEN:
            return _SIZE_TEXT_TO_TOKEN[raw]
        raw_spaced = raw.replace("-", " ")
        if raw_spaced in _SIZE_TEXT_TO_TOKEN:
            return _SIZE_TEXT_TO_TOKEN[raw_spaced]
    return None


_MATERIAL_KEYWORDS = {
    "stainless_steel": ["stainless steel", "stainless"],
    "carbon_steel": ["carbon steel"],
    "galvanized_steel": ["galvanized steel", "galvanized"],
    "brass": ["brass"],
    "copper": ["copper"],
    "pvc": ["pvc"],
}
_THREAD_KEYWORDS = {
    "npt": ["npt"],
    "bsp": ["bsp"],
    "compression": ["compression"],
    "sweat": ["sweat/solder", "sweat", "solder"],
    "flanged": ["flanged"],
    "socket": ["socket"],
}
_PRESSURE_KEYWORDS = {
    "class_600": ["class 600", "cl600", "cl 600"],
    "class_300": ["class 300", "cl300", "cl 300"],
    "class_150": ["class 150", "cl150", "cl 150"],
    "class_125": ["class 125", "cl125", "cl 125"],
}
_SCHEDULE_KEYWORDS = {
    "sch80": ["schedule 80", "sch 80", "sch80"],
    "sch40": ["schedule 40", "sch 40", "sch40"],
    "sch10": ["schedule 10", "sch 10", "sch10"],
}
_PRODUCT_TYPE_KEYWORDS = {
    "elbow_90": ["90 elbow", "90° elbow", "90 degree elbow", "elbow 90", "elbow, 90"],
    "elbow_45": ["45 elbow", "45° elbow", "45 degree elbow", "elbow 45", "elbow, 45"],
    "tee": ["tee"],
    "coupling": ["coupling"],
    "union": ["union"],
    "reducer": ["reducer"],
    "cap": ["cap"],
    "plug": ["plug"],
    "nipple": ["nipple"],
    "ball_valve": ["ball valve"],
    "gate_valve": ["gate valve"],
    "check_valve": ["check valve"],
    "flange": ["flange"],
}


def _detect_keyword(text_lower: str, keyword_map: dict) -> Optional[str]:
    # Word-boundary matching: naive substring search would let "steel"
    # falsely match the "tee" product-type keyword, etc. Longer phrases
    # are checked first so e.g. "90 elbow" wins over a bare "elbow".
    all_phrases = [(key, phrase) for key, phrases in keyword_map.items() for phrase in phrases]
    all_phrases.sort(key=lambda kp: len(kp[1]), reverse=True)
    for key, phrase in all_phrases:
        if re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text_lower):
            return key
    return None


@dataclass
class DetectedAttributes:
    product_type: Optional[str] = None
    size: Optional[str] = None
    material: Optional[str] = None
    thread_type: Optional[str] = None
    pressure_rating: Optional[str] = None
    schedule: Optional[str] = None


def detect_attributes(text: str) -> DetectedAttributes:
    text_lower = text.lower()
    return DetectedAttributes(
        product_type=_detect_keyword(text_lower, _PRODUCT_TYPE_KEYWORDS),
        size=normalize_size_token(text_lower),
        material=_detect_keyword(text_lower, _MATERIAL_KEYWORDS),
        thread_type=_detect_keyword(text_lower, _THREAD_KEYWORDS),
        pressure_rating=_detect_keyword(text_lower, _PRESSURE_KEYWORDS),
        schedule=_detect_keyword(text_lower, _SCHEDULE_KEYWORDS),
    )


# --- Scoring -------------------------------------------------------------

@dataclass
class Candidate:
    sku_code: str
    score: float
    excluded: bool = False


@dataclass
class MatchResult:
    status: str  # "matched" | "escalated"
    matched_sku: Optional[str] = None
    confidence: Optional[float] = None
    reasoning: str = ""
    escalation_reason: Optional[str] = None
    candidates: list = field(default_factory=list)  # [{"sku_code":..., "confidence":...}]


def _score_candidate(detected: DetectedAttributes, sku) -> Optional[float]:
    """Returns None if the candidate is excluded (a detected attribute
    conflicts with this SKU), else a 0..1 score."""
    relevant_weight = 0.0
    achieved_weight = 0.0
    for attr, weight in ATTR_WEIGHTS.items():
        sku_val = getattr(sku, attr)
        det_val = getattr(detected, attr)
        if sku_val is None:
            continue  # attribute not applicable to this SKU, no contribution either way
        relevant_weight += weight
        if det_val is None:
            continue  # not mentioned in the line -> neither match nor conflict
        if det_val == sku_val:
            achieved_weight += weight
        else:
            return None  # explicit conflict -> not a candidate

    if relevant_weight == 0:
        return 1.0
    return achieved_weight / relevant_weight


def match_line(
    skus: list,
    raw_text: str,
    requested_sku_text: Optional[str] = None,
    threshold: float = None,
) -> MatchResult:
    """skus: list of SKU ORM objects (the full catalog, or a pre-filtered
    subset) available for matching."""
    threshold = MATCH_THRESHOLD if threshold is None else threshold

    # 1. Verbatim SKU lookup
    if requested_sku_text:
        for sku in skus:
            if sku.sku_code == requested_sku_text.strip():
                return MatchResult(
                    status="matched",
                    matched_sku=sku.sku_code,
                    confidence=1.0,
                    reasoning=f"Verbatim SKU '{sku.sku_code}' printed on the PO and found in catalog.",
                )

    # 2. Description-based matching
    detected = detect_attributes(raw_text)

    if detected.product_type is None:
        return MatchResult(
            status="escalated",
            escalation_reason="no_candidate_found",
            reasoning="Could not identify a product type from the line text.",
            candidates=[],
        )

    pool = [s for s in skus if s.product_type == detected.product_type]

    scored: list[Candidate] = []
    for sku in pool:
        score = _score_candidate(detected, sku)
        if score is None:
            continue
        # light fuzzy-text tiebreaker so near-identical scores still order sensibly
        fuzzy_bonus = fuzz.token_sort_ratio(raw_text.lower(), sku.description.lower()) / 100.0 * 0.001
        scored.append(Candidate(sku_code=sku.sku_code, score=score + fuzzy_bonus))

    if not scored:
        return MatchResult(
            status="escalated",
            escalation_reason="no_candidate_found",
            reasoning="No catalog SKU matches the detected product type and attributes.",
            candidates=[],
        )

    scored.sort(key=lambda c: c.score, reverse=True)
    top_score = scored[0].score
    tied = [c for c in scored if top_score - c.score <= 0.1]

    reported_confidence = round(min(top_score, 0.65) if len(tied) > 1 else top_score, 4)
    candidates_payload = [
        {"sku_code": c.sku_code, "confidence": round(min(c.score, 0.65) if len(tied) > 1 else c.score, 4)}
        for c in scored[:5]
    ]

    if reported_confidence < threshold:
        reason = _pick_escalation_reason(detected, tied, pool)
        return MatchResult(
            status="escalated",
            escalation_reason=reason,
            reasoning=(
                f"Top candidate confidence {reported_confidence:.2f} is below the "
                f"{threshold:.2f} threshold; escalating rather than guessing."
            ),
            candidates=candidates_payload,
        )

    top = scored[0]
    return MatchResult(
        status="matched",
        matched_sku=top.sku_code,
        confidence=reported_confidence,
        reasoning=f"Matched by description attributes (confidence {reported_confidence:.2f}).",
        candidates=candidates_payload,
    )


def _pick_escalation_reason(detected: DetectedAttributes, tied: list, pool: list) -> str:
    if len(tied) < 2:
        return "no_candidate_found"
    tied_codes = {c.sku_code for c in tied}
    tied_skus = [s for s in pool if s.sku_code in tied_codes]
    for attr in ESCALATION_ATTR_PRIORITY:
        if getattr(detected, attr) is not None:
            continue  # this attribute was specified, not the ambiguity source
        values = {getattr(s, attr) for s in tied_skus}
        if len(values) > 1:
            return attr
    return "no_candidate_found"


# --- MOQ -------------------------------------------------------------------

def apply_moq(sku, requested_qty: float) -> tuple[float, bool]:
    """Returns (adjusted_qty, was_adjusted)."""
    if requested_qty is None:
        return None, False
    if requested_qty < sku.moq:
        return float(sku.moq), True
    return float(requested_qty), False

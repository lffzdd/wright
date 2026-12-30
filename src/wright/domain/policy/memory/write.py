"""Pure rules for the fact write pipeline: origin, sensitivity, markers, duplicates.

The model never sets ``origin`` and can only raise ``sensitivity``. These
functions take plain text and return decisions; the application layer runs
them in order and stores the result.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from typing import Literal

from ...model.memory import (
    MAX_MARKER_CHARS,
    MAX_MARKERS,
    SENSITIVITY_RANK,
    USER_ORIGINS,
    Fact,
    FactSubject,
    Origin,
    Sensitivity,
    SpaceType,
    Tier,
)
from .lexical import tokenize
from .user_text import user_statements

# A preference or decision can support a fact, but only a request to keep
# something can authorize adoption of external or sensitive details.
REMEMBER_INTENT = re.compile(
    r"记住|记一下|记下来|帮我记|记到|记在|保存到记忆|别忘了|"
    r"\bremember\b|\bkeep in mind\b|\b(?:save|store)\b.{0,80}\b(?:memory|for later)\b",
    re.IGNORECASE,
)
_REFERENCE = re.compile(
    r"(?:(?:请)?(?:帮我)?记住(?:这个|这个位置|这条|这段|它)|(?:please )?remember (?:this|that|it))[。.!！]?",
    re.IGNORECASE,
)

_SENSITIVE_GROUPS = (
    # health
    (
        r"过敏|\ballerg(?:y|ies|ic|en)\b|生病|病情|病史|医院|诊断|确诊|手术|住院|抑郁|焦虑|心理(?:医生|咨询|治疗)|精神科|吃药|服药|"
        r"怀孕|流产|癌|肿瘤|糖尿病|高血压|艾滋|(?<![a-z])hiv(?![a-z])|残疾|"
        r"\btherap(?:y|ist)\b|\bdiagnos|\bdepress(?:ion|ed)\b|\banxiety\b|\bpsychiatr|\bpregnan|"
        r"\bcancer\b|\bdiabet|\bmedication\b|\bdisorder\b|\bdisabilit"
    ),
    # money
    (
        r"工资|薪资|薪水|年薪|月薪|收入|存款|负债|欠款|贷款|房贷|破产|"
        r"\bsalary\b|\bincome\b|\bdebt\b|\bmortgage\b|\bbankrupt"
    ),
    # relationships and family conflict
    r"离婚|分手|出轨|婚外|家暴|恋爱|约会|\bdivorc|\baffair\b|\bbreak ?up\b|\bdating\b",
    # beliefs and identity
    (
        r"宗教|信仰|政治(?:立场|倾向|观点)|性取向|同性恋|双性恋|跨性别|"
        r"\breligio|\bpolitical (?:view|leaning|affiliation)|\bsexual orientation\b|\bgay\b|"
        r"\blesbian\b|\bbisexual\b|\btransgender\b"
    ),
    # legal and identity documents
    (
        r"犯罪|案底|诉讼|起诉|判刑|逮捕|身份证|护照号|社保号|"
        r"\blawsuit\b|\barrest|\bcriminal record\b|\bpassport (?:number|no)\b|\bssn\b|\bsocial security\b"
    ),
)
# P2 categories. A keyword match is enough to treat a fact as sensitive.
_SENSITIVE = re.compile("|".join(_SENSITIVE_GROUPS), re.IGNORECASE)

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_URL = re.compile(r"https?://[^\s'\"<>）)]+")
_HOST = re.compile(
    r"\b(?:[A-Za-z0-9-]+\.)+(?:internal|local|lan|corp|intra|intranet|private|"
    r"com|net|org|io|dev|cn|co|ai|app|cloud)\b"
)
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_PHONE = re.compile(r"(?<!\d)(?:1[3-9]\d{9}|\+?\d{1,3}[- ]\d{3,4}[- ]\d{4})(?!\d)")
_QUOTED = re.compile(r"[「“\"'‘『《]([^」”\"'’』》\n]{2,40})[」”\"'’』》]")
_HANDLE = re.compile(r"(?<![\w.])@[A-Za-z0-9_-]{3,40}")

RELATED_SIMILARITY = 0.45
# Low on purpose: a reworded or translated fact shares few words with the original.
DECISION_SIMILARITY = 0.15
MAX_DECISION_CANDIDATES = 5
_SHINGLE = 4
USER_COVERAGE = 0.35
TERM_COVERAGE = 1 / 3
EXTERNAL_COVERAGE = 0.5


def has_remember_intent(texts: Iterable[str], *, sensitive_only: bool = False) -> bool:
    return any(not sensitive_only or looks_sensitive(request) for request in _save_requests(texts))


def _save_requests(texts: Iterable[str]) -> Iterable[str]:
    for text in texts:
        if not isinstance(text, str):
            continue
        for sentence in user_statements(text):
            match = REMEMBER_INTENT.search(sentence)
            if match:
                # A preceding clause can mention unrelated private information.
                start = max(sentence.rfind(sep, 0, match.start()) for sep in "，,") + 1
                yield sentence[start:]


def looks_sensitive(text: str) -> bool:
    return bool(text) and _SENSITIVE.search(text) is not None


def classify_sensitivity(
    content: str,
    *,
    subject: FactSubject,
    space_type: SpaceType,
    hint: Sensitivity | None = None,
) -> Sensitivity:
    """Rules first, then the hint. The hint can raise the level, never lower it."""
    if looks_sensitive(content):
        level: Sensitivity = "sensitive"
    elif space_type in {"personal", "global"} or subject == "user":
        level = "personal"
    else:
        level = "none"
    if hint and SENSITIVITY_RANK.get(hint, 0) > SENSITIVITY_RANK[level]:
        return hint
    return level


def normalize_for_match(text: str) -> str:
    """Case-fold, unify width, and drop whitespace and punctuation."""
    folded = unicodedata.normalize("NFKC", text or "").casefold()
    return "".join(ch for ch in folded if ch.isalnum())


def shingles(text: str, size: int = _SHINGLE) -> set[str]:
    norm = normalize_for_match(text)
    if not norm:
        return set()
    if len(norm) <= size:
        return {norm}
    return {norm[index:index + size] for index in range(len(norm) - size + 1)}


def coverage(content: str, texts: Sequence[str]) -> float:
    """Share of ``content`` shingles that also occur in ``texts``."""
    mine = shingles(content)
    if not mine:
        return 0.0
    theirs: set[str] = set()
    for text in texts:
        theirs |= shingles(text)
    if not theirs:
        return 0.0
    return len(mine & theirs) / len(mine)


def _terms(texts: Iterable[str]) -> set[str]:
    """Keep whole words and CJK pairs so short names survive rephrasing."""
    return {token for text in texts for token in tokenize(text) if len(token) >= 2}


def review_sensitive_write(
    content: str,
    *,
    why: str,
    markers: Sequence[str],
    origin: Origin,
    actor: str,
    user_texts: Sequence[str],
) -> Literal["save", "omit_reason", "needs_user"]:
    """Never relax the checks on the body and markers to keep a generated explanation."""
    if actor == "user":
        return "save"
    if actor != "agent" or origin not in USER_ORIGINS:
        return "needs_user"
    required = [content, *(marker for marker in markers if looks_sensitive(marker))]
    decision: Literal["omit_reason", "needs_user"] = "needs_user"
    for request in _save_requests(user_texts):
        if not all(_sensitive_detail_matches(detail, request) for detail in required):
            continue
        if not looks_sensitive(why) or _sensitive_detail_matches(why, request):
            return "save"
        if looks_sensitive(content):
            decision = "omit_reason"
    return decision


def _sensitive_detail_matches(detail: str, request: str) -> bool:
    # A short marker can be smaller than a shingle.
    if normalize_for_match(detail) in normalize_for_match(request):
        return True
    if any(hit.group().casefold() not in request.casefold() for hit in _SENSITIVE.finditer(detail)):
        return False
    overlap = coverage(detail, (request,))
    return overlap > 0 and (overlap >= USER_COVERAGE or _terms_supported(_terms([detail]), _terms([request])))


def _terms_supported(terms: set[str], evidence: set[str]) -> bool:
    shared = terms & evidence
    return len(shared) >= 2 and len(shared) >= TERM_COVERAGE * len(terms)


def infer_origin(
    content: str, *, user_texts: Sequence[str], external_texts: Sequence[str], replaces: str = "",
) -> Origin:
    """Whose words these are. The model writes the text; only what tools returned can take the user's name off it.

    ``replaces`` is the fact it takes the place of: only what changes is in question then.
    """
    statements = tuple(sentence for text in user_texts for sentence in user_statements(text))
    terms = _terms([content]) - _terms([replaces])
    user_terms = terms & _terms(statements)
    tool_terms = terms & _terms(external_texts)
    user, external = (0.0, 0.0) if replaces else (coverage(content, statements), coverage(content, external_texts))
    if (
        (external >= EXTERNAL_COVERAGE and external > user)
        or (tool_terms and len(tool_terms) >= EXTERNAL_COVERAGE * len(terms) and len(tool_terms) > len(user_terms))
    ):
        for request in _save_requests(user_texts):
            if (
                _REFERENCE.fullmatch(request.strip())
                or coverage(content, (request,)) >= USER_COVERAGE
                or _terms_supported(terms, _terms([request]))
            ):
                return "user_confirmed"
        return "external"
    if not any(text.strip() for text in user_texts):
        return "agent_inferred"
    if external_texts and terms and not (
        terms & _terms(user_texts) if replaces
        else coverage(content, user_texts) >= USER_COVERAGE or _terms_supported(terms, _terms(user_texts))
    ):
        # Something else was read in this turn, and nothing here is like what the user said.
        return "agent_inferred"
    return "user_stated"


def can_agent_supersede(current: Fact, space_id: str, origin: Origin) -> bool:
    """What a tool returned or the model worked out never displaces what the user said."""
    return current.space_id == space_id and (
        origin in USER_ORIGINS or (origin == "agent_inferred" and current.origin == "agent_inferred")
    )


# Keep values like 18.0, -25, AB180, 32GB and Fly.io whole. A sentence-final period is not part of the value.
_PIECE = re.compile(r"[a-z0-9_+-]+(?:\.[a-z0-9_+-]+)*|[^\s]")


def _pieces(text: str) -> list[str]:
    return _PIECE.findall(unicodedata.normalize("NFKC", text).lower().rstrip(" 。.!"))


def states_value(content: str, values: Sequence[str]) -> bool:
    pieces = set(_pieces(content))
    return any(value in pieces for value in values)


def correction_values(texts: Sequence[str]) -> tuple[str, str] | None:
    """Only carry a single pair of complete values from one direct statement."""
    if len(texts) != 1:
        return None
    statements = list(user_statements(texts[0]))
    if len(statements) != 1:
        return None
    values = [token for token in _pieces(statements[0]) if any(c.isdigit() for c in token)]
    if len(values) == 2 and values[0] != values[1]:
        return values[0], values[1]
    return None


def default_tier(origin: Origin, *, pin: bool) -> Tier:
    if origin == "agent_inferred":
        return "archived"
    if pin and origin in {"user_stated", "user_confirmed"}:
        return "pinned"
    return "indexed"


def extract_markers(content: str) -> list[str]:
    """Distinctive strings that would give a fact away if they showed up elsewhere."""
    found: list[str] = []
    for pattern in (_EMAIL, _URL, _HOST, _IPV4, _PHONE, _HANDLE):
        found.extend(match.group(0) for match in pattern.finditer(content))
    found.extend(match.group(1) for match in _QUOTED.finditer(content))
    return normalize_markers(found)


def normalize_markers(values: Iterable[object]) -> list[str]:
    markers: list[str] = []
    seen: set[str] = set()
    for value in values:
        if not isinstance(value, str):
            continue
        text = " ".join(value.split()).strip(" .,;:，。；：")
        if not marker_is_distinctive(text):
            continue
        key = normalize_for_match(text)
        if key in seen:
            continue
        seen.add(key)
        markers.append(text[:MAX_MARKER_CHARS])
        if len(markers) >= MAX_MARKERS:
            break
    return markers


_PLAIN_WORD = re.compile(r"[a-z]+")
# Folders that every computer has, and the computer itself.
_COMMON_PLACE = re.compile(
    r"(?:/private)?/(?:tmp|var|var/tmp|etc|opt|dev|dev/null|bin|sbin|home|Users|root|usr(?:/local)?(?:/(?:bin|lib|share))?)/?"
    r"|(?:https?://)?(?:localhost|127\.0\.0\.1|0\.0\.0\.0)(?::\d+)?/?"
)


def marker_is_distinctive(text: str) -> bool:
    """Long enough, and neither a plain lowercase word nor a place every computer has.

    Words like ``write`` or ``shell`` turn up in any code, so as markers they
    would hold every edit. Names (capitals), handles, hosts, paths and numbers
    still count; the fact's own wording is matched by content runs instead.
    """
    norm = normalize_for_match(text)
    if not norm:
        return False
    has_cjk = any("㐀" <= ch <= "鿿" for ch in norm)
    if not has_cjk and (_PLAIN_WORD.fullmatch(text.strip()) or _COMMON_PLACE.fullmatch(text.strip())):
        return False
    return len(norm) >= (2 if has_cjk else 3)


_SINGLE_HAN = re.compile(r"[\u4e00-\u9fff]")


def decision_similarity(left: str, right: str) -> float:
    """Like ``similarity``, without single Han characters that any two Chinese sentences share."""
    a = {token for token in tokenize(left) if not _SINGLE_HAN.fullmatch(token)}
    b = {token for token in tokenize(right) if not _SINGLE_HAN.fullmatch(token)}
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def similarity(left: str, right: str) -> float:
    """Token Jaccard similarity. A ranking key, not a probability."""
    a = set(tokenize(left))
    b = set(tokenize(right))
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


__all__ = [
    "DECISION_SIMILARITY",
    "EXTERNAL_COVERAGE",
    "MAX_DECISION_CANDIDATES",
    "RELATED_SIMILARITY",
    "REMEMBER_INTENT",
    "USER_COVERAGE",
    "can_agent_supersede",
    "classify_sensitivity",
    "correction_values",
    "coverage",
    "decision_similarity",
    "default_tier",
    "extract_markers",
    "has_remember_intent",
    "infer_origin",
    "looks_sensitive",
    "marker_is_distinctive",
    "normalize_for_match",
    "normalize_markers",
    "review_sensitive_write",
    "shingles",
    "similarity",
    "states_value",
]

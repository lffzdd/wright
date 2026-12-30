"""Pure rules for the fact write pipeline: origin, sensitivity, markers, duplicates.

The model never sets ``origin`` and can only raise ``sensitivity``. These
functions take plain text and return decisions; the application layer runs
them in order and stores the result.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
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
from .user_text import declines_storage, user_statements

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
    content: str,
    *,
    user_texts: Sequence[str],
    external_texts: Sequence[str],
    project: bool = False,
) -> Origin:
    """Compare the user's wording with evidence found only in tool results."""
    statements = tuple(sentence for text in user_texts for sentence in user_statements(text))
    terms = _terms([content])
    user_terms = terms & _terms(statements)
    tool_terms = terms & _terms(external_texts)
    user = coverage(content, statements)
    external = coverage(content, external_texts)
    if (
        (external >= EXTERNAL_COVERAGE and external > user)
        or (len(tool_terms) >= EXTERNAL_COVERAGE * len(terms) and len(tool_terms) > len(user_terms))
    ):
        for request in _save_requests(user_texts):
            if (
                _REFERENCE.fullmatch(request.strip())
                or coverage(content, (request,)) >= USER_COVERAGE
                or _terms_supported(terms, _terms([request]))
            ):
                return "user_confirmed"
        return "external"
    if directly_stated(content, user_texts) or (
        project and any(directly_stated(scope + content, user_texts) for scope in ("这个项目", "这个仓库"))
    ):
        return "user_stated"
    return "agent_inferred"


def can_agent_supersede(current: Fact, space_id: str, origin: Origin) -> bool:
    """Main-agent corrections need evidence even when the old record was inferred."""
    return current.space_id == space_id and origin in USER_ORIGINS


# Keep values like 18.0, -25, AB180, 32GB and Fly.io whole on both sides
# of the evidence check. A sentence-final period is not part of the value.
_PIECE = re.compile(r"[a-z0-9_+-]+(?:\.[a-z0-9_+-]+)*|[^\s]")


def _pieces(text: str) -> list[str]:
    return _PIECE.findall(unicodedata.normalize("NFKC", text).lower().rstrip(" 。.!"))


def _supports_edit(statement: list[str], span: list[str], *, insertion: bool) -> bool:
    if insertion:
        # An added explanation may condense the statement (已经迁移 -> 已迁移).
        # Each whole token must still appear in order in that statement.
        remaining = iter(statement)
        return all(token in remaining for token in span)
    return any(statement[i:i + len(span)] == span for i, token in enumerate(statement) if token == span[0])


_CLAUSE_BREAKS = frozenset({",", "，", ";", "；", ":", "：", "、"})


def _whole_clauses(statement: list[str], proposal: list[str]) -> bool:
    """``proposal`` is one or more consecutive clauses of ``statement``, never part of one.

    Starting mid-clause could drop a leading negation or condition.
    """
    size = len(proposal)
    for start in range(len(statement) - size + 1):
        end = start + size
        if statement[start:end] == proposal and (start == 0 or statement[start - 1] in _CLAUSE_BREAKS) \
                and (end == len(statement) or statement[end] in _CLAUSE_BREAKS):
            return True
    return False


def _without_request(source: str) -> str:
    request = REMEMBER_INTENT.search(source)
    if request and source[:request.start()].strip().casefold() in ("", "请", "请长期", "please"):
        return re.sub(r"^that\s+", "", source[request.end():].lstrip(" ：:，,"), flags=re.IGNORECASE)
    return source.strip()


def directly_stated(content: str, texts: Sequence[str]) -> bool:
    """Use complete clauses so a shared substring cannot lose a negation or unit."""
    proposal = _pieces(content)
    if not proposal:
        return False
    for text in texts:
        for source in user_statements(text):
            if _whole_clauses(_pieces(source), proposal):
                return True
            words = _pieces(_without_request(source))
            if _whole_clauses(words, proposal):
                return True
            if proposal[:2] == ["用", "户"] and _whole_clauses(words, ["我", *proposal[2:]]):
                return True
    return False


def stated_sentence(content: str, texts: Sequence[str]) -> str:
    """The user's own sentence that ``content`` rewords, to be copied instead; empty when none is clearly meant.

    Only a hint: what is copied from it is checked like any other proposal. A sentence with private
    details is not repeated, since the proposal may have left them out on purpose.
    """
    best, score = "", 0.0
    for sentence in dict.fromkeys(
        _without_request(part.strip()).strip() for text in texts for part in user_statements(text)
    ):
        if sentence and resembles_statement(content, (sentence,)) and (found := coverage(content, (sentence,))) > score:
            best, score = sentence, found
    return "" if looks_sensitive(best) else best


def resembles_statement(content: str, texts: Sequence[str]) -> bool:
    """Overlap can flag a questionable paraphrase but cannot establish authority."""
    statements = tuple(sentence for text in texts for sentence in user_statements(text))
    return coverage(content, statements) >= USER_COVERAGE or _terms_supported(_terms([content]), _terms(statements))


def conflicts_with_statement(content: str, texts: Sequence[str], existing: Iterable[Fact] = ()) -> bool:
    """Reject altered quotations without treating every synthesis as a quote."""
    if directly_stated(content, texts):
        return False
    proposal = _pieces(content)
    # A scoped copy of a default can go stale as soon as the default changes.
    # Check all its tokens in order, even if the extractor inserted qualifiers.
    for fact in existing:
        prior = _pieces(fact.content)
        if 1 < len(prior) < len(proposal) and _supports_edit(proposal, prior, insertion=True):
            return True
    for text in texts:
        for statement in user_statements(text):
            original = _pieces(_without_request(statement))
            if not original or not proposal or original == proposal:
                continue
            edits = SequenceMatcher(None, original, proposal, autojunk=False).get_opcodes()
            changes = [edit for edit in edits if edit[0] != "equal"]
            if len(changes) == 1 and len(edits) > 1 and changes[0][0] == "replace":
                return True
    return False


def removed_values(old: str, new: str) -> tuple[str, ...]:
    """Values with a digit that ``old`` states and ``new`` no longer does, compared whole."""
    before, after = _pieces(old), _pieces(new)
    edits = SequenceMatcher(None, before, after, autojunk=False).get_opcodes()
    removed = (token for tag, i1, i2, _, _ in edits if tag in ("replace", "delete") for token in before[i1:i2])
    return tuple(dict.fromkeys(token for token in removed if any(ch.isdigit() for ch in token)))


def states_value(content: str, values: Sequence[str]) -> bool:
    pieces = set(_pieces(content))
    return any(value in pieces for value in values)


def named_targets(candidates: Sequence[Fact], statements: Iterable[str]) -> set[str]:
    """Match distinctive labels across all candidates, independent of display order."""
    def labels(text: str) -> set[str]:
        return {word for word in tokenize(text) if len(word) > 1 and not any(c.isdigit() for c in word)}

    mentioned = {word for text in statements for sentence in user_statements(text) for word in labels(sentence)}
    owners: dict[str, str] = {}
    for fact in candidates:
        for label in labels(fact.content) & mentioned:
            owners[label] = "" if label in owners else fact.id
    return {owner for owner in owners.values() if owner}


def correction_values(texts: Sequence[str]) -> tuple[str, str] | None:
    """Only carry a single pair of complete values from one direct statement."""
    if len(texts) != 1 or declines_storage(texts[0]):
        return None
    statements = list(user_statements(texts[0]))
    if len(statements) != 1:
        return None
    values = [token for token in _pieces(statements[0]) if any(c.isdigit() for c in token)]
    if len(values) == 2 and values[0] != values[1]:
        return values[0], values[1]
    return None


def bare_correction(content: str, old: str) -> tuple[str, str] | None:
    """The two values, when ``content`` only corrects the value in ``old`` and no longer says what it belongs to."""
    pair = correction_values((content,))
    if pair is None or not states_value(old, [pair[0]]):
        return None

    def subjects(text: str) -> set[str]:
        # Short English words such as "is" say nothing about what is meant.
        return {
            term for term in _terms([text])
            if not any(ch.isdigit() for ch in term) and (len(term) >= 4 or not term.isascii())
        }

    return None if subjects(content) & subjects(old) else pair


@dataclass(frozen=True)
class PendingCorrection:
    old: str
    new: str
    versions: tuple[tuple[str, int], ...]

    @classmethod
    def capture(cls, values: tuple[str, str], candidates: Sequence[Fact]) -> PendingCorrection | None:
        old, new = values
        matches = [fact for fact in candidates if states_value(fact.content, [old])]
        if len(matches) < 2 or any(fact.sensitivity == "sensitive" for fact in matches):
            return None
        return cls(old, new, tuple(sorted((fact.id, fact.revision) for fact in matches)))

    def selects(self, target: Fact, proposal: str, texts: Sequence[str]) -> bool:
        """Only a short direct label can complete the exact pending substitution."""
        if (target.id, target.revision) not in self.versions or len(texts) != 1:
            return False
        reply = texts[0].strip()
        if list(user_statements(reply)) != [reply]:
            return False
        label = reply.rstrip("。.!！").removesuffix("那条").strip()
        before = _pieces(target.content)
        return (
            len(label) >= 2 and label.casefold() in target.content.casefold()
            and before.count(self.old) == 1
            and _pieces(proposal) == [self.new if token == self.old else token for token in before]
        )


def adds_scope(old: str, new: str, texts: Sequence[str]) -> bool:
    """Check for a qualifier before the old subject, even if omitted in the proposal."""
    before, after = _pieces(old), _pieces(new)
    if before == after or len(before) < 2:
        return False
    # A temporal lead-in can introduce an ordinary change. Other qualifiers
    # need to be kept with the rule, without displacing the unqualified one.
    for source in (new, *(s for text in texts for s in user_statements(text))):
        words = _pieces(_without_request(source))
        match = SequenceMatcher(None, before, words, autojunk=False).find_longest_match()
        if match.a or not match.b or match.size < 2:
            continue
        prefix = words[:match.b]
        if directly_stated(new, texts):
            start = max((i + 1 for i, word in enumerate(prefix) if word in _CLAUSE_BREAKS), default=0)
            prefix = prefix[start:]
        if not prefix or "".join(prefix) in {"以后", "今后", "fromnowon"}:
            continue
        if match.size == len(before) or before[match.size:] != words[match.b + match.size:]:
            return True
    return False


def replacement_origin(replaced: Fact, content: str, texts: Sequence[str], external: Sequence[str]) -> Origin:
    """Require direct evidence for each edit before displacing a user's fact."""
    if content.rstrip("。.!！") == replaced.content.rstrip("。.!！"):
        return replaced.origin
    before, after = _pieces(replaced.content), _pieces(content)
    edits = SequenceMatcher(None, before, after, autojunk=False).get_opcodes()
    spans = [(tag, after[start:end]) for tag, _, _, start, end in edits if tag in ("replace", "insert")]
    if not spans:
        return "agent_inferred"
    drops_text = any(tag == "delete" for tag, *_ in edits)

    def supported_by(sources: Iterable[str]) -> bool:
        statements = [_pieces(source) for source in sources]
        # A substring can omit a leading qualifier or negation. A deletion
        # alongside another edit needs a full statement of the new rule.
        if drops_text:
            return any(_whole_clauses(statement, after) for statement in statements)
        return all(
            any(_supports_edit(statement, span, insertion=tag == "insert") for statement in statements)
            for tag, span in spans
        )

    if supported_by(sentence for text in texts for sentence in user_statements(text)):
        return "user_stated"
    if supported_by(external):
        if any(_REFERENCE.fullmatch(request.strip()) for request in _save_requests(texts)):
            return "user_confirmed"
        return "external"
    # Fuzzy overlap could give a partial number or a single supported edit
    # authority over all changes in the proposal.
    return "agent_inferred"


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
    "PendingCorrection",
    "adds_scope",
    "bare_correction",
    "can_agent_supersede",
    "classify_sensitivity",
    "conflicts_with_statement",
    "correction_values",
    "coverage",
    "decision_similarity",
    "default_tier",
    "directly_stated",
    "extract_markers",
    "has_remember_intent",
    "infer_origin",
    "looks_sensitive",
    "marker_is_distinctive",
    "named_targets",
    "normalize_for_match",
    "normalize_markers",
    "removed_values",
    "replacement_origin",
    "resembles_statement",
    "review_sensitive_write",
    "shingles",
    "similarity",
    "stated_sentence",
    "states_value",
]

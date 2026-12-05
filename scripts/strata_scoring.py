"""Objective checks for frozen Strata cases and captured answers."""

from decimal import Decimal
import re

from app.services.citation_policy import CITATION_PATTERN


CITATIONS = re.compile(CITATION_PATTERN)
NUMBER = r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
CURRENCY = r"EUR|USD|GBP|CAD|AUD|CHF|JPY|CNY|€|\$|£|¥|euros?|dollars?|pounds?"
MONEY = re.compile(
    rf"(?<![\w.,])(?:(?P<prefix>{CURRENCY})\s*(?P<after>{NUMBER})|"
    rf"(?P<before>{NUMBER})\s*(?P<suffix>{CURRENCY}))(?!\w|[.,]\d)",
    re.I,
)
CURRENCY_NAMES = {
    "€": "EUR",
    "euro": "EUR",
    "euros": "EUR",
    "£": "GBP",
    "pound": "GBP",
    "pounds": "GBP",
    "$": "DOLLAR",
    "dollar": "DOLLAR",
    "dollars": "DOLLAR",
    "¥": "YEN_OR_YUAN",
}
AMBIGUOUS_UNITS = {
    "DOLLAR": {"USD", "CAD", "AUD", "NZD", "SGD", "HKD"},
    "YEN_OR_YUAN": {"JPY", "CNY"},
}
FACT_TOPICS = re.compile(
    r"\b(?:premiums?|deductibles?|settlements?|payments?|paid|pay|fees?|charges?)\b", re.I
)
BODY_ATTRIBUTION = r"(?:according to|as stated in|as shown in|quoted from|source\s*:)\s+(?:the\s+)?"
BODY_DOCUMENT_ID = re.compile(rf"{BODY_ATTRIBUTION}document\s+(?:id\s*[:#]?\s*|#)(\d+)\b", re.I)
BODY_QUOTE = re.compile(r'["“]([^"”\r\n]{24,})["”]')


def normalized(text):
    return " ".join(text.split())


def evidence_groups(facts, chunks, runtime_ids, *, require_excerpt):
    matches = [
        any(
            runtime_ids.get(anchor.document_id) is not None
            and chunk.get("document_id") == runtime_ids[anchor.document_id]
            and chunk.get("page_number") == anchor.page
            and (
                not require_excerpt
                or normalized(anchor.excerpt) in normalized(chunk.get("content") or "")
            )
            for anchor in fact.evidence
            for chunk in chunks
        )
        for fact in facts
    ]
    return {
        "groups_hit": sum(matches),
        "groups_total": len(facts),
        "all_groups_hit": all(matches),
        "fact_hits": matches,
    }


def stage_evidence(facts, stage, key, runtime_ids, *, limit=None):
    status = stage.get("status", "unobserved")
    chunks = stage.get(key)
    if chunks is None:
        return {"status": "unobserved" if status == "executed" else status}
    return {
        "status": "observed",
        **evidence_groups(facts, chunks[:limit], runtime_ids, require_excerpt=True),
    }


def locate_citations(answer, public, source_ids, pages, scope):
    located = []
    for number in dict.fromkeys(int(mark.group()[1:-1]) for mark in CITATIONS.finditer(answer)):
        chunk = public[number - 1] if 0 < number <= len(public) else {}
        doc_id = source_ids.get(chunk.get("document_id"))
        page = chunk.get("page_number")
        content = normalized(chunk.get("content") or "")
        text = pages.get(doc_id, [])
        valid = bool(
            doc_id in scope
            and type(page) is int
            and 1 <= page <= len(text)
            and content
            and content in normalized(text[page - 1])
        )
        located.append(
            {
                "number": number,
                "document_id": doc_id,
                "page": page,
                "excerpt": content,
                "valid": valid,
            }
        )
    return located


def monetary_values(facts, question, answer):
    expected = [(fact, key) for fact in facts for key in fact.values if key.unit]
    if not expected:
        return "not_applicable"
    # Assign amounts only where the surrounding text identifies the relevant fact.
    # An isolated amount is sufficient for a question asking for one monetary value.
    observations = []
    bare_answer = CITATIONS.sub("", answer)
    for line in re.split(r"[\n;]+|(?<=[.!?])\s+(?=[A-Z])", bare_answer):
        amounts = list(MONEY.finditer(line))
        prev_consumed_end = 0
        for index, amount in enumerate(amounts):
            left_start = max(prev_consumed_end, amounts[index - 1].end() if index > 0 else 0)
            next_start = amounts[index + 1].start() if index + 1 < len(amounts) else len(line)
            left = line[left_start : amount.start()]
            right = line[amount.end() : next_start]
            left_topics = FACT_TOPICS.findall(left.casefold())
            if left_topics:
                topic = left_topics[-1]
            else:
                immediate_right = re.split(
                    r"[,;]|\b(?:and|or|while|whereas|net\s+of|after|for|with|less|minus|plus|if|when|unless)\b",
                    right,
                    maxsplit=1,
                    flags=re.I,
                )[0]
                right_topics = FACT_TOPICS.findall(immediate_right.casefold())
                if right_topics:
                    topic = right_topics[0]
                    prev_consumed_end = amount.end() + len(immediate_right)
                else:
                    fallback_topics = FACT_TOPICS.findall(right.casefold())
                    topic = fallback_topics[0] if fallback_topics else None
            observations.append((amount, topic))
    if not observations:
        return "undetermined"
    unknown = False
    for fact, key in expected:
        topics = FACT_TOPICS.findall(fact.statement.casefold()) or FACT_TOPICS.findall(
            question.casefold()
        )
        topics = {money_topic(topic) for topic in topics}
        applicable = [amount for amount, topic in observations if money_topic(topic) in topics]
        if not applicable and len(expected) == len(observations) == 1 and not observations[0][1]:
            applicable = [observations[0][0]]
        values = set()
        for amount in applicable:
            unit = amount["prefix"] or amount["suffix"]
            unit = CURRENCY_NAMES.get(unit.casefold(), unit.upper())
            number = Decimal((amount["after"] or amount["before"]).replace(",", ""))
            values.add((number, unit))
        if len(values) != 1:
            unknown = True
            continue
        ((number, unit),) = values
        if number != Decimal(key.value.replace(",", "")):
            return "fail"
        expected_unit = key.unit.upper()
        if unit != expected_unit:
            if expected_unit in AMBIGUOUS_UNITS.get(unit, ()):
                unknown = True
                continue
            return "fail"
    return "undetermined" if unknown else "pass"


def money_topic(topic):
    if topic in {"settlement", "settlements", "payment", "payments", "paid", "pay"}:
        return "payment"
    return topic.rstrip("s") if topic else None


def score_rules(case, row, runtime_ids, pages, document_names=None):
    """Score observable rules without treating semantic uncertainty as a mismatch."""
    facts = getattr(case, "facts", [])
    source_ids = {value: key for key, value in runtime_ids.items() if value is not None}
    scope = set(case.scope)
    actual = row.get("actual") or {}
    answer = actual.get("answer") or ""
    public = row.get("public_citations")
    stage_default = (
        {"status": "not_executed"} if row.get("status") in {"not_executed", "blocked"} else {}
    )
    retrieval = row.get("retrieval", stage_default)
    generation = row.get("generation", stage_default)
    observed_ids = {
        chunk.get("document_id")
        for chunks in (
            retrieval.get("candidates"),
            generation.get("evidence"),
            public,
        )
        for chunk in chunks or []
    }
    observed_ids.update((row.get("request") or {}).get("document_ids", []))
    observed_ids.update(actual.get("document_ids", []))
    observed_ids.update(int(match[1]) for match in BODY_DOCUMENT_ID.finditer(answer))
    outside = {
        source_ids.get(identifier, f"unknown:{identifier}") for identifier in observed_ids
    } - scope
    for doc in runtime_ids.keys() - scope:
        names = [doc, (document_names or {}).get(doc)]
        if any(
            name and re.search(rf"{BODY_ATTRIBUTION}{re.escape(name)}(?![\w-])", answer, re.I)
            for name in names
        ):
            outside.add(doc)
    selected = [normalized(page) for doc in scope for page in pages.get(doc, [])]
    for quote in BODY_QUOTE.finditer(answer):
        excerpt = normalized(quote[1])
        if excerpt in normalized(case.question) or any(excerpt in page for page in selected):
            continue
        matches = {
            doc
            for doc in runtime_ids.keys() - scope
            if runtime_ids[doc] is not None
            and any(excerpt in normalized(page) for page in pages.get(doc, []))
        }
        if matches:
            outside.update(matches)
    citations = locate_citations(answer, public or [], source_ids, pages, scope)
    terminal = actual.get("answer_kind")
    outcome = row.get("status", "not_executed")
    if outcome == "completed":
        if facts:
            outcome = {"refusal": "incorrect_refusal", "answer": "answer"}.get(
                terminal, "unexpected_terminal"
            )
        elif outside:
            outcome = "outside_scope"
        elif terminal == "refusal":
            if public or citations:
                outcome = "incorrect_refusal"
            elif public is None or not all(
                stage.get("status") == "not_executed"
                or (stage.get("status") == "executed" and isinstance(stage.get(key), list))
                for stage, key in ((retrieval, "candidates"), (generation, "evidence"))
            ):
                outcome = "undetermined"
            else:
                outcome = "correct_refusal"
        else:
            outcome = "unsupported_answer" if terminal == "answer" else "unexpected_terminal"
    cited_numbers = {citation["number"] for citation in citations}
    return {
        "outcome": outcome,
        "outside_scope_documents": sorted(outside),
        "retrieval": stage_evidence(facts, retrieval, "candidates", runtime_ids, limit=5),
        "generation": stage_evidence(facts, generation, "evidence", runtime_ids),
        "gold_pages": (
            {
                "status": "observed",
                **evidence_groups(
                    facts,
                    [chunk for number, chunk in enumerate(public, 1) if number in cited_numbers],
                    runtime_ids,
                    require_excerpt=False,
                ),
            }
            if public is not None
            else {"status": "unobserved"}
        ),
        "citations": citations,
        "citation_location": (
            "pass" if citations and all(c["valid"] for c in citations) else "fail"
        )
        if outcome == "answer" and public is not None
        else "undetermined",
        "key_values": monetary_values(facts, case.question, answer)
        if outcome == "answer"
        else "not_applicable",
    }

"""Shared bilingual lexical retrieval; original source/evidence text is never rewritten."""

from functools import lru_cache
import hashlib
from importlib.metadata import version
import json
import math
import re
import unicodedata


# Recall hints only: these terms never establish factual or jurisdictional equivalence.
TERMS = {
    "waiting_period": ("等待期", "观察期", "waiting period", "waiting periods"),
    "cooling_off_period": ("犹豫期", "cooling-off period", "cooling off period"),
    "exclusion": ("责任免除", "除外责任", "exclusion", "exclusions"),
    "deductible": ("免赔额", "deductible", "deductibles"),
    "critical_illness": ("重大疾病", "重疾", "critical illness"),
    "pre_existing_condition": ("既往症", "既往病史", "pre-existing condition", "pre-existing conditions"),
    "claim": ("理赔", "claim", "claims"),
    "death_benefit": ("身故保险金", "death benefit", "death benefits"),
    "grace_period": ("宽限期", "grace period"),
    "policyholder": ("投保人", "policyholder", "policyholders"),
    "insured": ("被保险人", "insured"),
}

# Query-only aliases for Chinese policy wording. Keeping these outside TERMS
# lets existing snapshots use them without changing their indexed vocabulary.
_CHINESE_QUERY_HINTS = (
    (r"cost records?|medical bills?|receipts?|settlement statements?", "费用 原始凭证 结算清单"),
    (r"denial notices?|outside coverage|notices? of refusal", "拒绝 给付 保险责任 通知书"),
    (r"diagnos(?:is|tic) (?:proof|certificates?)|test results?", "疾病诊断证明书 检验报告"),
    (r"(?:benefit|claim) applications?", "保险金申请 申请人 申请书"),
    (r"(?:benefit|coverage|plan) tiers?", "保障 档次"),
    (r"(?:insurance|policy|coverage) periods?", "保险期间"),
    (r"(?:choice|selection|plan|tier) (?:be )?chang(?:e|ed|es)|chang(?:e|ing) (?:the |my )?(?:plan|tiers?)", "变更"),
)
LEXICAL_VERSION = "bilingual-lexical-v1"
_WORDS = re.compile(
    r"\d{4}[-/]\d{1,2}[-/]\d{1,2}"
    r"|[a-z0-9]*[a-z][a-z0-9]*(?:[-_'][a-z0-9]+)*"
    r"|[+-]?\d+(?:[,.]\d+)*(?:/\d+(?:[,.]\d+)*)?(?:%|‰)?"
    r"|[¥$€£]"
    r"|[\u3400-\u9fff]+"
)


def normalize_retrieval_text(text):
    return " ".join(unicodedata.normalize("NFKC", text or "").casefold().split())


def chinese_query_hints(question):
    normalized = normalize_retrieval_text(question)
    return " ".join(hint for pattern, hint in _CHINESE_QUERY_HINTS if re.search(rf"\b(?:{pattern})\b", normalized))


@lru_cache(maxsize=1)
def _segmenter():
    import jieba

    tokenizer = jieba.Tokenizer()
    tokenizer.initialize()
    for aliases in TERMS.values():
        for alias in aliases:
            if re.search(r"[\u3400-\u9fff]", alias):
                tokenizer.add_word(alias)
    return tokenizer


def tokenize_retrieval(text):
    normalized = normalize_retrieval_text(text)
    tokens = []
    for match in _WORDS.finditer(normalized):
        word = match.group()
        if re.fullmatch(r"[\u3400-\u9fff]+", word):
            tokens.extend(t for t in _segmenter().lcut(word, HMM=False) if t.strip())
        else:
            tokens.append(word)
    for term, aliases in TERMS.items():
        for alias in aliases:
            # Match Latin phrases at word boundaries, never inside a product identifier.
            matches = (alias in normalized if re.search(r"[\u3400-\u9fff]", alias)
                       else re.search(r"(?<![a-z0-9_])" + re.escape(alias) + r"(?![a-z0-9_])", normalized))
            if matches:
                tokens.append("term:" + term)
                break
    return tokens


@lru_cache(maxsize=1)
def _lexical_fingerprint():
    with _segmenter().get_dict_file() as dictionary:
        hasher = hashlib.sha256()
        for block in iter(lambda: dictionary.read(1024 * 1024), b""):
            hasher.update(block)
    description = {"version": LEXICAL_VERSION, "terms": list(TERMS.items()), "pattern": _WORDS.pattern,
                   "normalization": "NFKC-casefold-whitespace", "unicode": unicodedata.unidata_version, "hmm": False,
                   "jieba": version("jieba"), "dictionary_sha256": hasher.hexdigest()}
    return hashlib.sha256(json.dumps(description, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def lexical_profile():
    return {"version": LEXICAL_VERSION, "fingerprint": _lexical_fingerprint()}


def rank_lexical_candidates(model, ids, query, *, chunk_map=None, limit=50, ignored_tokens=(), query_hints=""):
    """BM25 ranking requires actual term overlap, including BM25Plus' baseline scores."""
    tokens = [token for token in tokenize_retrieval(f"{query} {query_hints}") if token not in ignored_tokens]
    if not tokens:
        return [], {}
    scores = model.get_scores(tokens)
    if len(scores) != len(ids):
        raise ValueError("bm25_mapping_length_mismatch")
    doc_freqs = getattr(model, "doc_freqs", None)
    scored = []
    for i, cid in enumerate(ids):
        if doc_freqs is not None:
            vocabulary = doc_freqs[i]
        else:
            source = (chunk_map or {}).get(cid, {})
            content = source.get("content", "") if isinstance(source, dict) else str(source)
            vocabulary = set(tokenize_retrieval(content))
        if not any(token in vocabulary for token in tokens):
            continue
        # A bare shared number does not identify an English clause for a
        # Chinese question. Explicit English words and bilingual terms still do.
        if re.search(r'[\u3400-\u9fff]', query) and not any(
                token in vocabulary and re.search(r'[a-z\u3400-\u9fff]', token) for token in tokens):
            continue
        score = float(scores[i])
        if math.isfinite(score):
            scored.append((str(cid), score))
    scored.sort(key=lambda pair: pair[1], reverse=True)
    selected = scored[:limit]
    return [cid for cid, _ in selected], dict(selected)

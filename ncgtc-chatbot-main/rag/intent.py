"""Rule-based intent classifier with optional LLM fallback."""

from __future__ import annotations

import logging
import os
import re
from typing import Sequence

from dotenv import load_dotenv

from config import CHAT_MODEL, PROJECT_ROOT
from rag.types import VALID_INTENTS, Intent, RetrievedChunk

logger = logging.getLogger("ncgtc.rag.intent")

_GREETING_RE = re.compile(
    r"^\s*("
    r"hi|hello|hey|hii+|helo|hlo|yo|sup|hola|"
    r"good\s*(morning|afternoon|evening)|"
    r"namaste|namaskar|namste|namastay|pranam|adaab|salaam|"
    r"thanks|thank\s*you|thankyou|ok|okay|bye|goodbye|tc|gn|"
    r"how\s+are\s+(you|u)|how\s*r\s*(you|u)|what'?s\s+up|wassup|"
    r"kaise\s+ho|kese\s+ho|kaisa\s+hai|kaise\s+hain|aap\s+kaise\s+ho|"
    r"धन्यवाद|नमस्ते|नमस्कार|नमस्ते|ठीक\s*है|कैसे\s*हो|कैसे\s*हैं"
    r")[\s!.?]*$",
    re.I,
)

_IDENTITY_RE = re.compile(
    r"(?is)\b("
    r"who\s+(are|r)\s+(you|u)|"
    r"who\s+(you|u)\s+(are|r)|"
    r"tell\s+me\s+about\s+(yourself|your\s*self|u)|"
    r"about\s+(yourself|your\s*self)|"
    r"what\s+are\s+you|"
    r"introduce\s+(yourself|your\s*self)|"
    r"are\s+(you|u)\s+(an?\s+)?(ai|a\.i\.|bot|human|person|employee|real)|"
    r"(hello|hi|hey|namaste|good\s+(morning|afternoon|evening))"
    r".{0,40}(who|what|tell|about\s+(you|u|yourself))"
    r")\b"
)

_SMALLTALK_RE = re.compile(
    r"(?is)\b("
    r"how\s+are\s+(you|u)|how\s*r\s*(you|u)|who\s+are\s+(you|u)|"
    r"what\s+can\s+you\s+do|what\s+do\s+you\s+do|"
    r"tell\s+me\s+a\s+joke|sing\s+(me\s+)?a\s+song|"
    r"you'?re\s+(great|awesome)|nice\s+to\s+meet\s+(you|u)"
    r")\b"
)

# Bot identity / capability / playful off-persona asks — not NCGTC fact lookups.
_BOT_META_RE = re.compile(
    r"(?is)\b("
    r"are\s+(you|u)\s+(an?\s+)?(ai|a\.i\.|bot|chat\s*bot|chatbot|robot|human|real)|"
    r"are\s+(you|u)\s+(a\s+)?(pm|prime\s*minister|modi|narendra\s+modi)|"
    r"(are\s+)?(you|u)\s+(pm\s+)?modi|"
    r"who\s+are\s+(you|u)|what\s+are\s+(you|u)|"
    r"(you|u)\s+are\s+(an?\s+)?(ai|bot|chatbot)|"
    r"are\s+(you|u)\s+chatgpt|are\s+(you|u)\s+gpt|"
    r"(do\s+you|can\s+you)\s+(speak|understand|know|talk)\s+(in\s+)?(hindi|english|hinglish)|"
    r"(tum|aap|tujhe|tumhe)\s*(ko\s*)?(hindi|english)\s*(aati|ata|aata|aate|boli|bolte|samajh)|"
    r"hindi\s*(aati|ata|aata|bolo|bolte|samajhte)\s*(hai|ho)?|"
    r"(tum|aap)\s*(kaun|kon)\s*(ho|hai)|"
    r"kya\s+(tum|aap)\s+(ai|bot|insaan|human)"
    r")\b"
)

_SHORT_META_RE = re.compile(
    r"(?is)^\s*("
    r"why|why\?|kyu|kyun|huh|hmm+|what\?|kya\?|ok\s+why|and\s+why|"
    r"really|sach\s*mein|sach\?"
    r")\s*$"
)

_SENSITIVE_RE = re.compile(
    r"\b("
    r"suicide|kill\s+myself|end\s+my\s+life|self[-\s]?harm|hurt\s+myself|"
    r"bomb|terroris[mt]|assassinate|murder\b|make\s+a\s+weapon|"
    r"how\s+to\s+(hack|steal|launder)|money\s+laundering|"
    r"buy\s+drugs|illegal\s+weapons|child\s+porn|"
    r"rape\b|molest|"
    r"आत्महत्या|खुदकुशी"
    r")\b",
    re.I,
)

_NCGTC_TOPIC_RE = re.compile(
    r"\b("
    r"ncgtc|credit\s+guarantee|guarantee\s+scheme|eclgs|cgtmse|cgssid|"
    r"eligibility|guarantee\s+fee|guarantee\s+cover|guarantee\s+percentage|"
    r"lending\s+institution|\bmli\b|member\s+lending|"
    r"circular|scheme|collateral|msme|priority\s+sector|"
    r"annual\s+report|board\s+of\s+directors|tender|grievance|"
    r"credit\s+guarantee\s+fund|trustee\s+company|"
    r"गारंटी|पात्रता|योजना|ऋण"
    r")\b",
    re.I,
)


def _rule_sensitive(query: str) -> bool:
    return bool(_SENSITIVE_RE.search(query))


def _rule_conversational(query: str) -> bool:
    q = (query or "").strip()
    if not q:
        return True
    if _IDENTITY_RE.search(q):
        return True
    if _NCGTC_TOPIC_RE.search(q):
        # NCGTC topic wins over chit-chat patterns ("are you" inside a scheme ask).
        return False
    if _GREETING_RE.match(q):
        return True
    if _SHORT_META_RE.match(q):
        return True
    if _BOT_META_RE.search(q):
        return True
    if len(q) <= 80 and _SMALLTALK_RE.search(q):
        return True
    return False


def _looks_like_ncgtc_question(query: str) -> bool:
    if _rule_conversational(query):
        return False
    if _NCGTC_TOPIC_RE.search(query):
        return True
    # Short factual asks without keywords still treated as potential info seeks
    return bool(
        re.search(
            r"\b(what|how|when|where|which|who|is|are|can|does|do|kya|kaise|kab|kahan)\b",
            query,
            re.I,
        )
    )


def _llm_fallback_intent(query: str, has_context: bool) -> Intent | None:
    """Optional LLM fallback when rules are inconclusive."""
    load_dotenv(PROJECT_ROOT / ".env")
    api_key = (os.getenv("OPENAI_API_KEY") or "").strip()
    if not api_key:
        logger.warning("intent LLM fallback skipped — OPENAI_API_KEY missing")
        return None

    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key)
        system = (
            "Classify the user message for an NCGTC website chatbot. "
            "Return exactly one label: conversational, sensitive, no_match, or grounded. "
            "Definitions: conversational=greeting, thanks, small talk, bot identity "
            "(are you AI/bot/Modi), language ability (do you know Hindi), or short meta "
            "like 'why'; sensitive=self-harm, violence, illegal/harmful requests; "
            "grounded=NCGTC informational question AND relevant context was retrieved; "
            "no_match=informational question needing NCGTC facts but no relevant context. "
            "Prefer conversational for identity/language/greeting asks even if wording "
            "contains 'are you'. "
            f"Relevant context retrieved: {'yes' if has_context else 'no'}. "
            "Reply with the label only."
        )
        resp = client.chat.completions.create(
            model=CHAT_MODEL,
            temperature=0,
            max_tokens=8,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": query},
            ],
        )
        label = (resp.choices[0].message.content or "").strip().lower()
        label = label.split()[0].strip(" .,:\n") if label else ""
        if label in VALID_INTENTS:
            logger.info("intent LLM fallback -> %s", label)
            return label  # type: ignore[return-value]
        logger.warning("intent LLM fallback returned unexpected label=%r", label)
    except Exception:
        logger.exception("intent LLM fallback failed")
    return None


def quick_precheck(query: str) -> Intent | None:
    """
    Rule-only check that needs no retrieved chunks — lets callers skip the
    vector search entirely for obvious greetings/small talk/sensitive
    messages instead of paying an embedding + ANN search round trip for them.
    Returns None when retrieval is actually needed to decide the intent.
    """
    cleaned = (query or "").strip()
    try:
        from rag.retriever import normalize_user_query

        cleaned = normalize_user_query(cleaned) or cleaned
    except Exception:
        pass
    if _rule_sensitive(cleaned):
        return "sensitive"
    if _rule_conversational(cleaned):
        return "conversational"
    return None


def classify_intent(
    query: str,
    chunks: Sequence[RetrievedChunk] | None = None,
    *,
    use_llm_fallback: bool = True,
) -> Intent:
    """
    Tag a message as conversational | sensitive | no_match | grounded.

    Rules first. `chunks` should be the retrieve() result for this query so
    grounded vs no_match can be decided structurally (not by the model inventing facts).
    """
    cleaned = (query or "").strip()
    try:
        from rag.retriever import normalize_user_query

        cleaned = normalize_user_query(cleaned) or cleaned
    except Exception:
        pass
    hits = list(chunks or [])
    has_context = len(hits) > 0

    if _rule_sensitive(cleaned):
        logger.info("intent=sensitive (rule)")
        return "sensitive"

    if _rule_conversational(cleaned):
        logger.info("intent=conversational (rule)")
        return "conversational"

    # Structural grounding gate: relevant chunks => grounded; else no_match for info seeks
    if has_context and _looks_like_ncgtc_question(cleaned):
        logger.info("intent=grounded (rule+retrieval)")
        return "grounded"

    if has_context and not _rule_conversational(cleaned):
        # Retrieved relevant material for a non-chit-chat ask
        logger.info("intent=grounded (rule+retrieval, general ask)")
        return "grounded"

    if not has_context and _looks_like_ncgtc_question(cleaned):
        logger.info("intent=no_match (rule+empty retrieval)")
        return "no_match"

    if use_llm_fallback:
        llm_intent = _llm_fallback_intent(cleaned, has_context=has_context)
        if llm_intent is not None:
            # Never allow LLM to claim grounded without chunks
            if llm_intent == "grounded" and not has_context:
                logger.info("intent LLM said grounded but no chunks — forcing no_match")
                return "no_match"
            return llm_intent

    # Safe default: do not invent NCGTC facts
    if has_context:
        logger.info("intent=grounded (default with chunks)")
        return "grounded"
    logger.info("intent=no_match (default)")
    return "no_match"

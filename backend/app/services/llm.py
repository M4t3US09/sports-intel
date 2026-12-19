"""Optional Claude integration (only active when ANTHROPIC_API_KEY is set).

Two narrow uses, both grounded in platform data:
  * parse_intent: turn a free-form question into the same structured intent the rule parser emits
    (only consulted when the rule parser falls back to 'unknown').
  * phrase: rewrite a computed answer into fluent prose using ONLY the supplied facts.
Everything works without it; failures fall back silently to the rule-based path.
"""
from __future__ import annotations

import json
import logging

from ..config import get_settings

log = logging.getLogger(__name__)

INTENT_SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": ["screener", "consistency", "trend", "compare", "projection", "team_stats",
                                              "match_estimate", "explain", "profile", "unknown"]},
        "sport": {"type": "string", "enum": ["nba", "football", "unknown"]},
        "entities": {"type": "array", "items": {"type": "string"}},
        "stat": {"type": "string"},
        "threshold": {"type": ["number", "null"]},
        "last_n": {"type": ["integer", "null"]},
        "min_hits": {"type": ["integer", "null"]},
        "direction": {"type": "string", "enum": ["up", "down", "none"]},
    },
    "required": ["intent", "sport", "entities", "stat", "threshold", "last_n", "min_hits", "direction"],
    "additionalProperties": False,
}

STATS_HINT = ("NBA stats: points, rebounds, assists, threes_made, steals, blocks, turnovers, fgm, ftm, pra, pr, pa, ra, stocks, minutes. "
              "Football stats: goals, corners, cards, yellow_cards, red_cards, shots, shots_on_target, fouls, offsides, possession, passes, saves, tackles.")


def enabled() -> bool:
    return bool(get_settings().anthropic_api_key)


def _client():
    import anthropic
    return anthropic.Anthropic(api_key=get_settings().anthropic_api_key, max_retries=2, timeout=30.0)


def _create(**kw):
    s = get_settings()
    return _client().beta.messages.create(
        model=s.anthropic_model, max_tokens=kw.pop("max_tokens", 2000),
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",  # re-run on a fallback model if a safety classifier declines
        output_config={"effort": "low", **kw.pop("output_config", {})}, **kw)


def _text(resp) -> str | None:
    if resp.stop_reason == "refusal":
        log.info("LLM declined: %s", getattr(resp.stop_details, "category", None))
        return None
    return next((b.text for b in resp.content if b.type == "text"), None)


def parse_intent(question: str, context: dict) -> dict | None:
    if not enabled():
        return None
    try:
        resp = _create(
            system="You convert sports analytics questions into a structured intent for a data platform. Use only the listed stat keys. "
                   "Entities are player, team or competition names exactly as the user wrote them. " + STATS_HINT,
            messages=[{"role": "user", "content": f"Conversation context: {json.dumps(context)}\nQuestion: {question}"}],
            output_config={"format": {"type": "json_schema", "schema": INTENT_SCHEMA}},
        )
        txt = _text(resp)
        return json.loads(txt) if txt else None
    except Exception as e:  # never let the optional LLM break search
        log.warning("LLM intent parse failed: %s", e)
        return None


def analyse_combo(facts: dict, draft: str) -> str | None:
    """Write a short statistical evaluation of a combination of outcomes, using only the computed facts."""
    if not enabled():
        return None
    try:
        resp = _create(
            system="You are a sports statistician reviewing a combination of outcomes a user selected. Using ONLY the numbers in the "
                   "facts JSON, write 4-6 sentences: how likely the combination is, which outcome weakens it most and why (projection vs. "
                   "line, recent history), how linked outcomes in the same game change the total, and which listed alternative is "
                   "statistically stronger. Mention model uncertainty. Do not invent statistics, injuries or news. Do not tell the user to "
                   "bet, how much to stake, or that something is good value; describe probabilities only.",
            messages=[{"role": "user", "content": f"Facts JSON: {json.dumps(facts, default=str)[:30000]}\nRule-based summary: {draft}"}],
        )
        return _text(resp)
    except Exception as e:
        log.warning("LLM combo analysis failed: %s", e)
        return None


def phrase(question: str, facts: dict, draft: str) -> str | None:
    if not enabled():
        return None
    try:
        resp = _create(
            system="You are a sports analytics assistant. Rewrite the draft answer clearly and concisely. Use ONLY numbers and facts in the "
                   "provided JSON; never add statistics, injuries, news or predictions that are not in it. Keep estimates labelled as model "
                   "estimates with their uncertainty. Never give betting advice, picks or staking suggestions.",
            messages=[{"role": "user", "content": f"Question: {question}\nFacts JSON: {json.dumps(facts, default=str)[:30000]}\nDraft: {draft}"}],
        )
        return _text(resp)
    except Exception as e:
        log.warning("LLM phrasing failed: %s", e)
        return None

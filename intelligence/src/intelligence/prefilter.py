"""Cheap pre-filter that gates the expensive interpreter.

The Claude Code interpreter costs ~13k tokens per call (see the project memory
'interpretation-via-claude-code-not-api'), so the full news firehose must NOT be
sent through it. This module drops, with zero LLM cost, items that are obviously
not a tradable macro / exploit / depeg / regulation event, and de-dups repeated
headlines.

It is **recall-oriented**: when unsure, pass it through — a wasted interpreter
call is far cheaper than a missed exploit. The keyword/symbol sets are tunable
(like the confirmation policy); tighten them only if the quota is strained.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

from .contracts import NewsEvent

# Base assets we trade, plus their common symbol forms. A headline naming one is a
# candidate even without an event keyword (major-asset news is low-volume and more
# likely to be material). Whole-token match, so "together" won't match "eth".
DEFAULT_TRACKED_TOKENS: frozenset[str] = frozenset(
    {"btc", "bitcoin", "eth", "ethereum", "btcusdt", "ethusdt"}
)

# Keywords for the tradable event types (CONTRACT §2 / policy tradable_event_types:
# macro_regime, exploit, depeg, regulation). Whole-token match.
DEFAULT_EVENT_KEYWORDS: frozenset[str] = frozenset(
    {
        # macro_regime
        "fed", "fomc", "rate", "rates", "cpi", "inflation", "interest", "jobs",
        "employment", "recession", "gdp", "powell", "ecb", "tariff", "tariffs",
        "yield", "yields", "hike", "hikes", "cut", "cuts",
        # macro_regime — geopolitics. Risk-on/risk-off shocks (war, escalation,
        # ceasefire) move crypto as a risk asset, but were invisible to this filter
        # unless the headline happened to name BTC/ETH. The interpreter labels them
        # macro_regime. Chosen to avoid finance homonyms: "strike" (strike price,
        # labour strike) and "conflict" (conflict of interest) are deliberately OUT;
        # "airstrike"/"escalation" carry the meaning without the ambiguity.
        "war", "invasion", "invade", "airstrike", "airstrikes", "missile", "missiles",
        "ceasefire", "truce", "escalation", "military", "nuclear", "troops",
        "geopolitical", "iran", "israel", "russia", "ukraine", "china", "taiwan",
        # exploit
        "hack", "hacked", "exploit", "exploited", "drained", "breach", "breached",
        "stolen", "vulnerability", "compromised", "attacker", "rug", "rugpull",
        # depeg
        "depeg", "depegged", "peg", "unpeg", "stablecoin", "usdt", "usdc", "dai",
        # regulation
        "sec", "regulation", "regulatory", "lawsuit", "sue", "sued", "sues",
        "ban", "banned", "etf", "court", "ruling", "congress", "treasury",
        "sanction", "sanctions", "cftc", "approve", "approved", "approval",
    }
)

_WORD_RE = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> set[str]:
    return set(_WORD_RE.findall(text.lower()))


def _norm(text: str) -> str:
    return " ".join(_WORD_RE.findall(text.lower()))


@dataclass
class NewsPreFilter:
    """Stateful gate: keeps a bounded set of recently seen headlines for dedup.

    ``check`` returns ``None`` when the item should be interpreted, or a short
    reason string when it is dropped (handy for logging what got filtered).
    """

    tracked_tokens: frozenset[str] = DEFAULT_TRACKED_TOKENS
    event_keywords: frozenset[str] = DEFAULT_EVENT_KEYWORDS
    dedup_size: int = 500
    _seen_order: deque[str] = field(default_factory=deque, init=False, repr=False)
    _seen: set[str] = field(default_factory=set, init=False, repr=False)

    def check(self, news: NewsEvent) -> Optional[str]:
        key = _norm(news.title)
        if key and key in self._seen:
            return "duplicate"
        self._remember(key)

        toks = _tokens(f"{news.title} {news.body or ''}")
        for s in news.symbols:  # source-tagged symbols count as symbol mentions
            toks |= _tokens(s)

        if toks & self.event_keywords:
            return None
        if toks & self.tracked_tokens:
            return None
        return "no tradable keyword/symbol"

    def is_candidate(self, news: NewsEvent) -> bool:
        return self.check(news) is None

    def _remember(self, key: str) -> None:
        if not key:
            return
        self._seen_order.append(key)
        self._seen.add(key)
        if len(self._seen_order) > self.dedup_size:
            self._seen.discard(self._seen_order.popleft())

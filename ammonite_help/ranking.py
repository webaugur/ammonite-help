"""Fuzzy ranking for help items."""

from __future__ import annotations

import re
from typing import Iterable, List

from .model import HelpItem

_ELLIPSIS = re.compile("(\u2026|\\.\\.\\.)")
_WS = re.compile(r"\s+")
KIND_BONUS = {"menu": 4.0, "widget": 3.0, "action": 1.0, "doc": 0.0}


def clean_label(text: str) -> str:
    """Strip GTK mnemonics (single underscores); '__' is a literal underscore."""
    if not text:
        return ""
    text = text.replace("__", "\x00").replace("_", "").replace("\x00", "_")
    return text.strip()


def normalize(text: str) -> str:
    text = clean_label(text or "")
    text = _ELLIPSIS.sub("", text)
    text = text.replace("\u2192", " ")
    return _WS.sub(" ", text).strip().lower()


def _subsequence_score(token: str, text: str) -> float:
    """20 + compactness bonus (max 10) if token is a subsequence of text."""
    if len(token) < 2:
        return 0.0
    pos = -1
    first = -1
    for ch in token:
        pos = text.find(ch, pos + 1)
        if pos < 0:
            return 0.0
        if first < 0:
            first = pos
    span = pos - first + 1
    return 20.0 + 10.0 * (len(token) / max(span, 1))


def _token_score(token: str, title: str, crumb: str, other: str) -> float:
    if title == token:
        return 100.0
    if title.startswith(token):
        return 90.0
    words = title.split(" ")
    if any(w.startswith(token) for w in words):
        return 80.0
    if token in title:
        return 65.0
    if any(w.startswith(token) for w in crumb.split(" ")):
        return 50.0
    if token in crumb:
        return 40.0
    if token in other:
        return 30.0
    return _subsequence_score(token, title)


def score_item(query: str, item: HelpItem) -> float:
    """0 means no match.  Empty query matches everything with a tiny score."""
    if item.provider == "doclog":
        # doclog already matched it, possibly on a field not shown here; keep it below everything else.
        return 0.05
    q = normalize(query)
    base = KIND_BONUS.get(item.kind, 0.0) + (1.0 if item.can_activate else 0.0)
    if not q:
        return 0.1 + base / 100.0
    title = normalize(item.title)
    crumb = normalize(item.breadcrumb)
    other = normalize(" ".join([item.description, item.action_name, item.accel]))
    total = 0.0
    tokens = q.split(" ")
    for tok in tokens:
        s = _token_score(tok, title, crumb, other)
        if s <= 0:
            return 0.0
        total += s
    score = total / len(tokens)
    if title == q:
        score += 20.0
    elif title.startswith(q):
        score += 10.0
    return score + base


def rank(items: Iterable[HelpItem], query: str, limit: int = 0) -> List[HelpItem]:
    out: List[HelpItem] = []
    for it in items:
        s = score_item(query, it)
        if s > 0:
            it.score = s
            out.append(it)
    out.sort(key=lambda i: (-i.score, "" if i.provider == "doclog" else i.breadcrumb.lower(), "" if i.provider == "doclog" else i.title.lower()))
    return out[:limit] if limit and limit > 0 else out

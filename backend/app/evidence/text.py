"""Deterministic text normalisation and verbatim-quote checking. No LLM.

Used by the evidence verifier: a quote is accepted only if, after
normalising whitespace, apostrophes, dashes and quotation marks, it appears
as a contiguous substring of the stored source snapshot.
"""
from __future__ import annotations

import re
import unicodedata

_TRANSLATE = str.maketrans({
    "’": "'", "‘": "'", "ʼ": "'", "´": "'",
    "“": '"', "”": '"', "«": '"', "»": '"',
    "–": "-", "—": "-", "‑": "-", "−": "-",
    " ": " ", " ": " ", " ": " ", "​": "",
    "…": "...",
})
_WS = re.compile(r"\s+")


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text).translate(_TRANSLATE)
    text = _WS.sub(" ", text)
    # Treat '" quote "' spacing variants (French typography) the same.
    text = re.sub(r'" ', '"', text)
    text = re.sub(r' "', '"', text)
    return text.strip().casefold()


def quote_in_source(quote: str, source_text: str) -> bool:
    q = normalise(quote)
    return bool(q) and q in normalise(source_text)


def locate_quote(quote: str, source_text: str) -> int | None:
    """Offset of the quote in the *normalised* source, or None."""
    q = normalise(quote)
    if not q:
        return None
    idx = normalise(source_text).find(q)
    return idx if idx >= 0 else None

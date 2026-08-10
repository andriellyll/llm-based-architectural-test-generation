"""
Text chunking for ArchUnit documentation pages.

Strategy (recursive, respects natural boundaries):
  1. Split on double newlines (paragraphs / sections)
  2. Merge adjacent small pieces until they approach max_chars
  3. If a single paragraph still exceeds max_chars, split on sentences
  4. Add character-level overlap between consecutive chunks so context
     is not lost at boundaries

Target: ~1000 chars per chunk, max 1500, overlap 200.
At ~4 chars/token this gives ~250-375 tokens — well-suited for
matching short PR comments in the embedding space.
"""

import re


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text)
    return [p.strip() for p in parts if p.strip()]


def split_text(
    text: str,
    target_chars: int = 1000,
    max_chars: int = 1500,
    overlap_chars: int = 200,
) -> list[str]:
    """Split *text* into overlapping chunks that respect paragraph boundaries.

    Parameters
    ----------
    text:
        Full document text.
    target_chars:
        Soft target size; chunks are grown until adding the next paragraph
        would exceed this.
    max_chars:
        Hard ceiling; a single paragraph larger than this is split further
        into sentences.
    overlap_chars:
        How many characters from the end of chunk N are prepended to chunk N+1.
    """
    paragraphs: list[str] = [p.strip() for p in text.split("\n\n") if p.strip()]

    # --- break oversized paragraphs into sentences ---
    flat: list[str] = []
    for para in paragraphs:
        if len(para) <= max_chars:
            flat.append(para)
        else:
            sentences = _split_sentences(para)
            current = ""
            for sent in sentences:
                candidate = (current + " " + sent).strip() if current else sent
                if len(candidate) <= max_chars:
                    current = candidate
                else:
                    if current:
                        flat.append(current)
                    current = sent
            if current:
                flat.append(current)

    # --- merge small pieces up to target_chars ---
    merged: list[str] = []
    current = ""
    for piece in flat:
        separator = "\n\n" if current else ""
        candidate = current + separator + piece
        if len(candidate) <= target_chars:
            current = candidate
        else:
            if current:
                merged.append(current)
            current = piece
    if current:
        merged.append(current)

    # --- add overlap ---
    if overlap_chars <= 0 or len(merged) <= 1:
        return merged

    result: list[str] = [merged[0]]
    for i in range(1, len(merged)):
        tail = merged[i - 1][-overlap_chars:]
        result.append((tail + "\n\n" + merged[i]).strip())

    return result

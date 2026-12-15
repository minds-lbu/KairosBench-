"""Paragraph-aware text chunking (domain logic, no framework, deterministic)."""


def chunk(text: str, size: int = 600) -> list[str]:
    """Greedily pack paragraphs (split on blank lines) into <= ``size`` chunks."""
    paras = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks, buf = [], ""
    for p in paras:
        if len(buf) + len(p) > size and buf:
            chunks.append(buf)
            buf = p
        else:
            buf = f"{buf}\n\n{p}".strip()
    if buf:
        chunks.append(buf)
    return chunks

import re
from typing import Iterator


def normalize_text(text: str) -> str:
    text = text.replace("\x00", "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f]", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_by_heading(
    text: str,
    max_chars: int = 1200,
    overlap: int = 150,
) -> Iterator[tuple[str, str]]:
    lines = text.splitlines()
    current_heading = "General"
    buffer: list[str] = []

    def flush():
        nonlocal buffer
        if not buffer:
            return

        content = "\n".join(buffer).strip()
        buffer = []
        if not content:
            return

        start = 0
        while start < len(content):
            end = min(len(content), start + max_chars)
            chunk = content[start:end].strip()
            if chunk:
                yield current_heading, chunk
            if end >= len(content):
                break
            start = max(0, end - overlap)

    for line in lines:
        if line.startswith("#"):
            yield from flush()
            current_heading = line.lstrip("#").strip() or "General"
        else:
            buffer.append(line)

    yield from flush()

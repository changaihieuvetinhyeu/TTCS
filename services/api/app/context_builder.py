import re


def compress_text(text: str, max_chars: int = 500) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip() + "..."


def build_sources(
    results: list[dict], max_sources: int = 4, max_chars: int = 500
) -> list[dict]:
    sources = []
    for idx, item in enumerate(results[:max_sources], start=1):
        sources.append(
            {
                "source_id": f"S{idx}",
                "chunk_id": item["chunk_id"],
                "title": item.get("title"),
                "section_title": item.get("section_title"),
                "category": item.get("category"),
                "content": compress_text(item.get("content", ""), max_chars=max_chars),
            }
        )
    return sources


def format_sources_for_prompt(sources: list[dict]) -> str:
    blocks = []
    for s in sources:
        block = (
            f"[{s['source_id']}]\n"
            f"Tiêu đề: {s['title']}\n"
            f"Mục: {s.get('section_title') or ''}\n"
            f"Danh mục: {s.get('category') or ''}\n"
            f"Nội dung: {s['content']}"
        )
        blocks.append(block)
    return "\n\n".join(blocks)

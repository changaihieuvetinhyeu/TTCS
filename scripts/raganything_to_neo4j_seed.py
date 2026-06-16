#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_ROOT = ROOT / "data" / "reports" / "raganything"


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        if data and data.strip():
            self.parts.append(data.strip())

    def text(self) -> str:
        return normalize_space(" ".join(self.parts))


def normalize_space(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "")).strip()


def slugify(value: str, fallback: str = "doc") -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", ascii_text.lower()).strip("-")
    return slug or fallback


def cypher_str(value: object) -> str:
    return json.dumps("" if value is None else str(value), ensure_ascii=False)


def clean_text(value: str, max_chars: int) -> str:
    text = normalize_space(value)
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "…"


def html_to_text(html: str | None) -> str:
    if not html:
        return ""
    parser = _HTMLTextExtractor()
    parser.feed(html)
    return parser.text()


def item_text(item: dict[str, Any]) -> str:
    item_type = item.get("type")
    if item_type in {"text", "header", "page_number"}:
        return normalize_space(item.get("text"))
    if item_type == "list":
        values = item.get("list_items") or []
        if isinstance(values, list):
            return normalize_space("; ".join(str(value) for value in values))
        return normalize_space(str(values))
    if item_type == "table":
        caption = item.get("table_caption") or []
        footnote = item.get("table_footnote") or []
        parts = []
        if isinstance(caption, list):
            parts.extend(str(value) for value in caption)
        table_body = html_to_text(item.get("table_body"))
        if table_body:
            parts.append(table_body)
        if isinstance(footnote, list):
            parts.extend(str(value) for value in footnote)
        return normalize_space(" ".join(parts))
    if item_type == "image":
        caption = item.get("image_caption") or []
        footnote = item.get("image_footnote") or []
        parts = []
        if isinstance(caption, list):
            parts.extend(str(value) for value in caption)
        if isinstance(footnote, list):
            parts.extend(str(value) for value in footnote)
        if not parts and item.get("img_path"):
            parts.append(f"Image: {item['img_path']}")
        return normalize_space(" ".join(parts))
    return normalize_space(item.get("text") or item.get("content") or "")


def load_content_list(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, list):
        raise ValueError(f"{path}: expected a JSON list")
    return [item for item in payload if isinstance(item, dict)]


def load_markdown_as_content_list(path: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        heading = re.match(r"^(#{1,6})\s+(.+)$", stripped)
        if heading:
            items.append(
                {
                    "type": "text",
                    "text": heading.group(2).strip(),
                    "text_level": len(heading.group(1)),
                    "page_idx": 0,
                }
            )
            continue
        if stripped.startswith(("-", "*", "+")):
            items.append({"type": "list", "list_items": [stripped], "page_idx": 0})
            continue
        items.append({"type": "text", "text": stripped, "page_idx": 0})
    return items


def find_content_list(output_dir: Path) -> Path:
    candidates = sorted(
        output_dir.rglob("*_content_list.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if not candidates:
        raise FileNotFoundError(f"No *_content_list.json found under {output_dir}")
    return candidates[0]


def run_raganything_parse(args: argparse.Namespace) -> Path:
    input_path = Path(args.parse_input).resolve()
    if not input_path.exists():
        raise FileNotFoundError(f"Parse input not found: {input_path}")
    output_name = args.parse_output_name or slugify(input_path.stem, "raganything-doc")
    host_output_dir = DEFAULT_OUTPUT_ROOT / output_name

    command = [
        "docker",
        "compose",
        "--profile",
        "jobs",
        "-f",
        "infra/compose.yaml",
        "-f",
        "infra/compose.dev.yaml",
        "run",
        "--rm",
        "-v",
        f"{input_path.parent}:/work/adhoc_input:ro",
        "raganything-parser",
        "python",
        "/workspace/scripts/raganything_batch_parse.py",
        f"/work/adhoc_input/{input_path.name}",
        "--output",
        f"/work/output/{output_name}",
        "--parser",
        args.parser,
        "--method",
        args.method,
        "--workers",
        str(args.workers),
        "--timeout",
        str(args.timeout),
        "--skip-installation-check",
    ]
    if args.device:
        command.extend(["--device", args.device])
    if args.start_page is not None:
        command.extend(["--start-page", str(args.start_page)])
    if args.end_page is not None:
        command.extend(["--end-page", str(args.end_page)])

    subprocess.run(command, cwd=ROOT, check=True)
    return find_content_list(host_output_dir)


def relation_display(relation_type: str) -> str:
    return relation_type.replace("_", " ")


def emit_node(
    lines: list[str],
    *,
    variable: str,
    key: str,
    name: str,
    entity_type: str,
    source_doc: str,
    extra: dict[str, object] | None = None,
) -> None:
    lines.append(f"MERGE ({variable}:Entity {{entity_key: {cypher_str(key)}}})")
    props = {
        "name": name,
        "name_lc": name.lower(),
        "entity_type": entity_type,
        "source_system": "raganything",
        "source_doc": source_doc,
    }
    if extra:
        props.update(extra)
    set_parts = [f"{variable}.{prop} = {cypher_str(value)}" for prop, value in props.items()]
    lines.append("SET " + ",\n    ".join(set_parts))
    lines.append("")


def emit_relation(
    lines: list[str],
    *,
    src_var: str,
    rel_var: str,
    dst_var: str,
    relation_type: str,
    source_doc: str,
) -> None:
    lines.append(f"MERGE ({src_var})-[{rel_var}:RELATION {{relation_type: {cypher_str(relation_type)}}}]->({dst_var})")
    lines.append(
        "SET "
        f"{rel_var}.display_relation = {cypher_str(relation_display(relation_type))}, "
        f"{rel_var}.source_system = 'raganything', "
        f"{rel_var}.source_doc = {cypher_str(source_doc)}"
    )
    lines.append("")


def generate_cypher(
    *,
    items: list[dict[str, Any]],
    source_doc: str,
    title: str,
    namespace: str,
    doc_type: str,
    max_blocks: int,
    max_text_chars: int,
    include_low_value: bool,
) -> tuple[str, dict[str, int]]:
    doc_slug = slugify(source_doc.rsplit(".", 1)[0], "doc")
    title = normalize_space(title) or source_doc
    doc_key = f"{namespace}:doc:{doc_slug}"
    lines: list[str] = [
        "// Generated by scripts/raganything_to_neo4j_seed.py",
        f"// Source: {source_doc}",
        "",
    ]
    counts = {"documents": 1, "sections": 0, "blocks": 0, "relations": 0, "skipped": 0}

    emit_node(
        lines,
        variable="doc",
        key=doc_key,
        name=title,
        entity_type=doc_type,
        source_doc=source_doc,
    )

    current_section_var = "doc"
    current_section_key = doc_key
    section_idx = 0
    block_idx = 0

    for raw_idx, item in enumerate(items):
        block_type = str(item.get("type") or "unknown")
        text = clean_text(item_text(item), max_text_chars)
        if not text:
            counts["skipped"] += 1
            continue
        if block_type == "page_number" and not include_low_value:
            counts["skipped"] += 1
            continue

        text_level = item.get("text_level")
        is_heading = block_type == "header" or isinstance(text_level, int)
        page_idx = item.get("page_idx")

        if is_heading:
            section_idx += 1
            section_var = f"section{section_idx}"
            section_key = f"{namespace}:section:{doc_slug}:{section_idx:04d}"
            emit_node(
                lines,
                variable=section_var,
                key=section_key,
                name=text,
                entity_type="section",
                source_doc=source_doc,
                extra={
                    "page_idx": "" if page_idx is None else page_idx,
                    "text_level": "" if text_level is None else text_level,
                    "block_index": raw_idx,
                },
            )
            emit_relation(
                lines,
                src_var="doc",
                rel_var=f"r_section{section_idx}",
                dst_var=section_var,
                relation_type="has_section",
                source_doc=source_doc,
            )
            counts["sections"] += 1
            counts["relations"] += 1
            current_section_var = section_var
            current_section_key = section_key
            continue

        block_idx += 1
        if block_idx > max_blocks:
            counts["skipped"] += 1
            continue

        entity_type = {
            "list": "content_list",
            "table": "table",
            "image": "image",
            "text": "content_block",
        }.get(block_type, "content_block")
        relation_type = {
            "list": "has_step",
            "table": "contains_table",
            "image": "contains_image",
        }.get(block_type, "has_block")
        block_var = f"block{block_idx}"
        block_key = f"{namespace}:block:{doc_slug}:{block_idx:04d}"
        emit_node(
            lines,
            variable=block_var,
            key=block_key,
            name=text,
            entity_type=entity_type,
            source_doc=source_doc,
            extra={
                "page_idx": "" if page_idx is None else page_idx,
                "block_type": block_type,
                "block_index": raw_idx,
                "parent_key": current_section_key,
            },
        )
        emit_relation(
            lines,
            src_var=current_section_var,
            rel_var=f"r_block{block_idx}",
            dst_var=block_var,
            relation_type=relation_type,
            source_doc=source_doc,
        )
        counts["blocks"] += 1
        counts["relations"] += 1

    return "\n".join(lines).rstrip() + "\n", counts


def apply_cypher(path: Path, container: str, username: str, password: str) -> None:
    target = f"/tmp/{path.name}"
    subprocess.run(["docker", "cp", str(path), f"{container}:{target}"], cwd=ROOT, check=True)
    subprocess.run(
        ["docker", "exec", container, "cypher-shell", "-u", username, "-p", password, "-f", target],
        cwd=ROOT,
        check=True,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Convert RAG-Anything content_list JSON or markdown into Neo4j Entity/RELATION Cypher seed."
    )
    input_group = parser.add_mutually_exclusive_group(required=True)
    input_group.add_argument("--content-list", help="Existing RAG-Anything *_content_list.json")
    input_group.add_argument("--markdown", help="Clean markdown file; useful for quick tests without running RAG-Anything")
    input_group.add_argument("--parse-input", help="Run RAG-Anything parser first, then convert newest content_list output")

    parser.add_argument("--source-doc", help="Source document name stored on graph nodes/edges")
    parser.add_argument("--title", help="Document title. Defaults to source document stem")
    parser.add_argument("--namespace", default="clinic", help="Entity key namespace")
    parser.add_argument("--doc-type", default="clinic_document", help="Neo4j entity_type for the document node")
    parser.add_argument("--output", "-o", required=True, help="Output Cypher file")
    parser.add_argument("--max-blocks", type=int, default=400, help="Maximum non-heading blocks to emit")
    parser.add_argument("--max-text-chars", type=int, default=420, help="Maximum text length per block node")
    parser.add_argument("--include-low-value", action="store_true", help="Keep page_number and similar low-value blocks")

    parser.add_argument("--apply", action="store_true", help="Apply generated Cypher to Neo4j using docker/cypher-shell")
    parser.add_argument("--neo4j-container", default="clinic-neo4j")
    parser.add_argument("--neo4j-user", default="neo4j")
    parser.add_argument("--neo4j-password", default="clinic-neo4j-dev")

    parser.add_argument("--parse-output-name", help="Subdirectory under data/reports/raganything for parser output")
    parser.add_argument("--parser", default="mineru")
    parser.add_argument("--method", choices=["auto", "txt", "ocr"], default="auto")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--device", default="cuda:0")
    parser.add_argument("--start-page", type=int)
    parser.add_argument("--end-page", type=int)
    return parser


def main() -> int:
    args = build_parser().parse_args()

    if args.parse_input:
        content_list_path = run_raganything_parse(args)
        default_source = Path(args.parse_input).name
    elif args.content_list:
        content_list_path = Path(args.content_list)
        default_source = content_list_path.name.replace("_content_list.json", "")
    else:
        content_list_path = Path(args.markdown)
        default_source = content_list_path.name

    if args.markdown:
        items = load_markdown_as_content_list(Path(args.markdown))
    else:
        items = load_content_list(content_list_path)

    source_doc = args.source_doc or default_source
    title = args.title or Path(source_doc).stem.replace("_", " ").replace("-", " ")
    cypher, counts = generate_cypher(
        items=items,
        source_doc=source_doc,
        title=title,
        namespace=args.namespace,
        doc_type=args.doc_type,
        max_blocks=args.max_blocks,
        max_text_chars=args.max_text_chars,
        include_low_value=args.include_low_value,
    )

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(cypher, encoding="utf-8")

    print(
        "Generated "
        f"{output_path} "
        f"documents={counts['documents']} sections={counts['sections']} "
        f"blocks={counts['blocks']} relations={counts['relations']} skipped={counts['skipped']}"
    )

    if args.apply:
        apply_cypher(output_path, args.neo4j_container, args.neo4j_user, args.neo4j_password)
        print(f"Applied {output_path} to {args.neo4j_container}")

    return 0


if __name__ == "__main__":
    sys.exit(main())

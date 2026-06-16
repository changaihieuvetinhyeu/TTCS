from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.chat_history import TokenCounter


@dataclass
class BudgetedContext:
    combined_context: str
    reference_context: str
    memory_context: str
    history_context: str
    meta: dict[str, Any]


def _format_memory_facts(memory_facts: list[dict[str, Any]]) -> str:
    blocks: list[str] = []
    for idx, fact in enumerate(memory_facts, start=1):
        statement = str(fact.get("statement") or "").strip()
        if not statement:
            continue
        blocks.append(f"Sự thật {idx}: {statement}")
    return "\n".join(blocks)


def _format_recent_history(
    history_messages: list[object],
    *,
    recent_turns: int,
) -> str:
    max_messages = max(recent_turns * 2, 2)
    selected = history_messages[-max_messages:]
    lines: list[str] = []
    for item in selected:
        role = (getattr(item, "role", "") or "").strip()
        content = (getattr(item, "content", "") or "").strip()
        if role not in {"user", "assistant"} or not content:
            continue
        speaker = "Người dùng" if role == "user" else "Trợ lý"
        lines.append(f"{speaker}: {content}")
    return "\n".join(lines)


def _allocate_section_budgets(
    *,
    available_tokens: int,
    has_reference: bool,
    has_memory: bool,
    has_history: bool,
    max_reference_tokens: int,
    max_memory_tokens: int,
    max_history_tokens: int,
) -> dict[str, int]:
    reference_budget = min(
        max_reference_tokens,
        int(available_tokens * 0.65) if has_reference else 0,
    )
    memory_budget = min(
        max_memory_tokens,
        int(available_tokens * 0.2) if has_memory else 0,
    )
    history_budget = min(
        max_history_tokens,
        int(available_tokens * 0.15) if has_history else 0,
    )

    assigned = reference_budget + memory_budget + history_budget
    remaining = max(available_tokens - assigned, 0)

    if has_reference and remaining > 0:
        grow = min(remaining, max_reference_tokens - reference_budget)
        reference_budget += grow
        remaining -= grow
    if has_memory and remaining > 0:
        grow = min(remaining, max_memory_tokens - memory_budget)
        memory_budget += grow
        remaining -= grow
    if has_history and remaining > 0:
        grow = min(remaining, max_history_tokens - history_budget)
        history_budget += grow
        remaining -= grow

    return {
        "reference": reference_budget,
        "memory": memory_budget,
        "history": history_budget,
    }


def _trim_section(
    counter: TokenCounter,
    label: str,
    body: str,
    budget_tokens: int,
) -> tuple[str, int]:
    cleaned = (body or "").strip()
    if not cleaned or budget_tokens <= 0:
        return "", 0

    trimmed, token_count = counter.trim_text(cleaned, budget_tokens)
    if not trimmed:
        return "", 0
    return f"{label}:\n{trimmed}", token_count


def build_budgeted_context(
    *,
    token_counter: TokenCounter,
    reference_context: str,
    memory_facts: list[dict[str, Any]],
    history_messages: list[object],
    total_budget_tokens: int,
    response_reserve_tokens: int,
    max_reference_tokens: int,
    max_memory_tokens: int,
    max_history_tokens: int,
    recent_turns: int,
) -> BudgetedContext:
    memory_raw = _format_memory_facts(memory_facts)
    history_raw = _format_recent_history(history_messages, recent_turns=recent_turns)
    reference_raw = (reference_context or "").strip()

    available_tokens = max(total_budget_tokens - response_reserve_tokens, 256)
    section_budgets = _allocate_section_budgets(
        available_tokens=available_tokens,
        has_reference=bool(reference_raw),
        has_memory=bool(memory_raw),
        has_history=bool(history_raw),
        max_reference_tokens=max_reference_tokens,
        max_memory_tokens=max_memory_tokens,
        max_history_tokens=max_history_tokens,
    )

    memory_section, memory_tokens = _trim_section(
        token_counter,
        "Sự thật dài hạn đã nhớ",
        memory_raw,
        section_budgets["memory"],
    )
    history_section, history_tokens = _trim_section(
        token_counter,
        "Hội thoại gần nhất",
        history_raw,
        section_budgets["history"],
    )
    reference_section, reference_tokens = _trim_section(
        token_counter,
        "Nguồn tham chiếu và policy hiện tại",
        reference_raw,
        section_budgets["reference"],
    )

    parts = [part for part in [memory_section, history_section, reference_section] if part]
    combined_context = "\n\n".join(parts).strip()
    combined_tokens = token_counter.trim_text(combined_context, max(total_budget_tokens, 256))[1]

    return BudgetedContext(
        combined_context=combined_context,
        reference_context=reference_section,
        memory_context=memory_section,
        history_context=history_section,
        meta={
            "total_budget_tokens": total_budget_tokens,
            "response_reserve_tokens": response_reserve_tokens,
            "available_context_tokens": available_tokens,
            "reference_tokens": reference_tokens,
            "memory_tokens": memory_tokens,
            "history_tokens": history_tokens,
            "combined_context_tokens": combined_tokens,
            "memory_fact_count": len(memory_facts),
            "recent_history_message_count": min(len(history_messages), recent_turns * 2),
            "recent_turns": recent_turns,
        },
    )

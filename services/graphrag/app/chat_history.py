from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

import tiktoken
from redis.asyncio import Redis


@dataclass
class HistoryMessage:
    role: str
    content: str
    token_count: int
    created_at: str


class TokenCounter:
    def __init__(self, encoding_name: str = "o200k_base") -> None:
        self.encoding = tiktoken.get_encoding(encoding_name)

    def trim_text(self, text: str, max_tokens: int) -> tuple[str, int]:
        tokens = self.encoding.encode(text or "")
        if len(tokens) <= max_tokens:
            return (text or "").strip(), len(tokens)

        trimmed = self.encoding.decode(tokens[:max_tokens]).strip()
        return trimmed, max_tokens

    def count_message(self, role: str, content: str) -> int:
        return (
            len(self.encoding.encode(content or ""))
            + len(self.encoding.encode(role or ""))
            + 4
        )


class ChatHistoryStore:
    def __init__(
        self,
        redis_url: str,
        *,
        encoding_name: str,
        soft_limit_tokens: int,
        max_message_tokens: int,
        max_turns: int,
        ttl_sec: int,
    ) -> None:
        self.client = Redis.from_url(redis_url, decode_responses=True)
        self.token_counter = TokenCounter(encoding_name)
        self.soft_limit_tokens = soft_limit_tokens
        self.max_message_tokens = max_message_tokens
        self.max_turns = max_turns
        self.ttl_sec = ttl_sec

    def _messages_key(self, session_id: str) -> str:
        return f"chat:session:{session_id}:messages"

    def _identity_key(self, session_id: str) -> str:
        return f"chat:session:{session_id}:identity"

    def _normalize_message(self, role: str, content: str) -> HistoryMessage:
        trimmed_content, _ = self.token_counter.trim_text(
            content, self.max_message_tokens
        )
        token_count = self.token_counter.count_message(role, trimmed_content)
        return HistoryMessage(
            role=role,
            content=trimmed_content,
            token_count=token_count,
            created_at=datetime.now(timezone.utc).isoformat(),
        )

    def _total_tokens(self, messages: list[HistoryMessage]) -> int:
        return sum(message.token_count for message in messages)

    async def ping(self) -> bool:
        return bool(await self.client.ping())

    async def close(self) -> None:
        await self.client.aclose()

    async def get_messages(self, session_id: str) -> list[HistoryMessage]:
        if not session_id:
            return []

        rows = await self.client.lrange(self._messages_key(session_id), 0, -1)
        messages: list[HistoryMessage] = []
        for row in rows:
            try:
                payload = json.loads(row)
                messages.append(
                    HistoryMessage(
                        role=payload["role"],
                        content=payload["content"],
                        token_count=int(payload["token_count"]),
                        created_at=payload.get("created_at")
                        or datetime.now(timezone.utc).isoformat(),
                    )
                )
            except Exception:
                continue
        return messages

    async def clear_messages(self, session_id: str) -> None:
        if not session_id:
            return
        await self.client.delete(self._messages_key(session_id))

    async def clear_session(self, session_id: str) -> None:
        cleaned_session_id = (session_id or "").strip()
        if not cleaned_session_id:
            return
        await self.client.delete(
            self._messages_key(cleaned_session_id),
            self._identity_key(cleaned_session_id),
        )

    async def bind_identity(self, session_id: str, identity_id: str) -> None:
        cleaned_session_id = (session_id or "").strip()
        cleaned_identity_id = (identity_id or "").strip()
        if not cleaned_session_id or not cleaned_identity_id:
            return
        await self.client.set(
            self._identity_key(cleaned_session_id),
            cleaned_identity_id,
            ex=self.ttl_sec,
        )

    async def get_identity(self, session_id: str) -> str | None:
        cleaned_session_id = (session_id or "").strip()
        if not cleaned_session_id:
            return None
        value = await self.client.get(self._identity_key(cleaned_session_id))
        cleaned_value = (value or "").strip()
        return cleaned_value or None

    async def append_messages(
        self,
        session_id: str,
        messages_to_add: list[tuple[str, str]],
    ) -> list[HistoryMessage]:
        if not session_id:
            return []

        messages = await self.get_messages(session_id)
        for role, content in messages_to_add:
            messages.append(self._normalize_message(role, content))

        max_messages = max(self.max_turns * 2, 2)
        while len(messages) > max_messages:
            messages.pop(0)

        while (
            self._total_tokens(messages) > self.soft_limit_tokens and len(messages) > 1
        ):
            messages.pop(0)

        key = self._messages_key(session_id)
        serialized = [
            json.dumps(asdict(message), ensure_ascii=False) for message in messages
        ]
        pipeline = self.client.pipeline()
        pipeline.delete(key)
        if serialized:
            pipeline.rpush(key, *serialized)
            pipeline.expire(key, self.ttl_sec)
        await pipeline.execute()
        return messages

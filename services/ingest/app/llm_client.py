from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any

import httpx
from google import genai
from google.genai import types
from json_repair import repair_json
from pydantic import BaseModel

logger = logging.getLogger("clinic.ingest.llm")


class LLMJsonClient:
    def __init__(
        self,
        provider: str,
        enabled: bool,
        llm_base_url: str | None = None,
        llm_api_key: str | None = None,
        llm_model: str | None = None,
        gemini_base_url: str | None = None,
        gemini_api_key: str | None = None,
        gemini_model: str | None = None,
    ) -> None:
        self.provider = (provider or "gemini").strip().lower()
        self.llm_base_url = llm_base_url
        self.llm_api_key = llm_api_key
        self.llm_model = llm_model
        self.gemini_base_url = gemini_base_url
        self.gemini_api_key = gemini_api_key
        self.gemini_model = gemini_model
        self._gemini_client = None

        if self.provider == "gemini":
            self.enabled = enabled and all((gemini_api_key, gemini_model))
        elif self.provider == "vllm":
            self.enabled = enabled and all((llm_base_url, llm_api_key, llm_model))
        else:
            self.enabled = False

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 400,
        file_path: str | Path | None = None,
        request_label: str = "json_request",
    ) -> Any | None:
        if not self.enabled:
            return None

        if self.provider == "gemini":
            return self._complete_json_gemini(
                system_prompt, user_prompt, max_tokens, file_path, request_label
            )
        if self.provider == "vllm":
            return self._complete_json_openai(system_prompt, user_prompt, max_tokens)
        return None

    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[BaseModel] | Any,
        max_tokens: int = 400,
        file_path: str | Path | None = None,
        request_label: str = "structured_request",
    ) -> Any | None:
        if not self.enabled:
            return None
        if self.provider != "gemini":
            return None
        return self._generate_structured_gemini(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_schema=response_schema,
            max_tokens=max_tokens,
            file_path=file_path,
            request_label=request_label,
        )

    def complete_text(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 2000,
        file_path: str | Path | None = None,
        request_label: str = "text_request",
    ) -> str | None:
        if not self.enabled:
            return None

        if self.provider == "gemini":
            return self._complete_text_gemini(
                system_prompt, user_prompt, max_tokens, file_path, request_label
            )
        if self.provider == "vllm":
            return self._complete_text_openai(system_prompt, user_prompt, max_tokens)
        return None

    def extract_document_text(
        self,
        file_path: str | Path,
        max_tokens: int = 12000,
    ) -> str | None:
        return self.complete_text(
            system_prompt=(
                "Extract the document into clean markdown. "
                "Preserve headings, numbered steps, bullet lists, warnings, tables as markdown tables when possible, "
                "and important medical or operational details. "
                "Do not add commentary outside the document. "
                "If the PDF is scanned, perform OCR implicitly from the pages."
            ),
            user_prompt=(
                "Convert this PDF into structured markdown for downstream chunking and retrieval. "
                "Keep medically relevant instructions, diagnoses, treatment guidance, contraindications, procedures, "
                "schedules, and decision criteria. "
                "Skip decorative page numbers, duplicated headers/footers, and seals where possible."
            ),
            max_tokens=max_tokens,
            file_path=file_path,
            request_label=f"extract_document_text:{Path(file_path).name}",
        )

    def _gemini_client_instance(self):
        if self._gemini_client is None:
            client_kwargs = {"api_key": self.gemini_api_key}
            if self.gemini_base_url:
                client_kwargs["http_options"] = types.HttpOptions(
                    base_url=self.gemini_base_url
                )
            self._gemini_client = genai.Client(**client_kwargs)
        return self._gemini_client

    def _complete_json_openai(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int,
    ) -> Any | None:
        body = {
            "model": self.llm_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.0,
            "max_tokens": max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},
        }

        try:
            with httpx.Client(timeout=45.0) as client:
                res = client.post(
                    f"{self.llm_base_url}/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.llm_api_key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
            res.raise_for_status()
            data = res.json()
            message = ((data.get("choices") or [{}])[0].get("message") or {}).get(
                "content", ""
            )
            if not isinstance(message, str) or not message.strip():
                return None
            return json.loads(message)
        except Exception:
            return None

    def _complete_text_openai(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int,
    ) -> str | None:
        body = {
            "model": self.llm_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.0,
            "max_tokens": max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},
        }

        try:
            with httpx.Client(timeout=45.0) as client:
                res = client.post(
                    f"{self.llm_base_url}/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.llm_api_key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
            res.raise_for_status()
            data = res.json()
            message = ((data.get("choices") or [{}])[0].get("message") or {}).get(
                "content", ""
            )
            if not isinstance(message, str) or not message.strip():
                return None
            return message.strip()
        except Exception:
            return None

    def _complete_json_gemini(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int,
        file_path: str | Path | None = None,
        request_label: str = "json_request",
    ) -> Any | None:
        prompt = f"{system_prompt.strip()}\n\n{user_prompt.strip()}"

        try:
            started = time.perf_counter()
            logger.info(
                "GEMINI start request=%s file=%s max_tokens=%s",
                request_label,
                Path(file_path).name if file_path is not None else "",
                max_tokens,
            )
            client = self._gemini_client_instance()
            contents = [prompt]
            uploaded_file = None
            if file_path is not None:
                uploaded_file = client.files.upload(file=Path(file_path))
                contents = [uploaded_file, prompt]

            response = self._generate_gemini_response(
                client=client,
                contents=contents,
                max_tokens=max_tokens,
                response_mime_type="application/json",
            )
            message = (response.text or "").strip()
            if not message:
                logger.warning(
                    "GEMINI empty request=%s elapsed_ms=%.2f",
                    request_label,
                    (time.perf_counter() - started) * 1000,
                )
                return None
            logger.info(
                "GEMINI done request=%s elapsed_ms=%.2f",
                request_label,
                (time.perf_counter() - started) * 1000,
            )
            parsed = self._safe_json_loads(message)
            if parsed is None:
                preview = re.sub(r"\s+", " ", message)[:200]
                logger.warning(
                    "GEMINI invalid_json request=%s preview=%s",
                    request_label,
                    preview,
                )
                return None
            return parsed
        except Exception:
            logger.exception("GEMINI failed request=%s", request_label)
            return None

    def _generate_structured_gemini(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[BaseModel] | Any,
        max_tokens: int,
        file_path: str | Path | None = None,
        request_label: str = "structured_request",
    ) -> Any | None:
        prompt = f"{system_prompt.strip()}\n\n{user_prompt.strip()}"
        try:
            started = time.perf_counter()
            logger.info(
                "GEMINI start request=%s file=%s max_tokens=%s",
                request_label,
                Path(file_path).name if file_path is not None else "",
                max_tokens,
            )
            client = self._gemini_client_instance()
            contents = [prompt]
            if file_path is not None:
                uploaded_file = client.files.upload(file=Path(file_path))
                contents = [uploaded_file, prompt]

            response = client.models.generate_content(
                model=self.gemini_model,
                contents=contents,
                config=types.GenerateContentConfig(
                    temperature=0.0,
                    max_output_tokens=max_tokens,
                    response_mime_type="application/json",
                    response_schema=response_schema,
                ),
            )
            elapsed_ms = (time.perf_counter() - started) * 1000
            logger.info(
                "GEMINI done request=%s elapsed_ms=%.2f", request_label, elapsed_ms
            )

            if getattr(response, "parsed", None) is not None:
                return response.parsed

            message = (response.text or "").strip()
            if not message:
                logger.warning(
                    "GEMINI empty request=%s elapsed_ms=%.2f", request_label, elapsed_ms
                )
                return None
            parsed = self._safe_json_loads(message)
            if parsed is None:
                preview = re.sub(r"\s+", " ", message)[:200]
                logger.warning(
                    "GEMINI invalid_json request=%s preview=%s", request_label, preview
                )
            return parsed
        except Exception:
            logger.exception("GEMINI failed request=%s", request_label)
            return None

    def _complete_text_gemini(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int,
        file_path: str | Path | None = None,
        request_label: str = "text_request",
    ) -> str | None:
        prompt = f"{system_prompt.strip()}\n\n{user_prompt.strip()}"

        try:
            started = time.perf_counter()
            logger.info(
                "GEMINI start request=%s file=%s max_tokens=%s",
                request_label,
                Path(file_path).name if file_path is not None else "",
                max_tokens,
            )
            client = self._gemini_client_instance()
            contents = [prompt]
            if file_path is not None:
                uploaded_file = client.files.upload(file=Path(file_path))
                contents = [uploaded_file, prompt]

            response = self._generate_gemini_response(
                client=client,
                contents=contents,
                max_tokens=max_tokens,
                response_mime_type=None,
            )
            message = (response.text or "").strip()
            logger.info(
                "GEMINI done request=%s elapsed_ms=%.2f",
                request_label,
                (time.perf_counter() - started) * 1000,
            )
            return message or None
        except Exception:
            logger.exception("GEMINI failed request=%s", request_label)
            return None

    def _generate_gemini_response(
        self,
        client: Any,
        contents: list[Any],
        max_tokens: int,
        response_mime_type: str | None,
    ) -> Any:
        config_kwargs: dict[str, Any] = {
            "temperature": 0,
            "max_output_tokens": max_tokens,
        }
        if response_mime_type:
            config_kwargs["response_mime_type"] = response_mime_type
        return client.models.generate_content(
            model=self.gemini_model,
            contents=contents,
            config=types.GenerateContentConfig(**config_kwargs),
        )

    def _safe_json_loads(self, message: str) -> Any | None:
        text = (message or "").strip()
        if not text:
            return None

        candidates = []
        candidates.append(text)

        fence_match = re.search(
            r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE
        )
        if fence_match:
            candidates.append(fence_match.group(1).strip())

        for start_char, end_char in (("{", "}"), ("[", "]")):
            start = text.find(start_char)
            end = text.rfind(end_char)
            if start != -1 and end != -1 and end > start:
                candidates.append(text[start : end + 1].strip())

        seen = set()
        for candidate in candidates:
            normalized = candidate.strip()
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            try:
                return json.loads(normalized)
            except json.JSONDecodeError:
                try:
                    repaired = repair_json(normalized)
                    if repaired:
                        return json.loads(repaired)
                except Exception:
                    continue

        return None

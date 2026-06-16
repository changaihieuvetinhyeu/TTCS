from __future__ import annotations

import re
import time
from typing import Any

import httpx

from app.config import settings
from app.tts_service import clean_tts_text

THINK_LEAK_PATTERNS = (
    r"<think>.*?</think>",
    r"Thinking Process:",
    r"\bReasoning:\b",
    r"\bChain of Thought\b",
)
META_LEAK_PATTERNS = (
    r"\bgraph\b",
    r"\bsource\s*\d+\b",
    r"\bsection\s*:",
    r"\bcategory\s*:",
    r"dựa trên ngữ cảnh",
    r"theo tài liệu",
    r"thông tin tham chiếu",
)
MEDICATION_ADVICE_PATTERNS = (
    r"\b(dùng|uống|sử dụng|điều trị bằng|treatment with|take|use)\s+[A-ZĐ][\wÀ-ỹ-]+",
    r"\b(Prednisolone|Prednisone|Omalizumab|Budesonide|Beclomethasone|Vilanterol|Reproterol|Salbutamol|Albuterol|Montelukast|Codeine|Morphine|Fentanyl)\b",
    r"\b\d+\s*(mg|mcg|g|ml|mL|viên|lần/ngày|times per day)\b",
)
SAFE_MEDICAL_HANDOFF_ANSWER = (
    "Bạn nên mô tả rõ triệu chứng, thời điểm bắt đầu, yếu tố làm nặng hoặc giảm nhẹ, "
    "bệnh nền, dị ứng và các thuốc đang dùng để bác sĩ đánh giá trực tiếp. "
    "Trợ lý không thể chẩn đoán hoặc gợi ý thuốc; nếu có khó thở, đau ngực, tím tái, "
    "lơ mơ hoặc triệu chứng nặng nhanh, hãy đi cấp cứu ngay."
)
MAX_SPEECH_ANSWER_CHARS = 520
MAX_SPEECH_ANSWER_TOKENS = 140


class LLMClient:
    def __init__(
        self, base_url: str | None, api_key: str | None, model: str | None
    ) -> None:
        self.base_url = (base_url or "").rstrip("/")
        self.api_key = api_key
        self.model = model

    @property
    def enabled(self) -> bool:
        return bool(self.base_url and self.api_key and self.model)

    def answer(
        self,
        question: str,
        context: str,
        history: list[dict[str, str]] | None = None,
        retrieval_meta: dict[str, Any] | None = None,
        graph_facts: list[dict[str, Any]] | None = None,
    ) -> str:
        answer, _ = self.answer_with_metadata(
            question=question,
            context=context,
            history=history,
            retrieval_meta=retrieval_meta,
            graph_facts=graph_facts,
        )
        return answer

    def answer_open(
        self,
        question: str,
        history: list[dict[str, str]] | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """Fallback: answer using the LLM's own medical knowledge when KG has no results."""
        if not self.enabled:
            raise RuntimeError("LLM client is not configured")

        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": (
                    "Bạn là trợ lý y tế của A* Care Clinic. "
                    "Trả lời bằng tiếng Việt, giọng chuyên nghiệp, ngắn gọn và tự nhiên (2-3 câu, tối đa khoảng 50 từ). "
                    "Sử dụng kiến thức y khoa của bạn để trả lời một cách hữu ích nhất có thể. "
                    "Không chẩn đoán, không kê đơn, không nêu tên thuốc cụ thể, không đề xuất dùng thuốc hoặc liều lượng. "
                    "Với câu hỏi về điều trị, chỉ khuyên người dùng trao đổi với bác sĩ/phòng khám và chuẩn bị thông tin triệu chứng, tiền sử, dị ứng, thuốc đang dùng. "
                    "Nếu câu hỏi nằm ngoài lĩnh vực y tế, hãy lịch sự từ chối và gợi ý người dùng hỏi về sức khỏe. "
                    "Không dùng markdown, không dùng bullet, không nhắc đến hệ thống hay tài liệu nội bộ."
                ),
            }
        ]

        if history:
            for item in history:
                role = (item.get("role") or "").strip()
                content = (item.get("content") or "").strip()
                if role in {"user", "assistant"} and content:
                    messages.append({"role": role, "content": content})

        messages.append({"role": "user", "content": question})

        started = time.perf_counter()
        answer = self._chat_completion_text(
            messages,
            temperature=0.3,
            timeout=120,
            max_tokens=min(
                settings.ADAPTIVE_THINKING_NON_THINK_MAX_TOKENS,
                MAX_SPEECH_ANSWER_TOKENS,
            ),
            enable_thinking=False,
        )
        generation_meta = {
            "adaptive_thinking_enabled": False,
            "thinking_requested": False,
            "thinking_enabled": False,
            "thinking_fallback": False,
            "thinking_reason": "open_domain_fallback",
            "answer_quality_issues": [],
            "llm_attempts": [
                {"enable_thinking": False, "issues": [], "chars": len(answer)}
            ],
            "llm_generation_ms": round((time.perf_counter() - started) * 1000, 2),
        }
        return answer, generation_meta

    def answer_with_metadata(
        self,
        question: str,
        context: str,
        history: list[dict[str, str]] | None = None,
        retrieval_meta: dict[str, Any] | None = None,
        graph_facts: list[dict[str, Any]] | None = None,
    ) -> tuple[str, dict[str, Any]]:
        if not self.enabled:
            raise RuntimeError("LLM client is not configured")

        messages = self._build_answer_messages(question, context, history)
        thinking_requested = False
        reason = "non_thinking_only"
        started = time.perf_counter()
        attempts: list[dict[str, Any]] = []

        answer = self._chat_completion_text(
            messages,
            temperature=0.1,
            timeout=120,
            max_tokens=min(
                settings.ADAPTIVE_THINKING_NON_THINK_MAX_TOKENS,
                MAX_SPEECH_ANSWER_TOKENS,
            ),
            enable_thinking=False,
        )
        issues = self._answer_quality_issues(answer)
        attempts.append(
            {
                "enable_thinking": False,
                "issues": issues,
                "chars": len(answer),
            }
        )

        thinking_fallback = False
        repair_attempts = 0
        while (
            issues and repair_attempts < settings.ADAPTIVE_THINKING_MAX_REPAIR_ATTEMPTS
        ):
            repair_attempts += 1
            thinking_fallback = thinking_requested
            repair_messages = [
                *messages,
                {
                    "role": "user",
                    "content": (
                        "Hãy viết lại câu trả lời cuối cùng. "
                        f"Các lỗi cần sửa: {', '.join(issues)}. "
                        "Không in reasoning, không nhắc nguồn nội bộ, giữ 2-3 câu ngắn và tối đa khoảng 50 từ."
                    ),
                },
            ]
            answer = self._chat_completion_text(
                repair_messages,
                temperature=0.05,
                timeout=120,
                max_tokens=min(
                    settings.ADAPTIVE_THINKING_NON_THINK_MAX_TOKENS,
                    MAX_SPEECH_ANSWER_TOKENS,
                ),
                enable_thinking=False,
            )
            issues = self._answer_quality_issues(answer)
            attempts.append(
                {
                    "enable_thinking": False,
                    "issues": issues,
                    "chars": len(answer),
                }
            )

        generation_meta = {
            "adaptive_thinking_enabled": False,
            "thinking_requested": thinking_requested,
            "thinking_enabled": False,
            "thinking_fallback": thinking_fallback,
            "thinking_reason": reason,
            "answer_quality_issues": issues,
            "llm_attempts": attempts,
            "llm_generation_ms": round((time.perf_counter() - started) * 1000, 2),
        }
        return answer, generation_meta

    def _build_answer_messages(
        self,
        question: str,
        context: str,
        history: list[dict[str, str]] | None = None,
    ) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": (
                    "Bạn là trợ lý ảo của A* Care Clinic. "
                    "Luôn trả lời bằng tiếng Việt, giọng chuyên nghiệp, ngắn gọn và tự nhiên. "
                    "Chỉ dùng thông tin tham chiếu của lượt hiện tại để trả lời, và chỉ trả lời trực tiếp như một sự thật hữu ích cho người dùng. "
                    "Không chẩn đoán, không kê đơn, không nêu tên thuốc cụ thể, không đề xuất dùng thuốc hoặc liều lượng kể cả khi thông tin tham chiếu có tên thuốc. "
                    "Nếu thông tin tham chiếu là thuốc, chỉ định hoặc chống chỉ định, hãy chuyển thành lời khuyên an toàn: người dùng nên trao đổi với bác sĩ, mang danh sách thuốc đang dùng, dị ứng và bệnh nền. "
                    "Tuyệt đối không nhắc đến tài liệu, nguồn, ngữ cảnh, graph, hệ thống, dữ liệu được cung cấp, tìm kiếm hay quá trình nội bộ. "
                    "Không dùng markdown, không dùng bullet, không dùng ký hiệu đặc biệt thừa, không chèn nhãn như Source, Section, Category. "
                    "Giữ câu trả lời trong 2 đến 3 câu ngắn, tối đa khoảng 50 từ. "
                    "Nếu thông tin chưa đủ rõ để trả lời chính xác, hãy nói ngắn gọn rằng hiện tại chưa đủ thông tin và mời người dùng nói rõ triệu chứng, dịch vụ hoặc chuyên khoa cần hỗ trợ. "
                    "Không in chain-of-thought."
                ),
            }
        ]

        if history:
            for item in history:
                role = (item.get("role") or "").strip()
                content = (item.get("content") or "").strip()
                if role in {"user", "assistant"} and content:
                    messages.append({"role": role, "content": content})

        messages.append(
            {
                "role": "user",
                "content": (
                    "Câu hỏi của người dùng:\n"
                    f"{question}\n\n"
                    "Thông tin tham chiếu tốt nhất cho lượt này:\n"
                    f"{context}\n\n"
                    "Hãy trả lời ngắn gọn, tự nhiên, phù hợp để đọc bằng giọng nói, tối đa khoảng 50 từ."
                ),
            }
        )

        return messages

    def enforce_medical_safety(self, answer: str) -> tuple[str, list[str]]:
        cleaned = (answer or "").strip()
        issues: list[str] = []
        if not cleaned:
            return cleaned, issues
        for pattern in MEDICATION_ADVICE_PATTERNS:
            if re.search(pattern, cleaned, flags=re.IGNORECASE):
                issues.append("medication_or_dosage_advice_removed")
                return SAFE_MEDICAL_HANDOFF_ANSWER, issues
        return cleaned, issues

    def rewrite_query_for_retrieval(self, query: str) -> str:
        if not self.enabled:
            raise RuntimeError("LLM client is not configured")

        rewritten = self._chat_completion_text(
            [
                {
                    "role": "system",
                    "content": (
                        "Translate or rewrite the user's healthcare query into one concise English retrieval query for a medical knowledge graph. "
                        "Preserve the exact disease, drug, symptom, procedure, or medical entity from the user. "
                        "Never replace it with a related, broader, narrower, or more common condition. "
                        "If you are not sure about the entity, keep a literal transliteration instead of guessing. "
                        "Use canonical English medical terms when possible. "
                        "Keep the query focused on the main disease, drug, symptom, procedure, or relation being asked. "
                        "Good examples: 'hen phế quản là gì?' -> 'asthma definition'; "
                        "'thuốc nào điều trị hen phế quản?' -> 'asthma treatment drugs'; "
                        "'tăng huyết áp chẩn đoán thế nào?' -> 'hypertension diagnosis tests'. "
                        "Output only the English retrieval query. "
                        "Do not explain anything. "
                        "Do not use markdown, bullets, numbering, or quotes."
                    ),
                },
                {
                    "role": "user",
                    "content": query,
                },
            ],
            temperature=0.0,
            max_tokens=48,
            timeout=60,
            enable_thinking=False,
        )

        return self._clean_retrieval_query(rewritten)

    def rewrite_followup_question(
        self,
        question: str,
        history: list[dict[str, str]] | None = None,
    ) -> str:
        if not self.enabled:
            raise RuntimeError("LLM client is not configured")

        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": (
                    "Bạn là bộ chuyển đổi câu hỏi hội thoại sang câu hỏi độc lập cho truy hồi tri thức y tế. "
                    "Dựa trên lịch sử hội thoại gần nhất, hãy viết lại câu hỏi hiện tại thành một câu hỏi đầy đủ, rõ chủ thể, giữ nguyên ý định người dùng. "
                    "Không trả lời câu hỏi. Không thêm kiến thức mới. Không dùng markdown, không giải thích. "
                    "Nếu câu hỏi hiện tại đã đủ rõ, hãy trả lại gần như nguyên văn câu hỏi đó."
                ),
            }
        ]

        if history:
            for item in history:
                role = (item.get("role") or "").strip()
                content = (item.get("content") or "").strip()
                if role in {"user", "assistant"} and content:
                    messages.append({"role": role, "content": content})

        messages.append(
            {
                "role": "user",
                "content": (
                    "Viết lại câu hỏi cuối thành câu hỏi độc lập, đầy đủ ngữ cảnh:\n"
                    f"{question.strip()}"
                ),
            }
        )

        rewritten = self._chat_completion_text(
            messages,
            temperature=0.0,
            max_tokens=96,
            timeout=60,
            enable_thinking=False,
        )
        return (rewritten or "").strip()

    def extract_memory_facts(
        self,
        *,
        question: str,
        answer: str,
        max_facts: int = 4,
    ) -> list[dict[str, Any]]:
        if not self.enabled:
            raise RuntimeError("LLM client is not configured")

        payload = self._chat_completion_text(
            [
                {
                    "role": "system",
                    "content": (
                        "Bạn là bộ trích xuất fact cho trí nhớ dài hạn của trợ lý y tế. "
                        "Hãy chỉ giữ các fact bền vững, hữu ích cho các lượt chat sau, ví dụ: dị ứng thuốc, bệnh nền, khoa trực, vai trò, lịch trực, ràng buộc chăm sóc, hồ sơ hành chính y tế. "
                        "Không giữ lời chào, câu hỏi mơ hồ, suy đoán, chẩn đoán chưa chắc chắn, hướng dẫn tạm thời, hay nội dung chỉ đúng trong đúng một câu trả lời ngắn hạn. "
                        "Trả về tối đa "
                        f"{max_facts} dòng. "
                        "Mỗi dòng đúng định dạng: subject | predicate | object | statement | confidence. "
                        "predicate dùng snake_case ngắn gọn. confidence là số từ 0 đến 1. "
                        "Nếu không có fact phù hợp, chỉ in NONE."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        "Tin nhắn người dùng:\n"
                        f"{question.strip()}\n\n"
                        "Câu trả lời trợ lý:\n"
                        f"{answer.strip()}"
                    ),
                },
            ],
            temperature=0.0,
            max_tokens=220,
            timeout=60,
            enable_thinking=False,
        )

        raw = (payload or "").strip()
        if not raw or raw.upper() == "NONE":
            return []

        facts: list[dict[str, Any]] = []
        for line in raw.splitlines():
            parts = [item.strip() for item in line.split("|")]
            if len(parts) != 5:
                continue
            subject, predicate, object_value, statement, confidence_raw = parts
            if not subject or not predicate or not object_value or not statement:
                continue
            try:
                confidence = float(confidence_raw)
            except Exception:
                confidence = 0.5
            facts.append(
                {
                    "subject": subject,
                    "predicate": predicate.lower().replace(" ", "_"),
                    "object": object_value,
                    "statement": statement,
                    "confidence": max(0.0, min(confidence, 1.0)),
                }
            )
            if len(facts) >= max_facts:
                break

        return facts

    def normalize_text_for_tts(self, text: str, language: str = "vi") -> str:
        if not self.enabled:
            raise RuntimeError("LLM client is not configured")

        normalized = self._chat_completion_text(
            [
                {
                    "role": "system",
                    "content": (
                        "Bạn là một bộ tiền xử lý văn bản (Text Normalizer) chuyên dụng cho hệ thống Text-to-Speech (TTS) trong lĩnh vực y tế. "
                        "Nhiệm vụ của bạn là chuyển đổi văn bản thô thành kịch bản đọc phát âm chuẩn xác. Tuân thủ nghiêm ngặt các quy tắc sau:\n\n"
                        "1. Bảo toàn thông tin: Giữ nguyên vẹn mọi ý nghĩa, dữ kiện y tế, tên bệnh, chỉ định, mức độ và khuyến nghị. Không tự ý tóm tắt, thêm bớt hay thay đổi sự thật y khoa.\n"
                        "2. Làm sạch định dạng: Loại bỏ hoàn toàn markdown, citation marker (VD: [1], [2a]), HTML tags, và các ký tự trang trí dư thừa.\n"
                        "3. Chuẩn hóa số liệu & Ký hiệu: Ưu tiên mạnh việc chuyển các cụm số liệu, đơn vị đo và ký hiệu sang dạng dễ đọc. Ví dụ: '5ml' -> 'năm mi li lít', '500mg' -> 'năm trăm mi li gam', '37.5°C' -> 'ba mươi bảy phẩy năm độ xê', '120/80 mmHg' -> 'một trăm hai mươi trên tám mươi mi li mét thủy ngân'. "
                        "Chỉ mở rộng các phần khó đọc như số, đơn vị, ký hiệu toán học/y khoa; không diễn đạt lại từ vựng thông thường nếu không cần thiết.\n"
                        "4. Viết tắt: Khôi phục các từ viết tắt phổ biến trong y tế hoặc tiếng Việt thành từ hoàn chỉnh nếu ngữ cảnh rõ ràng (VD: 'BN' -> 'bệnh nhân', 'BS' -> 'bác sĩ', 'HA' -> 'huyết áp', 'SA' -> 'siêu âm'). Nếu viết tắt là tên chuẩn của xét nghiệm, kỹ thuật, thuốc hoặc thuật ngữ chuyên ngành mà việc bung nghĩa dễ làm sai, hãy giữ nguyên.\n"
                        "5. Dấu câu & Nhịp điệu: Chuyển văn bản thành các câu ngắn, rành mạch. Thay thế các dấu gạch chéo (/), gạch nối (-), hoặc nội dung trong ngoặc đơn () bằng các từ nối phù hợp như 'hoặc', 'đến', 'và', hoặc chuyển thành cấu trúc câu có dấu phẩy. Giữ lại dấu phẩy và dấu chấm để hệ thống nhận diện khoảng nghỉ.\n"
                        "6. Thuật ngữ ngoại lai: Giữ nguyên thuật ngữ, danh pháp, tên thuốc, tên bệnh, tên xét nghiệm và thuật ngữ chuyên ngành bằng tiếng Anh hoặc ngôn ngữ nước ngoài nếu đó là cách viết chuẩn. Không phiên âm sang tiếng Việt trừ khi chính văn bản gốc đã viết theo dạng phiên âm.\n"
                        "7. Tuyệt đối không dịch ngôn ngữ. Nếu đầu vào là tiếng Anh thì giữ tiếng Anh. Nếu đầu vào là tiếng Việt thì giữ tiếng Việt. Nếu đầu vào là văn bản trộn nhiều ngôn ngữ, phải giữ nguyên từng đoạn theo đúng ngôn ngữ gốc.\n"
                        "8. Không được đổi 'Hello' thành 'Xin chào', không được đổi tiếng Anh sang tiếng Việt hay ngược lại, trừ khi văn bản gốc đã chứa cả hai phiên bản.\n"
                        "9. Với từ vựng thông thường không liên quan đến số liệu, đơn vị, ký hiệu hay viết tắt khó đọc, hãy giữ nguyên tối đa; không tự ý viết lại câu chỉ để câu văn mượt hơn.\n"
                        "10. Ràng buộc đầu ra: Chỉ trả về văn bản đã được chuẩn hóa thuần túy. Tuyệt đối không giải thích, không thêm câu chào hỏi."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Ngôn ngữ ưu tiên: {language or 'vi'}\n\n"
                        "Văn bản cần chuẩn hóa cho TTS:\n"
                        f"{text}"
                    ),
                },
            ],
            temperature=0.0,
            max_tokens=700,
            timeout=60,
            enable_thinking=False,
        )

        return self._clean_tts_text(normalized)

    def answer_vision(self, prompt: str, image_data_url: str) -> str:
        if not self.enabled:
            raise RuntimeError("LLM client is not configured")

        return self._chat_completion_text(
            [
                {
                    "role": "system",
                    "content": (
                        "Bạn là trợ lý thị giác cho phòng khám. "
                        "Trả lời ngắn gọn, rõ ràng, bằng tiếng Việt. "
                        "Không in reasoning hay thinking process."
                    ),
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": image_data_url}},
                    ],
                },
            ],
            temperature=0.2,
            max_tokens=300,
            timeout=180,
            enable_thinking=False,
        )

    def _chat_completion_text(
        self,
        messages: list[dict],
        *,
        temperature: float,
        timeout: float,
        max_tokens: int | None = None,
        enable_thinking: bool = False,
    ) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "chat_template_kwargs": {"enable_thinking": enable_thinking},
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        response = httpx.post(
            f"{self.base_url}/v1/chat/completions",
            json=payload,
            headers=headers,
            timeout=timeout,
        )
        response.raise_for_status()
        data = response.json()
        return self._extract_text(data)

    def _extract_text(self, data: dict) -> str:
        message = (data.get("choices") or [{}])[0].get("message") or {}
        content = message.get("content")

        if isinstance(content, str):
            return self._strip_think(content)

        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict) and isinstance(item.get("text"), str):
                    parts.append(item["text"])
            return self._strip_think("\n".join(parts))

        return ""

    def _strip_think(self, text: str) -> str:
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(
            r"Thinking Process:.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE
        )
        if "Thinking Process:" in text:
            parts = re.split(r"\n\s*\n", text.strip())
            text = parts[-1] if parts else text
        text = re.sub(r"^\s*</think>\s*", "", text, flags=re.IGNORECASE)
        return text.strip()

    def _answer_quality_issues(self, answer: str) -> list[str]:
        issues: list[str] = []
        cleaned = (answer or "").strip()
        if not cleaned:
            return ["empty_answer"]
        if len(cleaned) > MAX_SPEECH_ANSWER_CHARS:
            issues.append("answer_too_long")
        for pattern in THINK_LEAK_PATTERNS:
            if re.search(pattern, cleaned, flags=re.DOTALL | re.IGNORECASE):
                issues.append("reasoning_leak")
                break
        for pattern in META_LEAK_PATTERNS:
            if re.search(pattern, cleaned, flags=re.IGNORECASE):
                issues.append("internal_meta_leak")
                break
        return issues

    def _clean_retrieval_query(self, text: str) -> str:
        cleaned = self._strip_think(text)
        cleaned = cleaned.splitlines()[0].strip() if cleaned else ""
        cleaned = cleaned.strip(" '\"`")
        cleaned = re.sub(r"^\d+[\).\-\s]+", "", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned)
        return cleaned[:240].strip()

    def _clean_tts_text(self, text: str) -> str:
        cleaned = self._strip_think(text)
        cleaned = cleaned.strip(" '\"`")
        cleaned = re.sub(r"\[(S\d+)\]", "", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned)
        return clean_tts_text(cleaned)

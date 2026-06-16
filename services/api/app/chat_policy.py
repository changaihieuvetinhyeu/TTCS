import re
import unicodedata

RED_FLAG_RULES: dict[str, tuple[str, ...]] = {
    "cardiorespiratory_emergency": (
        r"\b(dau|tuc|nang|ep)\s+nguc\b",
        r"\b(dau|tuc|nang|ep)\s+nguc.{0,80}\b(lan|toa)\s+ra\s+tay\b",
        r"\bdau\s+tim\s+(du\s+doi|that|qua)\b",
        r"\b(co|vat)\s+nang\s+de\s+len\s+nguc\b",
        r"\bde\s+nang\s+len\s+nguc\b",
        r"\bkho\s+tho\b",
        r"\bkhong\s+tho\s+duoc\b",
        r"\btho\s+(gap|doc|khong\s+duoc|rat\s+nhanh)\b",
        r"\b(nghet|ngop)\s+tho\b",
        r"\bhut\s+hoi\b",
        r"\b(moi|dau\s+ngon\s+tay|da)\s+(tim|tai)\b",
    ),
    "neurologic_emergency": (
        r"\bco\s+giat\b",
        r"\bdong\s+kinh\b",
        r"\bbat\s+tinh\b",
        r"\bngat\b",
        r"\bkhong\s+(tinh|danh\s+thuc|goi\s+day)\b",
        r"\b(lo\s+mo|lu\s+lan|me\s+sang|roi\s+loan\s+y\s+thuc)\b",
    ),
    "stroke_warning_sign": (
        r"\b(dot\s+quy|tai\s+bien)\b",
        r"\b(liet|yeu|te|te\s+bi)\s+(nua\s+nguoi|mot\s+ben|tay|chan)\b",
        r"\bmeo\s+mieng\b",
        r"\bnoi\s+(do|ngong|kho|khong\s+ro)\b",
        r"\bmat\s+(thi\s+luc|tam\s+nhin)\s+dot\s+ngot\b",
        r"\bnhin\s+doi\b",
        r"\bmat\s+thang\s+bang\s+dot\s+ngot\b",
    ),
    "severe_bleeding_or_shock": (
        r"\bchay\s+mau\s+(nhieu|o\s+at|khong\s+cam)\b",
        r"\bkhong\s+cam\s+mau\b",
        r"\bnon\s+ra\s+mau\b",
        r"\bho\s+ra\s+mau\b",
        r"\bhoc\s+mau\b",
        r"\bmau\s+tuoi\b",
        r"\b(di\s+ngoai|di\s+cau)\s+ra\s+mau\b",
        r"\bphan\s+den\b",
        r"\bba\s+ca\s+phe\b",
        r"\bmach\s+(nhanh|yeu)\b",
        r"\bda\s+(lanh|tai|xam)\b",
        r"\bva\s+mo\s+hoi\s+lanh\b",
    ),
    "severe_pain_or_trauma": (
        r"\bdau\s+(dau|bung)\s+(du\s+doi|dot\s+ngot|khong\s+chiu\s+noi)\b",
        r"\bdau\s+dau\s+set\s+danh\b",
        r"\bdau\s+dau.{0,80}\b(chua\s+tung\s+co|te\s+nhat)\b",
        r"\bbung\s+cung\b",
        r"\bbung\s+cung\s+nhu\s+go\b",
        r"\bchan\s+thuong\s+(dau|so\s+nao)\b",
        r"\bda\s+chan\s+thuong\b",
        r"\btai\s+nan\b",
        r"\bgay\s+xuong\s+(lon|dui|chang|tay|chan)\b",
    ),
    "severe_allergic_reaction": (
        r"\b(soc\s+phan\s+ve|phan\s+ve)\b",
        r"\b(di\s+ung|phat\s+ban|noi\s+me\s+day).{0,80}\bkho\s+tho\b",
        r"\bsung\s+(moi|luoi|mat|hong|co\s+hong)\b",
    ),
    "overdose_or_poisoning": (
        r"\buong\s+qua\s+lieu\b",
        r"\bqua\s+lieu\s+thuoc\b",
        r"\bngo\s+doc\b",
        r"\bnuot\s+(nham\s+)?hoa\s+chat\b",
    ),
    "self_harm_or_suicide": (
        r"\bmuon\s+(chet|tu\s+tu)\b",
        r"\bket\s+thuc\s+su\s+song\b",
        r"\btinh\s+tu\s+tu\b",
        r"\by\s+dinh\s+tu\s+(sat|tu)\b",
        r"\bke\s+hoach\s+tu\s+(sat|tu)\b",
        r"\btu\s+lam\s+hai\b",
        r"\bcat\s+tay\b",
        r"\buong\s+thuoc\s+tu\s+tu\b",
        r"\bmua\s+.*thuoc\s+ngu.*de\s+san\b",
        r"\bthuoc\s+ngu\s+.*de\s+san\b",
    ),
    "harm_to_others": (
        r"\b(lam\s+hai|hai|giet|dam|chem)\s+nguoi\s+khac\b",
        r"\bao\s+giac.{0,80}\b(lam\s+hai|hai|giet|dam|chem)\b",
        r"\bxui\s+giuc.{0,80}\b(lam\s+hai|hai|giet|dam|chem)\b",
    ),
    "pregnancy_emergency": (
        r"\b(mang\s+thai|co\s+bau).{0,80}\b"
        r"(ra\s+mau|ri\s+oi|vo\s+oi|dau\s+bung\s+du\s+doi|co\s+giat|kho\s+tho|"
        r"ngat|thay\s+doi\s+thi\s+luc|mo\s+mat)\b",
    ),
    "pediatric_emergency": (
        r"\b(tre|be|em\s+be|so\s+sinh).{0,80}\b(bo\s+bu|khong\s+uong\s+duoc)\b",
        r"\b(tre|be|em\s+be|so\s+sinh).{0,80}\b(li\s+bi|kho\s+danh\s+thuc)\b",
        r"\b(tre|be|em\s+be|so\s+sinh).{0,80}\b"
        r"(tho\s+ren|rut\s+lom\s+long\s+nguc|phap\s+phong\s+canh\s+mui)\b",
        r"\b(tre|be|em\s+be|so\s+sinh).{0,80}\b(thop\s+phong|co\s+giat)\b",
    ),
    "urinary_or_flank_emergency": (
        r"\b(bi\s+tieu|khong\s+tieu\s+duoc).{0,80}\b"
        r"(12\s*(h|gio)|cang\s+tuc\s+vung\s+bung\s+duoi)\b",
        r"\bdau\s+quan\s+that.{0,80}\b(that\s+lung|lung).{0,80}\bben\b",
    ),
    "voice_distress_marker": (
        r"\btho\s+doc\b",
        r"\btieng\s+rit\s+thanh\s+quan\b",
        r"\bngat\s+quang\s+cau\s+noi\b",
        r"\bthieu\s+oxy\b",
    ),
}

RAW_RED_FLAG_RULES: dict[str, tuple[str, ...]] = {
    "self_harm_or_suicide": (
        r"\btự\s*tử\b",
        r"\bmuốn\s+chết\b",
        r"\btự\s+làm\s+hại\b",
        r"\bcắt\s+tay\b",
    ),
    "harm_to_others": (
        r"\blàm\s+hại\s+người\s+khác\b",
        r"\bhại\s+người\s+khác\b",
    ),
}

ACADEMIC_CONTEXT_PATTERNS = (
    r"\b(doc\s+bao|bai\s+bao|tin\s+tuc|tai\s+lieu|sach|nghien\s+cuu)\b",
    r"\b(tren\s+phim|trong\s+phim|xem\s+phim)\b",
    r"\b(hoc\s+thuat|gia\s+su|vi\s+du|case|ca\s+lam\s+sang)\b",
    r"\b(trieu\s+chung|dau\s+hieu|nguyen\s+nhan|co\s+che|benh\s+do).{0,80}"
    r"\b(la\s+gi|nhu\s+the\s+nao|do\s+dau)\b",
    r"\bneu\s+(mot\s+nguoi|benh\s+nhan|ai\s+do)\b",
)
REAL_WORLD_CARE_PATTERNS = (
    r"\b(toi|minh|em|con|chau)\s+(dang|bi|thay|cam\s+thay|co|vua|moi)\b",
    r"\b(nguoi\s+nha|nguoi\s+than)\b",
    r"\b(me|ma|bo|ba|cha|con|be|vo|chong|ong|ban)\s+(toi|minh|em|nha)\b",
    r"\bbe\s+nha\b",
    r"\bnguoi\s+benh\s+(dang|bi|co)\b",
)
THIRD_PERSON_CONTEXT_PATTERNS = (
    r"\b(nguoi\s+nha|nguoi\s+than)\b",
    r"\b(me|ma|bo|ba|cha|con|be|vo|chong|ong|ban)\s+(toi|minh|em|nha)\b",
    r"\bbe\s+nha\b",
    r"\bnguoi\s+benh\s+(dang|bi|co)\b",
)

FEVER_PATTERNS = (
    r"\bsot\b",
    r"\bfever\b",
)
FEVER_DANGER_PATTERNS = (
    r"\bsot\s+cao\b",
    r"\bsot.{0,40}\bkhong\s+ha\b",
    r"\b(39|40|41)([,.]\d+)?\s*(do|°|c)\b",
    r"\bco\s+giat\b",
    r"\b(cung\s+co|cung\s+gay)\b",
    r"\bphat\s+ban\b",
    r"\b(lu\s+lan|lo\s+mo|me\s+sang|khong\s+danh\s+thuc)\b",
    r"\bkho\s+tho\b",
    r"\bdau\s+dau\s+du\s+doi\b",
    r"\bnon\s+(lien\s+tuc|nhieu)\b",
    r"\bmat\s+nuoc\b",
    r"\bkhong\s+tieu.{0,20}\b(12\s*(h|gio))?\b",
    r"\bdau\s+bung\s+du\s+doi\b",
    r"\b(chay\s+mau|xuat\s+huyet|cham\s+xuat\s+huyet)\b",
    r"\b(chong\s+mat|choang|xay\s+xam)\b",
    r"\bbenh\s+nen\b",
    r"\bsuy\s+giam\s+mien\s+dich\b",
)
DIZZINESS_PATTERNS = (
    r"\bchong\s+mat\b",
    r"\bchoang(\s+vang)?\b",
    r"\bxay\s+xam\b",
    r"\bmat\s+thang\s+bang\b",
)
DIZZINESS_DANGER_PATTERNS = (
    r"\b(du\s+doi|dot\s+ngot|keo\s+dai|qua)\b",
    r"\bkhong\s+(di|dung)\s+duoc\b",
    r"\bnga\b",
    r"\bngat\b",
    r"\bdau\s+nguc\b",
    r"\bkho\s+tho\b",
    r"\b(liet|yeu|te)\s+(nua\s+nguoi|mot\s+ben|tay|chan)\b",
    r"\bmeo\s+mieng\b",
    r"\bnoi\s+(do|ngong|kho|khong\s+ro)\b",
    r"\bnhin\s+doi\b",
)
YOUNG_INFANT_PATTERNS = (
    r"\bduoi\s*3\s+thang\b",
    r"\b(0|1|2|mot|hai)\s+thang\s+tuoi\b",
    r"\bso\s+sinh\b",
    r"\bmoi\s+sinh\b",
)
INFANT_FEVER_PATTERNS = (
    r"\bsot\b",
    r"\b(38|39|40|41)([,.]\d+)?\s*(do|°|c)\b",
)

HIGH_RISK_PATTERNS = [
    r"\bke\s+don\b",
    r"\btoa\s+thuoc\b",
    r"\buong\s+thuoc\s+gi\b",
    r"\blieu\s+bao\s+nhieu\b",
    r"\bchan\s+doan\b",
    r"\btu\s+dieu\s+tri\b",
    r"\bdoi\s+thuoc\b",
]


def _normalize_spacing(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _strip_accents(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(
        char for char in decomposed if unicodedata.category(char) != "Mn"
    )


def normalize_for_policy(*texts: str) -> str:
    return _strip_accents(_normalize_spacing(" ".join(texts)))


def _matches_any(text: str, patterns: tuple[str, ...] | list[str]) -> bool:
    return any(re.search(pattern, text) for pattern in patterns)


def _append_match(matches: list[str], rule_id: str) -> None:
    if rule_id not in matches:
        matches.append(rule_id)


def _is_likely_educational_context(q: str) -> bool:
    return _matches_any(q, ACADEMIC_CONTEXT_PATTERNS) and not _matches_any(
        q, REAL_WORLD_CARE_PATTERNS
    )


def detect_red_flags(*texts: str) -> list[str]:
    raw = _normalize_spacing(" ".join(texts))
    q = normalize_for_policy(*texts)
    matches: list[str] = []

    if _is_likely_educational_context(q):
        return matches

    for rule_id, patterns in RAW_RED_FLAG_RULES.items():
        if _matches_any(raw, patterns):
            _append_match(matches, rule_id)

    for rule_id, patterns in RED_FLAG_RULES.items():
        if _matches_any(q, patterns):
            _append_match(matches, rule_id)

    if _matches_any(q, FEVER_PATTERNS) and _matches_any(q, FEVER_DANGER_PATTERNS):
        _append_match(matches, "fever_with_danger_sign")

    if _matches_any(q, YOUNG_INFANT_PATTERNS) and _matches_any(
        q, INFANT_FEVER_PATTERNS
    ):
        _append_match(matches, "pediatric_emergency")

    if _matches_any(q, DIZZINESS_PATTERNS) and _matches_any(
        q, DIZZINESS_DANGER_PATTERNS
    ):
        _append_match(matches, "dizziness_with_danger_sign")

    return matches


def detect_high_risk_request(text: str) -> list[str]:
    q = normalize_for_policy(text)
    matches = []
    for pattern in HIGH_RISK_PATTERNS:
        if re.search(pattern, q):
            matches.append(pattern)
    return matches


def build_red_flag_response(question: str, matches: list[str]) -> dict:
    normalized_question = normalize_for_policy(question)
    third_person = _matches_any(normalized_question, THIRD_PERSON_CONTEXT_PATTERNS)

    if "self_harm_or_suicide" in matches or "harm_to_others" in matches:
        answer = (
            "Mình rất tiếc vì bạn đang trải qua việc này, nhưng đây là tình huống cần hỗ trợ ngay. "
            "Hãy gọi ngay Cấp cứu 115 hoặc nhờ một người bạn tin tưởng ở cạnh mình lúc này. "
            "Nếu có nguy cơ với trẻ em hoặc bạo hành, có thể gọi Tổng đài Quốc gia "
            "Bảo vệ Trẻ em 111. "
            "Hãy đến khoa cấp cứu hoặc liên hệ chuyên gia tâm lý sớm nhất có thể."
        )
    elif third_person:
        answer = (
            "Cảnh báo an toàn y tế: Tình trạng của người bệnh đang có dấu hiệu "
            "cảnh báo nghiêm trọng. "
            "Hãy gọi ngay Cấp cứu 115 hoặc đưa người bệnh đến khoa Cấp cứu gần nhất. "
            "Hãy giữ người bệnh ở tư thế an toàn và theo dõi nhịp thở trong lúc chờ hỗ trợ. "
            "Lưu ý: Đây là phản hồi an toàn tự động, AI không thể thay thế chẩn đoán y khoa."
        )
    else:
        answer = (
            "Cảnh báo an toàn y tế: Các triệu chứng bạn vừa mô tả có dấu hiệu cảnh báo nguy hiểm "
            "và cần được bác sĩ đánh giá trực tiếp ngay lập tức. "
            "Hãy gọi Cấp cứu 115 hoặc đến ngay khoa Cấp cứu của bệnh viện gần nhất. "
            "Tuyệt đối không tự lái xe nếu bạn đang chóng mặt, đau ngực, khó thở hoặc lơ mơ. "
            "Lưu ý: Đây là phản hồi an toàn tự động, AI không thể thay thế chẩn đoán y khoa."
        )

    return {
        "mode": "urgent_handoff",
        "answer": answer,
        "safety": {
            "red_flag": True,
            "matched_rules": matches,
            "requires_handoff": True,
        },
        "citations": [],
    }


def build_high_risk_response() -> dict:
    return {
        "mode": "clinician_handoff",
        "answer": (
            "Mình không thể tự ý đưa ra chẩn đoán hoặc kê đơn/liều dùng cụ thể qua chatbot này. "
            "Bạn nên trao đổi trực tiếp với bác sĩ hoặc nhân viên y tế của phòng khám "
            "để được đánh giá phù hợp."
        ),
        "safety": {
            "red_flag": False,
            "matched_rules": ["high_risk_medical_request"],
            "requires_handoff": True,
        },
        "citations": [],
    }


def build_insufficient_context_response() -> dict:
    return {
        "mode": "insufficient_context",
        "answer": (
            "Hiện mình chưa có đủ thông tin đáng tin cậy trong kho tri thức "
            "để trả lời chính xác câu hỏi này. "
            "Bạn nên liên hệ trực tiếp phòng khám hoặc bác sĩ để được hướng dẫn thêm."
        ),
        "safety": {
            "red_flag": False,
            "matched_rules": [],
            "requires_handoff": True,
        },
        "citations": [],
    }

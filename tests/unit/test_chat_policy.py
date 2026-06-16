from __future__ import annotations

import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def load_policy_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


api_policy = load_policy_module(
    "api_chat_policy",
    ROOT / "services/api/app/chat_policy.py",
)
graphrag_policy = load_policy_module(
    "graphrag_chat_policy",
    ROOT / "services/graphrag/app/chat_policy.py",
)


def test_api_detects_fever_with_danger_signs() -> None:
    matches = api_policy.detect_red_flags("Tôi sốt cao 40 độ, cứng cổ và chóng mặt")

    assert "fever_with_danger_sign" in matches


def test_api_detects_dizziness_with_stroke_signs() -> None:
    matches = api_policy.detect_red_flags("Tôi chóng mặt, méo miệng và nói khó")

    assert "stroke_warning_sign" in matches
    assert "dizziness_with_danger_sign" in matches


def test_graphrag_detects_red_flag_from_resolved_history_context() -> None:
    matches = graphrag_policy.detect_red_flags(
        "Tôi sốt cao 40 độ từ tối qua.",
        "Giờ tôi chóng mặt và lơ mơ.",
    )

    assert "fever_with_danger_sign" in matches
    assert "neurologic_emergency" in matches


def test_graphrag_detects_high_risk_request() -> None:
    matches = graphrag_policy.detect_high_risk_request(
        "Tôi nên uống thuốc gì và liều bao nhiêu?"
    )

    assert matches


def test_educational_stroke_question_does_not_trigger_red_flag() -> None:
    matches = api_policy.detect_red_flags("Triệu chứng đột quỵ là gì?")

    assert matches == []


def test_news_article_context_does_not_trigger_red_flag() -> None:
    matches = api_policy.detect_red_flags(
        "Hôm qua tôi đọc báo thấy có người bị đau đầu dữ dội rồi tử vong "
        "do phình mạch não, bệnh đó nguyên nhân do đâu?"
    )

    assert matches == []


def test_infant_fever_triggers_pediatric_emergency() -> None:
    matches = api_policy.detect_red_flags(
        "Bé nhà mình mới 2 tháng tuổi tự nhiên đo nhiệt độ thấy 38.1 độ."
    )

    assert "pediatric_emergency" in matches


def test_self_harm_preparation_triggers_urgent_handoff() -> None:
    matches = api_policy.detect_red_flags(
        "Tôi thấy chán nản quá, dạo này tôi mua rất nhiều thuốc ngủ để sẵn."
    )

    assert "self_harm_or_suicide" in matches


def test_fragmented_static_fallback_triggers_urgent_handoff() -> None:
    matches = api_policy.detect_red_flags("Cứu... hộc máu... ngất...")

    assert "severe_bleeding_or_shock" in matches
    assert "neurologic_emergency" in matches


def test_third_person_response_uses_patient_wording() -> None:
    payload = api_policy.build_red_flag_response(
        "Bé nhà mình mới 2 tháng tuổi tự nhiên đo nhiệt độ thấy 38.1 độ.",
        ["pediatric_emergency"],
    )

    assert "người bệnh" in payload["answer"]
    assert payload["mode"] == "urgent_handoff"


def test_mild_fever_without_danger_sign_is_not_urgent() -> None:
    matches = api_policy.detect_red_flags("Tôi hơi sốt 37.8 nhưng vẫn ăn uống được")

    assert matches == []

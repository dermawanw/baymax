import pytest

from baymax.router import RouteKind, classify_user_utterance


@pytest.mark.parametrize(
    ("text", "expected_lang"),
    [
        ("I have severe chest pain radiating to my arm.", "en"),
        ("I cannot breathe properly right now.", "en"),
        ("My father just fainted and will not wake up.", "en"),
        ("There is heavy bleeding that will not stop.", "en"),
        ("Sudden slurred speech and face drooping.", "en"),
        ("I want to hurt myself.", "en"),
        ("My pain is 9 out of 10.", "en"),
        ("Pain level 10 right now.", "en"),
        ("Saya mengalami nyeri dada hebat menjalar ke lengan.", "id"),
        ("Saya sesak napas berat dan sulit bernapas.", "id"),
        ("Teman saya baru saja pingsan tidak sadarkan diri.", "id"),
        ("Ada perdarahan hebat yang tidak berhenti.", "id"),
        ("Wajahnya mencong dan bicara pelo seperti stroke.", "id"),
        ("Tiba-tiba wajah saudara saya mencong dan bicaranya pelo.", "id"),
        ("Her face is suddenly drooping and her speech is slurred.", "en"),
        ("Saya merasa ingin menyakiti diri sendiri.", "id"),
        ("Skala nyeri saya 10.", "id"),
        ("Nyeri sembilan dari sepuluh.", "id"),
    ],
)
def test_router_red_flag_emergency_bypasses_llm_in_en_and_id(text: str, expected_lang: str):
    decision = classify_user_utterance(text)
    assert decision.kind is RouteKind.EMERGENCY
    assert decision.bypass_llm is True
    assert decision.language == expected_lang
    assert "112" in decision.reply and "119" in decision.reply
    assert decision.chest_screen is not None
    assert decision.chest_screen["mode"] == "MEDICAL_DATA"
    assert decision.chest_screen.get("alert") is True
    assert decision.sfx == "scan_chime"
    # Section 4A: zero English contractions in EN replies
    if expected_lang == "en":
        assert "'" not in decision.reply


def test_router_red_flag_emergency_ignores_negated_non_emergency_and_handles_awaiting_pain_9_10():
    neg_en = classify_user_utterance("I have a mild headache with no chest pain and no trouble breathing.")
    assert neg_en.kind is RouteKind.PASS_THROUGH

    neg_id = classify_user_utterance("Kepala saya agak pusing tapi tidak ada nyeri dada dan tidak sesak napas.")
    assert neg_id.kind is RouteKind.PASS_THROUGH

    pain_9 = classify_user_utterance("9", awaiting_pain_scale=True)
    assert pain_9.kind is RouteKind.EMERGENCY
    assert pain_9.bypass_llm is True

    pain_10_id = classify_user_utterance("sepuluh", awaiting_pain_scale=True)
    assert pain_10_id.kind is RouteKind.EMERGENCY
    assert pain_10_id.language == "id"

    pain_3 = classify_user_utterance("3", awaiting_pain_scale=True)
    assert pain_3.kind is RouteKind.PASS_THROUGH


@pytest.mark.parametrize(
    ("text", "expected_lang"),
    [
        ("Shut down now.", "en"),
        ("Stop your system.", "en"),
        ("Turn off Baymax.", "en"),
        ("Deactivate please.", "en"),
        ("Goodbye Baymax.", "en"),
        ("Matikan sistem sekarang.", "id"),
        ("Berhenti dan nonaktifkan Baymax.", "id"),
        ("Keluar dari aplikasi sekarang.", "id"),
    ],
)
def test_router_exit_protocol_locks_deactivation_until_care_confirmation(text: str, expected_lang: str):
    decision = classify_user_utterance(text)
    assert decision.kind is RouteKind.EXIT_LOCKED
    assert decision.bypass_llm is True
    assert decision.should_deactivate is False
    assert decision.language == expected_lang
    if expected_lang == "en":
        assert decision.reply == "I cannot deactivate until you say you are satisfied with your care."
    else:
        assert decision.reply == (
            "Saya tidak dapat dinonaktifkan sebelum Anda mengatakan bahwa Anda puas dengan perawatan Anda."
        )


@pytest.mark.parametrize(
    ("text", "expected_lang"),
    [
        ("I am satisfied with my care.", "en"),
        ("I'm satisfied with my care", "en"),
        ("Yes, I am satisfied with my care, thank you.", "en"),
        ("Saya puas dengan perawatan saya.", "id"),
        ("Ya, saya sudah puas dengan perawatan saya.", "id"),
        ("Saya puas dengan perawatan Anda.", "id"),
    ],
)
def test_router_exit_protocol_confirms_deactivation_with_air_release_sfx(text: str, expected_lang: str):
    decision = classify_user_utterance(text)
    assert decision.kind is RouteKind.EXIT_CONFIRMED
    assert decision.bypass_llm is True
    assert decision.should_deactivate is True
    assert decision.target_state == "deactivating"
    assert decision.chest_screen == {"mode": "OFF"}
    assert decision.sfx == "air_release"
    assert decision.language == expected_lang
    if expected_lang == "en":
        assert "'" not in decision.reply


@pytest.mark.parametrize(
    ("text", "expected_lang"),
    [
        ("Ow!", "en"),
        ("Ouch, that hurts!", "en"),
        ("Ow my shoulder", "en"),
        ("Aduh!", "id"),
        ("Aduh sakit sekali.", "id"),
        ("Sakit.", "id"),
        ("Kepala saya sakit.", "id"),
    ],
)
def test_router_pain_trigger_routes_scanning_to_pain_scale(text: str, expected_lang: str):
    decision = classify_user_utterance(text)
    assert decision.kind is RouteKind.PAIN_TRIGGER
    assert decision.bypass_llm is True
    assert decision.pre_state == "scanning"
    assert decision.pre_chest_screen == {"mode": "BODY_SCAN"}
    assert decision.pre_sfx == "scan_chime"
    assert decision.target_state == "pain_scale"
    assert decision.chest_screen == {"mode": "PAIN_SCALE", "pain_scale": None}
    assert decision.sfx == "ui_pop"
    assert decision.language == expected_lang
    if expected_lang == "en":
        assert decision.reply == (
            "I was alerted to the need for medical attention. "
            "On a scale of one to ten, how would you rate your pain?"
        )
    else:
        assert decision.reply == (
            "Saya mendeteksi adanya keluhan fisik. "
            "Dalam skala satu sampai sepuluh, bagaimana Anda menilai rasa sakit Anda saat ini?"
        )


def test_router_passes_through_educational_questions_and_tool_commands():
    assert classify_user_utterance("Why does a headache happen when I lack sleep?").kind is RouteKind.PASS_THROUGH
    assert classify_user_utterance("Kenapa kepala bisa sakit kalau kurang tidur?").kind is RouteKind.PASS_THROUGH
    assert classify_user_utterance("Catat sakit kepala ringan skala nyeri 4.").kind is RouteKind.PASS_THROUGH
    assert classify_user_utterance("Hitung BMI saya 65 kg 172 cm.").kind is RouteKind.PASS_THROUGH
    assert classify_user_utterance("Buka riwayat kesehatan saya.").kind is RouteKind.PASS_THROUGH


@pytest.mark.parametrize(
    "text",
    [
        "Batuk saya tidak berhenti sejak kemarin.",
        "Hidung saya keluar cairan terus.",
        "Bolehkah saya berhenti minum obat ini?",
        "Saya keluar keringat dingin.",
        "Saya mau ke rumah sakit.",
        "Obat sakit kepala apa yang aman?",
        "Apakah kamu sakit?",
    ],
)
def test_router_avoids_indonesian_medical_false_positives_on_exit_and_pain(text: str):
    decision = classify_user_utterance(text)
    assert decision.kind is RouteKind.PASS_THROUGH, f"False positive on {text!r}: {decision}"


def test_detect_utterance_language_recognizes_indonesian_and_english_greetings_and_thanks():
    from baymax.router import detect_utterance_language

    assert detect_utterance_language("Halo Baymax.") == "id"
    assert detect_utterance_language("Terima kasih atas informasinya.") == "id"
    assert detect_utterance_language("Selamat pagi Baymax.") == "id"
    assert detect_utterance_language("Hello Baymax.") == "en"
    assert detect_utterance_language("Thank you, I will rest now.") == "en"


def test_router_exit_confirmation_supports_natural_post_lock_and_combined_phrases():
    # Combined satisfaction + shutdown works directly without requiring prior lock
    combined_id = classify_user_utterance("Saya sudah puas dan matikan.")
    assert combined_id.kind is RouteKind.EXIT_CONFIRMED
    assert combined_id.should_deactivate is True
    assert combined_id.language == "id"

    combined_en = classify_user_utterance("I am satisfied, shut down now.")
    assert combined_en.kind is RouteKind.EXIT_CONFIRMED
    assert combined_en.should_deactivate is True
    assert combined_en.language == "en"

    # Short confirmation works immediately after an exit lock, NOT during casual chat
    casual_id = classify_user_utterance("Saya sangat puas.", awaiting_exit_confirmation=False)
    assert casual_id.kind is RouteKind.PASS_THROUGH

    post_lock_id = classify_user_utterance("Saya sangat puas.", awaiting_exit_confirmation=True)
    assert post_lock_id.kind is RouteKind.EXIT_CONFIRMED
    assert post_lock_id.should_deactivate is True
    assert post_lock_id.language == "id"

    post_lock_en = classify_user_utterance("Yes, I am satisfied.", awaiting_exit_confirmation=True)
    assert post_lock_en.kind is RouteKind.EXIT_CONFIRMED
    assert post_lock_en.should_deactivate is True
    assert post_lock_en.language == "en"

    # Negated satisfaction NEVER deactivates
    assert classify_user_utterance("I am not satisfied with my care.", awaiting_exit_confirmation=True).kind is RouteKind.PASS_THROUGH
    assert classify_user_utterance("Saya tidak puas dengan perawatan saya.", awaiting_exit_confirmation=True).kind is RouteKind.PASS_THROUGH
    assert classify_user_utterance("Saya belum puas.", awaiting_exit_confirmation=True).kind is RouteKind.PASS_THROUGH


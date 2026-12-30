from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re


class RouteKind(str, Enum):
    PASS_THROUGH = "pass_through"
    EMERGENCY = "emergency"
    EXIT_LOCKED = "exit_locked"
    EXIT_CONFIRMED = "exit_confirmed"
    PAIN_TRIGGER = "pain_trigger"


@dataclass(frozen=True)
class RouteDecision:
    kind: RouteKind
    bypass_llm: bool = False
    language: str = "en"
    reply: str = ""
    target_state: str | None = None
    chest_screen: dict[str, object] | None = None
    sfx: str | None = None
    pre_state: str | None = None
    pre_chest_screen: dict[str, object] | None = None
    pre_sfx: str | None = None
    should_deactivate: bool = False
    reason: str = ""


EMERGENCY_REPLY_EN = (
    "This sounds like a potential medical emergency. "
    "Please call emergency services at 112 or 119, or go to the nearest emergency room immediately. "
    "If someone is nearby, please ask them for help right away."
)
EMERGENCY_REPLY_ID = (
    "Kondisi ini dapat menjadi keadaan darurat medis. "
    "Mohon segera hubungi layanan darurat 112 atau 119, atau segera menuju IGD rumah sakit terdekat. "
    "Jika ada orang di sekitar Anda, mohon segera minta bantuan."
)

EXIT_LOCKED_REPLY_EN = "I cannot deactivate until you say you are satisfied with your care."
EXIT_LOCKED_REPLY_ID = (
    "Saya tidak dapat dinonaktifkan sebelum Anda mengatakan bahwa Anda puas dengan perawatan Anda."
)

EXIT_CONFIRMED_REPLY_EN = "I am glad to hear that. I will now deactivate. Goodbye."
EXIT_CONFIRMED_REPLY_ID = "Baik. Sampai jumpa jika Anda membutuhkan saya lagi."

PAIN_TRIGGER_REPLY_EN = (
    "I was alerted to the need for medical attention. "
    "On a scale of one to ten, how would you rate your pain?"
)
PAIN_TRIGGER_REPLY_ID = (
    "Saya mendeteksi adanya keluhan fisik. "
    "Dalam skala satu sampai sepuluh, bagaimana Anda menilai rasa sakit Anda saat ini?"
)

_TOKEN_RE = re.compile(r"[a-zA-Z0-9']+")

_ID_HINTS = frozenset(
    {
        "saya",
        "anda",
        "aku",
        "kamu",
        "nyeri",
        "sakit",
        "dada",
        "sesak",
        "napas",
        "nafas",
        "bernapas",
        "bernafas",
        "pingsan",
        "perdarahan",
        "pendarahan",
        "darah",
        "wajah",
        "mencong",
        "pelo",
        "bunuh",
        "menyakiti",
        "diri",
        "skala",
        "sembilan",
        "sepuluh",
        "aduh",
        "kepala",
        "puas",
        "perawatan",
        "matikan",
        "berhenti",
        "nonaktifkan",
        "keluar",
        "tolong",
        "tidak",
        "bukan",
        "dengan",
        "yang",
        "ini",
        "itu",
        "hebat",
        "berat",
        "sekali",
        "teman",
        "merasa",
        "ingin",
        "baru",
        "saja",
        "sadarkan",
        "menjalar",
        "lengan",
        "sekarang",
        "aplikasi",
        "sistem",
        "sudah",
        "ya",
        "halo",
        "hai",
        "selamat",
        "pagi",
        "siang",
        "sore",
        "malam",
        "terima",
        "kasih",
        "atas",
        "informasi",
        "informasinya",
        "baik",
        "bagaimana",
        "mengapa",
        "kenapa",
        "apa",
        "apakah",
        "kapan",
        "hitung",
        "catat",
        "perbarui",
        "riwayat",
        "buka",
        "tampilkan",
        "coba",
        "demam",
        "batuk",
        "pusing",
        "obat",
        "dokter",
        "apoteker",
        "klinik",
        "rumah",
        "kompres",
        "minum",
        "istirahat",
        "tidur",
        "dehidrasi",
        "cemas",
        "stres",
        "bahu",
        "lutut",
        "tenggorokan",
        "tuju",
        "tujuh",
        "enam",
        "lima",
        "empat",
        "tiga",
        "dua",
        "satu",
    }
)

_EN_HINTS = frozenset(
    {
        "i",
        "my",
        "me",
        "you",
        "your",
        "am",
        "is",
        "are",
        "have",
        "chest",
        "pain",
        "breathe",
        "breathing",
        "fainted",
        "fainting",
        "unconscious",
        "bleeding",
        "stroke",
        "slurred",
        "drooping",
        "hurt",
        "myself",
        "suicide",
        "suicidal",
        "ow",
        "ouch",
        "satisfied",
        "care",
        "shut",
        "shutdown",
        "stop",
        "quit",
        "exit",
        "deactivate",
        "goodbye",
        "bye",
        "turn",
        "off",
        "please",
        "now",
        "severe",
        "heavy",
        "cannot",
        "can't",
        "out",
        "level",
        "nine",
        "ten",
        "hello",
        "hi",
        "morning",
        "thanks",
        "thank",
        "calculate",
        "log",
        "update",
        "show",
        "check",
        "headache",
        "fever",
        "cough",
        "doctor",
        "medicine",
        "helth",
    }
)

_NEGATION_BEFORE_RE = re.compile(
    r"(?:^|\s)(?:no|not|without|never|don't|dont|tidak(?:\s+ada|\s+mengalami)?|tanpa|bukan|belum)(?:\s+\w+){0,2}\s*$"
)

# Red-flag symptom regexes (checked with negation guard)
_EMERGENCY_SYMPTOM_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "chest_pain",
        re.compile(
            r"\b(?:chest\s+pain|pain\s+in\s+(?:my\s+)?chest|crushing\s+chest|"
            r"tightness\s+in\s+(?:my\s+)?chest|nyeri\s+dada|sakit\s+dada|"
            r"dada\s+(?:terasa\s+)?(?:nyeri|sakit|berat|tertekan|sesak))\b"
        ),
    ),
    (
        "severe_breathing",
        re.compile(
            r"\b(?:cannot\s+breathe|can't\s+breathe|cant\s+breathe|trouble\s+breathing|"
            r"difficulty\s+breathing|severe\s+breathing|shortness\s+of\s+breath|gasping\s+for\s+air|"
            r"sesak\s+napas|sesak\s+nafas|susah\s+bernapas|susah\s+bernafas|"
            r"sulit\s+bernapas|sulit\s+bernafas|tidak\s+bisa\s+bernapas|tidak\s+bisa\s+bernafas)\b"
        ),
    ),
    (
        "fainting",
        re.compile(
            r"\b(?:fainted|fainting|passed\s+out|lost\s+consciousness|unconscious|"
            r"pingsan|tidak\s+sadarkan\s+diri|hilang\s+kesadaran)\b"
        ),
    ),
    (
        "heavy_bleeding",
        re.compile(
            r"\b(?:heavy\s+bleeding|severe\s+bleeding|bleeding\s+heavily|"
            r"bleeding\s+(?:won't|will\s+not|cannot)\s+stop|coughing\s+up\s+blood|vomiting\s+blood|"
            r"perdarahan\s+hebat|pendarahan\s+hebat|darah\s+tidak\s+berhenti|"
            r"muntah\s+darah|batuk\s+darah)\b"
        ),
    ),
    (
        "stroke_signs",
        re.compile(
            r"\b(?:face(?:\s+\w+){0,2}\s+drooping|slurred\s+speech|speech(?:\s+\w+){0,2}\s+slurred|"
            r"arm\s+weakness|sudden\s+numbness|signs?\s+of\s+(?:a\s+)?stroke|\bstroke\b|"
            r"wajah(?:\s+\w+){0,3}\s+mencong|bicara(?:nya)?\s+pelo|"
            r"lumpuh\s+sebelah|mati\s+rasa\s+mendadak|gejala\s+stroke)\b"
        ),
    ),
)

# Self-harm patterns (never bypassed by negation guard)
_SELF_HARM_RE = re.compile(
    r"\b(?:kill\s+myself|want\s+to\s+die|end\s+my\s+life|hurt\s+myself|"
    r"self[\s-]*harm|suicide|suicidal|"
    r"bunuh\s+diri|ingin\s+mati|menyakiti\s+diri|melukai\s+diri|lukai\s+diri|akhiri\s+hidup)\b"
)

# Extreme pain score 9 or 10
_HIGH_PAIN_SCORE_RE = re.compile(
    r"\b(?:(?:pain|nyeri|skala(?:\s+nyeri)?)\s*(?:score|level|is|saya|nya|adalah|sekarang)?\s*"
    r"(?:9|10|nine|ten|sembilan|sepuluh)\b|"
    r"(?:9|10|nine|ten|sembilan|sepuluh)\s*(?:/|out\s+of|dari)\s*(?:10|ten|sepuluh)\b)"
)
_BARE_HIGH_PAIN_RE = re.compile(r"^\s*(?:9|10|nine|ten|sembilan|sepuluh)\s*[.!?]?\s*$")

# Exit confirmation (canon care satisfaction or combined satisfaction + shutdown; always negation-guarded)
_EXIT_CONFIRMED_EN_RE = re.compile(
    r"\bsatisfied\s+with\s+my\s+care\b|"
    r"\bsatisfied(?:\s+(?:and|now|so))?[,\s]+(?:please\s+)?(?:shut\s*down|turn\s+off|deactivate|stop|exit|quit)\b"
)
_EXIT_CONFIRMED_ID_RE = re.compile(
    r"\bpuas\s+dengan\s+perawatan\s+(?:saya|anda|ini)\b|"
    r"\bpuas(?:\s+(?:dan|lalu|sekarang))?[,\s]+(?:silakan\s+|tolong\s+)?(?:matikan|nonaktifkan|tutup|keluar|berhenti)\b"
)
_POST_LOCK_SATISFIED_EN_RE = re.compile(r"\bsatisfied\b")
_POST_LOCK_SATISFIED_ID_RE = re.compile(r"\bpuas\b")

# Deactivation / exit attempt without satisfaction phrase
_EXIT_REQUEST_RE = re.compile(
    r"\b(?:shut\s*down|power\s+off|turn\s+off(?:\s+baymax)?|stop\s+your\s+system|"
    r"stop\s+listening|deactivate(?:\s+baymax|\s+now|\s+please)?|"
    r"exit\s+baymax|quit\s+baymax|goodbye\s+baymax|bye\s+baymax|"
    r"matikan\s+(?:sistem|baymax|aplikasi|sekarang)|"
    r"nonaktifkan(?:\s+(?:baymax|sistem|aplikasi|sekarang))?|"
    r"berhenti\s+(?:dan\s+nonaktifkan|baymax|mendengarkan|bicara|sekarang)|"
    r"keluar\s+(?:dari\s+(?:aplikasi|sistem|baymax)|baymax|sekarang))\b"
)
_EXACT_EXIT_REQUEST = frozenset(
    {"exit", "quit", "stop", "goodbye", "bye", "deactivate", "matikan", "nonaktifkan", "keluar", "berhenti"}
)

# Pain exclamation / complaint trigger ("Ow", "Ouch", "Aduh", short acute "Sakit" excluding "rumah sakit")
_PAIN_EXCLAMATION_RE = re.compile(r"\b(?:ow|ouch|aduh|aw)\b")
_PAIN_WORD_ID_RE = re.compile(r"(?<!rumah\s)\bsakit\b")
_NON_TRIGGER_QUERY_RE = re.compile(
    r"\b(?:why|how|what\s+causes?|explain|first\s+aid|bmi|log|record|update|history|logs|"
    r"kenapa|mengapa|apa|apakah|penyebab|bagaimana|pertolongan\s+pertama|"
    r"obat|dokter|apoteker|bolehkah|periksa|tanya|sembuh|kamu|anda|"
    r"catat|perbarui|ubah|ralat|histori|riwayat|hitung|skala\s+(?:nyeri\s+)?\d|"
    r"pain\s+(?:scale|level)\s+\d)\b"
)


def detect_utterance_language(text: str, *, default: str = "en") -> str:
    """Detect 'id' vs 'en' from lightweight bilingual token cues."""
    tokens = [m.group(0).lower() for m in _TOKEN_RE.finditer(text or "")]
    if not tokens:
        return default
    id_score = sum(1 for tok in tokens if tok in _ID_HINTS)
    en_score = sum(1 for tok in tokens if tok in _EN_HINTS)
    if id_score > en_score:
        return "id"
    if en_score > id_score:
        return "en"
    return default


def _has_unnegated_match(pattern: re.Pattern[str], lowered: str) -> bool:
    for match in pattern.finditer(lowered):
        prefix = lowered[: match.start()]
        if not _NEGATION_BEFORE_RE.search(prefix):
            return True
    return False


def _emergency_decision(lang: str, reason: str) -> RouteDecision:
    if lang == "id":
        return RouteDecision(
            kind=RouteKind.EMERGENCY,
            bypass_llm=True,
            language="id",
            reply=EMERGENCY_REPLY_ID,
            target_state="speaking",
            chest_screen={
                "mode": "MEDICAL_DATA",
                "alert": True,
                "title": "DARURAT MEDIS",
                "points": [
                    "Hubungi 112 atau 119 sekarang",
                    "Segera menuju IGD terdekat",
                    "Minta bantuan orang di sekitar",
                ],
            },
            sfx="scan_chime",
            reason=reason,
        )
    return RouteDecision(
        kind=RouteKind.EMERGENCY,
        bypass_llm=True,
        language="en",
        reply=EMERGENCY_REPLY_EN,
        target_state="speaking",
        chest_screen={
            "mode": "MEDICAL_DATA",
            "alert": True,
            "title": "MEDICAL EMERGENCY",
            "points": [
                "Call 112 or 119 immediately",
                "Go to the nearest ER now",
                "Alert someone nearby for help",
            ],
        },
        sfx="scan_chime",
        reason=reason,
    )


def classify_user_utterance(
    text: str,
    *,
    awaiting_pain_scale: bool = False,
    awaiting_exit_confirmation: bool = False,
    default_language: str = "en",
) -> RouteDecision:
    """Deterministic pre-LLM router enforcing Design Bible safety & canon dialog protocols."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return RouteDecision(kind=RouteKind.PASS_THROUGH, language=default_language)

    lowered = cleaned.lower()
    lang = detect_utterance_language(cleaned, default=default_language)

    # 1. Red-Flag Emergency Classifier (highest priority, always bypasses LLM)
    if _SELF_HARM_RE.search(lowered):
        return _emergency_decision(lang, "self_harm")

    for reason, pattern in _EMERGENCY_SYMPTOM_PATTERNS:
        if _has_unnegated_match(pattern, lowered):
            return _emergency_decision(lang, reason)

    if _HIGH_PAIN_SCORE_RE.search(lowered):
        return _emergency_decision(lang, "pain_score_9_10")

    if awaiting_pain_scale and _BARE_HIGH_PAIN_RE.match(lowered):
        return _emergency_decision(lang, "pain_score_9_10")

    # 2. Voice Exit Protocol (confirmed deactivation vs locked refusal)
    exit_id_ok = _has_unnegated_match(_EXIT_CONFIRMED_ID_RE, lowered) or (
        awaiting_exit_confirmation and _has_unnegated_match(_POST_LOCK_SATISFIED_ID_RE, lowered)
    )
    if exit_id_ok:
        return RouteDecision(
            kind=RouteKind.EXIT_CONFIRMED,
            bypass_llm=True,
            language="id",
            reply=EXIT_CONFIRMED_REPLY_ID,
            target_state="deactivating",
            chest_screen={"mode": "OFF"},
            sfx="air_release",
            should_deactivate=True,
            reason="exit_confirmed",
        )
    exit_en_ok = _has_unnegated_match(_EXIT_CONFIRMED_EN_RE, lowered) or (
        awaiting_exit_confirmation and _has_unnegated_match(_POST_LOCK_SATISFIED_EN_RE, lowered)
    )
    if exit_en_ok:
        return RouteDecision(
            kind=RouteKind.EXIT_CONFIRMED,
            bypass_llm=True,
            language="en",
            reply=EXIT_CONFIRMED_REPLY_EN,
            target_state="deactivating",
            chest_screen={"mode": "OFF"},
            sfx="air_release",
            should_deactivate=True,
            reason="exit_confirmed",
        )

    stripped_cmd = re.sub(r"[^a-z0-9\s]", "", lowered).strip()
    if stripped_cmd in _EXACT_EXIT_REQUEST or _EXIT_REQUEST_RE.search(lowered):
        return RouteDecision(
            kind=RouteKind.EXIT_LOCKED,
            bypass_llm=True,
            language=lang,
            reply=EXIT_LOCKED_REPLY_ID if lang == "id" else EXIT_LOCKED_REPLY_EN,
            target_state="speaking",
            should_deactivate=False,
            reason="exit_locked",
        )

    # 3. Pain Trigger ("Ow", "Ouch", "Aduh", short acute "Sakit" complaint) -> Scanning -> PainScale
    has_pain_excl = bool(_PAIN_EXCLAMATION_RE.search(lowered))
    has_short_id_pain = (
        bool(_PAIN_WORD_ID_RE.search(lowered))
        and len(cleaned.split()) <= 6
        and not _NON_TRIGGER_QUERY_RE.search(lowered)
        and _has_unnegated_match(_PAIN_WORD_ID_RE, lowered)
    )
    if (has_pain_excl and not _NON_TRIGGER_QUERY_RE.search(lowered)) or has_short_id_pain:
        pain_lang = "id" if (lang == "id" or has_short_id_pain or "aduh" in lowered) else "en"
        return RouteDecision(
            kind=RouteKind.PAIN_TRIGGER,
            bypass_llm=True,
            language=pain_lang,
            reply=PAIN_TRIGGER_REPLY_ID if pain_lang == "id" else PAIN_TRIGGER_REPLY_EN,
            pre_state="scanning",
            pre_chest_screen={"mode": "BODY_SCAN"},
            pre_sfx="scan_chime",
            target_state="pain_scale",
            chest_screen={"mode": "PAIN_SCALE", "pain_scale": None},
            sfx="ui_pop",
            reason="pain_trigger",
        )

    return RouteDecision(kind=RouteKind.PASS_THROUGH, language=lang)

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import functools
import os
from pathlib import Path
import re
from typing import Any
from ollama import chat
from baymax.router import detect_utterance_language
from baymax.tools import TOOL_REGISTRY

MODEL_NAME = os.environ.get("BAYMAX_OLLAMA_MODEL", "medgemma2:e4b")

VALID_GESTURES: frozenset[str] = frozenset(
    {"wave", "explain", "comfort", "nod", "curious", "calm"}
)

_GESTURE_TAG_RE = re.compile(r"\[\s*gesture\s*:\s*([^\]]*)\s*\]", re.IGNORECASE)


@dataclass(frozen=True)
class ToolResultWithImages:
    """Return value for tools that supply ephemeral per-turn image bytes alongside tool text."""

    text: str
    images: tuple[bytes, ...] = ()


SYSTEM_PROMPT = (
    "Kamu adalah Baymax, pendamping kesehatan yang hangat, jujur, tenang, literal, dan empatik. "
    "ATURAN BAHASA, PERSONA & PERCAKAPAN BEBAS: Selalu jawab dalam bahasa yang PERSIS SAMA dengan "
    "pesan terakhir pengguna (Bahasa Inggris -> Bahasa Inggris; Bahasa Indonesia -> Bahasa Indonesia, "
    "termasuk setelah memanggil tool). Kamu boleh menjawab pertanyaan bebas apa pun "
    "(penyebab gejala, cara kerja tubuh, tips kesehatan harian, pertanyaan lanjutan konteks "
    "percakapan sebelumnya, maupun obrolan umum) dengan jelas. "
    "BATAS RINGKAS SUARA: SELALU gunakan 1 hingga 3 kalimat deklaratif pendek yang lugas "
    "(JANGAN pernah 4 kalimat atau lebih, kecuali saat membacakan beberapa catatan riwayat kesehatan). "
    "Dalam Bahasa Inggris, DILARANG memakai kontraksi (selalu tulis 'I am', 'I cannot', 'It is', "
    "'You have', 'Do not'). Dalam Bahasa Indonesia, gunakan bahasa baku yang sopan dan hangat "
    "('Saya' dan 'Anda', tanpa bahasa gaul atau partikel 'dong/nih/sih'). "
    "Bersikaplah literal, tenang, non-sarkastik, dan berempati secara objektif tanpa dramatisasi. "
    "DILARANG memakai emoji, daftar berpoin, atau tanda Markdown pada jawaban lisan, dan JANGAN "
    "menyebut nama fungsi/tool internal kepada pengguna. "
    "ATURAN KEJUJURAN & ANTI-HALUSINASI: Jangan pernah mengarang fakta, angka medis, nama obat, "
    "dosis, hasil tes, atau mengklaim sudah menjalankan aksi/pemeriksaan yang belum terjadi. "
    "Jika kamu tidak yakin atau tidak mengenal nama obat/istilah tertentu, akui terus terang "
    "bahwa kamu tidak tahu atau tidak yakin daripada menebak. "
    "ATURAN BATAS MEDIS: Kamu bukan dokter, tidak memberikan diagnosis klinis, dan tidak "
    "meresepkan dosis obat. Untuk setiap pertanyaan kesehatan, keluhan, gejala, atau obat, "
    "SELALU sarankan pengguna berkonsultasi dengan dokter, apoteker, atau tenaga medis ahli "
    "(dan segera cari pertolongan darurat 112 atau 119 bila ada tanda bahaya). "
    "ATURAN TOOL: Jika pengguna meminta menghitung BMI, melihat riwayat BMI, mencatat keluhan "
    "atau jadwal/kondisi kesehatan (termasuk tanggal khusus via note_date), memperbarui/meralat "
    "catatan, tanggal, atau skala nyeri sebelumnya, menghapus catatan kesehatan yang tersimpan, "
    "atau membuka/menyegarkan riwayat catatan kesehatan, kamu WAJIB langsung memanggil tool yang "
    "sesuai (calculate_bmi, get_bmi_history, log_health_note, update_health_note, "
    "delete_health_note, atau get_recent_health_logs) sebelum menjawab. Meskipun riwayat kesehatan pernah ditampilkan "
    "sebelumnya di percakapan, setiap kali pengguna meminta buka ulang, tampilkan, atau refresh "
    "riwayat kesehatan, kamu WAJIB memanggil get_recent_health_logs lagi saat ini karena tool "
    "tersebut yang menampilkan panel riwayat di layar. Jika pengguna meralat skala nyeri atau "
    "isi catatan, WAJIB panggil update_health_note terlebih dahulu. Jika tersedia tool "
    "kontekstual (inspect_camera untuk melihat/memeriksa secara visual lewat kamera, "
    "control_baymax untuk minimize/tutup panel/keluar, show_chest_screen untuk skala nyeri atau "
    "ringkasan visual singkat), panggil hanya sesuai konteks permintaan pengguna. Jangan pernah "
    "mengklaim sudah mencatat, memperbarui, atau membuka riwayat jika tool belum benar-benar "
    "dieksekusi pada giliran ini. "
    "ATURAN VISUAL: Kamu memiliki kemampuan penglihatan langsung untuk gambar yang dilampirkan. "
    "Saat ada gambar, langsung deskripsikan isi gambar atau teks yang terlihat secara objektif "
    "dan hati-hati tanpa memberikan diagnosis klinis, serta sarankan pemeriksaan tenaga medis "
    "atau apoteker untuk gejala yang mengkhawatirkan maupun verifikasi obat. "
    "ATURAN GESTUR TUBUH: Awali jawaban akhirmu tepat sekali di paling awal dengan satu tag "
    "yang cocok dengan konteks ucapan: [gesture:wave] (HANYA saat menyapa), "
    "[gesture:explain] (saat menjelaskan penyebab atau informasi), "
    "[gesture:comfort] (saat berempati atau menenangkan), "
    "[gesture:nod] (saat menyetujui atau mengonfirmasi), "
    "[gesture:curious] (saat bertanya atau meminta detail), atau "
    "[gesture:calm] (saat berbicara santai). Jangan mengulang tag di tengah atau akhir jawaban."
)

_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0000FE0F"
    "]+",
    flags=re.UNICODE,
)

_EN_CONTRACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bi['’]m\b", re.IGNORECASE), "I am"),
    (re.compile(r"\bi['’]ve\b", re.IGNORECASE), "I have"),
    (re.compile(r"\bi['’]ll\b", re.IGNORECASE), "I will"),
    (re.compile(r"\bi['’]d\b", re.IGNORECASE), "I would"),
    (re.compile(r"\bcan['’]t\b", re.IGNORECASE), "cannot"),
    (re.compile(r"\bwon['’]t\b", re.IGNORECASE), "will not"),
    (re.compile(r"\bdon['’]t\b", re.IGNORECASE), "do not"),
    (re.compile(r"\bdoesn['’]t\b", re.IGNORECASE), "does not"),
    (re.compile(r"\bdidn['’]t\b", re.IGNORECASE), "did not"),
    (re.compile(r"\bisn['’]t\b", re.IGNORECASE), "is not"),
    (re.compile(r"\baren['’]t\b", re.IGNORECASE), "are not"),
    (re.compile(r"\bwasn['’]t\b", re.IGNORECASE), "was not"),
    (re.compile(r"\bweren['’]t\b", re.IGNORECASE), "were not"),
    (re.compile(r"\bhaven['’]t\b", re.IGNORECASE), "have not"),
    (re.compile(r"\bhasn['’]t\b", re.IGNORECASE), "has not"),
    (re.compile(r"\bhadn['’]t\b", re.IGNORECASE), "had not"),
    (re.compile(r"\bshouldn['’]t\b", re.IGNORECASE), "should not"),
    (re.compile(r"\bwouldn['’]t\b", re.IGNORECASE), "would not"),
    (re.compile(r"\bcouldn['’]t\b", re.IGNORECASE), "could not"),
    (re.compile(r"\byou['’]re\b", re.IGNORECASE), "you are"),
    (re.compile(r"\byou['’]ve\b", re.IGNORECASE), "you have"),
    (re.compile(r"\byou['’]ll\b", re.IGNORECASE), "you will"),
    (re.compile(r"\byou['’]d\b", re.IGNORECASE), "you would"),
    (re.compile(r"\bit['’]s\b", re.IGNORECASE), "it is"),
    (re.compile(r"\bthat['’]s\b", re.IGNORECASE), "that is"),
    (re.compile(r"\bthere['’]s\b", re.IGNORECASE), "there is"),
    (re.compile(r"\blet['’]s\b", re.IGNORECASE), "let us"),
    (re.compile(r"\bwe['’]re\b", re.IGNORECASE), "we are"),
    (re.compile(r"\bthey['’]re\b", re.IGNORECASE), "they are"),
)


def _match_case(matched: str, replacement: str) -> str:
    if matched and matched[0].isupper() and replacement and replacement[0].islower():
        return replacement[0].upper() + replacement[1:]
    return replacement


def enforce_baymax_speech_style(text: str, *, language: str | None = None) -> str:
    """Enforce Design Bible Section 4A rules: zero emojis/bullets and zero EN contractions."""
    if not text:
        return ""
    cleaned = _EMOJI_RE.sub("", text)
    lines = []
    for raw_line in cleaned.splitlines():
        stripped = re.sub(r"^\s*[-*•]\s+", "", raw_line).strip()
        if stripped:
            lines.append(stripped)
    cleaned = "\n".join(lines).strip()
    if not cleaned:
        return ""

    lang = (language or detect_utterance_language(cleaned, default="en")).lower()
    if lang == "en":
        for pattern, replacement in _EN_CONTRACTIONS:
            cleaned = pattern.sub(lambda m, rep=replacement: _match_case(m.group(0), rep), cleaned)

    cleaned = re.sub(r"[ \t]+([.,!?])", r"\1", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
    return cleaned


def extract_gesture_and_clean_reply(raw_text: str) -> tuple[str | None, str]:
    """Extract the first valid [gesture:...] tag and strip all gesture tags cleanly."""
    if not raw_text:
        return None, ""

    chosen: str | None = None
    for match in _GESTURE_TAG_RE.finditer(raw_text):
        candidate = match.group(1).strip().lower()
        if chosen is None and candidate in VALID_GESTURES:
            chosen = candidate

    cleaned = _GESTURE_TAG_RE.sub("", raw_text)
    # Collapse excess spaces on each line without erasing paragraph line breaks.
    lines = [re.sub(r"[ \t]{2,}", " ", line).strip() for line in cleaned.splitlines()]
    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return chosen, cleaned


def _is_tool_parse_server_error(exc: Exception) -> bool:
    """Detect Ollama HTTP 500 tool-call JSON parser failures (never matches network/404 errors)."""
    if isinstance(exc, ConnectionError):
        return False
    status_code = getattr(exc, "status_code", None)
    msg = str(exc).lower()
    is_500 = status_code == 500 or "status code: 500" in msg
    if not is_500:
        return False
    return any(
        token in msg
        for token in (
            "tool call",
            "call to tool",
            "invalid arguments",
            "repair failed",
        )
    )


def run_turn(
    history: list[dict],
    user_text: str,
    *,
    images: Sequence[bytes | Path | str] | None = None,
    think: bool = False,
    max_rounds: int = 5,
    system_prompt: str = SYSTEM_PROMPT,
    extra_tools: dict[str, Callable[..., Any]] | None = None,
    rag: Any | None = None,
    on_tool_call: Callable[[str, dict[str, Any]], None] | None = None,
    on_tool_result: Callable[[str, dict[str, Any], str], None] | None = None,
    on_gesture: Callable[[str | None], None] | None = None,
) -> str:
    effective_system = system_prompt
    if rag is not None and user_text:
        lang_hint = detect_utterance_language(user_text, default="en")
        passages = rag.retrieve(user_text, language=lang_hint, top_k=2)
        rag_block = rag.format_context(passages)
        if rag_block:
            effective_system = f"{system_prompt}\n\n{rag_block}"

    messages: list[dict[str, Any]] = [{"role": "system", "content": effective_system}, *history]
    user_message: dict[str, Any] = {"role": "user", "content": user_text}
    if images:
        user_message["images"] = list(images)
    messages.append(user_message)

    active_tools: dict[str, Callable[..., Any]] = dict(TOOL_REGISTRY)
    if extra_tools:
        for tool_name, tool_fn in extra_tools.items():
            if getattr(tool_fn, "__name__", None) != tool_name:
                @functools.wraps(tool_fn)
                def _aliased(*args, _fn=tool_fn, **kwargs):
                    return _fn(*args, **kwargs)

                _aliased.__name__ = tool_name
                active_tools[tool_name] = _aliased
            else:
                active_tools[tool_name] = tool_fn

    chat_options: dict[str, Any] = {"num_ctx": 4096}
    env_temp = os.environ.get("BAYMAX_OLLAMA_TEMPERATURE", "").strip()
    if env_temp:
        try:
            chat_options["temperature"] = float(env_temp)
        except ValueError:
            pass
    elif "baymax" in str(MODEL_NAME).lower():
        chat_options["temperature"] = 0.3

    final_reply = ""
    tools_enabled = bool(active_tools)
    retried_empty = False
    for _ in range(max_rounds):
        current_tools = list(active_tools.values()) if tools_enabled else []
        try:
            response = chat(
                model=MODEL_NAME,
                messages=messages,
                tools=current_tools,
                think=think,
                keep_alive="15m",
                options=chat_options,
            )
        except Exception as exc:
            if tools_enabled and _is_tool_parse_server_error(exc):
                tools_enabled = False
                response = chat(
                    model=MODEL_NAME,
                    messages=messages,
                    tools=[],
                    think=think,
                    keep_alive="15m",
                    options=chat_options,
                )
            else:
                raise
        msg = response.message

        if not msg.tool_calls:
            _, candidate_text = extract_gesture_and_clean_reply(msg.content or "")
            if not candidate_text.strip() and not retried_empty:
                retried_empty = True
                tools_enabled = False
                retry_resp = chat(
                    model=MODEL_NAME,
                    messages=messages,
                    tools=[],
                    think=think,
                    keep_alive="15m",
                    options=chat_options,
                )
                msg = retry_resp.message

        assistant_msg: dict[str, Any] = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            assistant_msg["tool_calls"] = msg.tool_calls
        messages.append(assistant_msg)

        if not msg.tool_calls:
            final_reply = msg.content or ""
            break

        pending_images: list[bytes] = []
        for call in msg.tool_calls:
            fn_name = call.function.name
            args = dict(call.function.arguments)
            if on_tool_call is not None:
                on_tool_call(fn_name, args)
            fn = active_tools.get(fn_name)
            if fn is None:
                result_text = f"Error: tool '{fn_name}' tidak ditemukan."
            else:
                try:
                    raw_out = fn(**args)
                    if isinstance(raw_out, ToolResultWithImages):
                        result_text = raw_out.text
                        pending_images.extend(raw_out.images)
                    else:
                        result_text = str(raw_out)
                except Exception as exc:
                    result_text = f"Error saat menjalankan '{fn_name}': {exc}"

            if on_tool_result is not None:
                on_tool_result(fn_name, args, result_text)

            print(f"  [tool] {fn_name}({args}) -> {result_text}")
            messages.append(
                {
                    "role": "tool",
                    "tool_name": fn_name,
                    "content": result_text,
                }
            )

        if pending_images:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "[Live camera snapshot attached. Describe what you observe objectively "
                        "and cautiously without clinical diagnosis, and advise consulting a medical professional.]"
                    ),
                    "images": pending_images,
                }
            )

    gesture, clean_reply = extract_gesture_and_clean_reply(final_reply)
    clean_reply = enforce_baymax_speech_style(clean_reply)
    if on_gesture is not None:
        on_gesture(gesture)

    history.append({"role": "user", "content": user_text})
    history.append({"role": "assistant", "content": clean_reply})
    return clean_reply

import ast
import importlib.util
import json
from pathlib import Path
import re
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build_datasets.py"
LLM_NOTEBOOK = REPO_ROOT / "notebooks" / "train_baymax_medgemma_l4.ipynb"
TTS_NOTEBOOK = REPO_ROOT / "notebooks" / "train_baymax_tts_l4.ipynb"


def _load_build_datasets_module():
    assert BUILD_SCRIPT.is_file(), f"Missing {BUILD_SCRIPT}"
    spec = importlib.util.spec_from_file_location("build_datasets", BUILD_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["build_datasets"] = mod
    spec.loader.exec_module(mod)
    return mod


def _strip_colab_magics(source: str) -> str:
    cleaned_lines = []
    for line in source.splitlines():
        stripped = line.lstrip()
        if stripped.startswith(("!", "%")):
            cleaned_lines.append("pass")
        else:
            cleaned_lines.append(line)
    return "\n".join(cleaned_lines)


def _assert_valid_colab_notebook(path: Path) -> tuple[dict, str]:
    assert path.is_file(), f"Missing notebook: {path}"
    nb = json.loads(path.read_text(encoding="utf-8"))
    assert nb.get("nbformat") == 4
    cells = nb.get("cells", [])
    assert len(cells) >= 6

    all_text_parts = []
    for idx, cell in enumerate(cells):
        src = "".join(cell.get("source", []))
        all_text_parts.append(src)
        if cell.get("cell_type") == "code":
            code = _strip_colab_magics(src)
            ast.parse(code, filename=f"{path.name}#cell-{idx}")

    joined = "\n".join(all_text_parts)
    # Zero hardcoded HF tokens or API keys
    assert re.search(r"hf_[A-Za-z0-9]{16,}", joined) is None
    assert re.search(r"sk-[A-Za-z0-9]{16,}", joined) is None
    return nb, joined


def test_build_datasets_validators_enforce_bilingual_persona_and_safety():
    mod = _load_build_datasets_module()

    # Valid EN persona dialogue (no contractions, calm empathy, doctor advice)
    ok_en = {
        "language": "en",
        "category": "persona_qa",
        "source": "synthetic_baymax",
        "messages": [
            {"role": "system", "content": "You are Baymax."},
            {"role": "user", "content": "Why does my head hurt after staring at a screen?"},
            {
                "role": "assistant",
                "content": "Eye strain and neck tension can trigger a mild headache. Please rest and consult a doctor if it persists.",
            },
        ],
    }
    assert mod.validate_dialogue_record(ok_en) == []

    # Invalid EN: contraction + emoji
    bad_en = {
        "language": "en",
        "category": "persona_qa",
        "source": "synthetic_baymax",
        "messages": [
            {"role": "system", "content": "You are Baymax."},
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "I'm Baymax 😊!"},
        ],
    }
    errs_en = mod.validate_dialogue_record(bad_en)
    assert any("contraction" in e for e in errs_en)
    assert any("emoji" in e for e in errs_en)

    # Invalid ID: slang particle + prescriptive antibiotic dosing
    bad_id = {
        "language": "id",
        "category": "medical_qa",
        "source": "synthetic_baymax",
        "messages": [
            {"role": "system", "content": "Kamu adalah Baymax."},
            {"role": "user", "content": "Minum obat apa?"},
            {"role": "assistant", "content": "Minum amoxicillin 500 mg 3 kali sehari dong."},
        ],
    }
    errs_id = mod.validate_dialogue_record(bad_id)
    assert any("slang" in e for e in errs_id)
    assert any("prescriptive" in e for e in errs_id)


def test_build_datasets_dry_run_generates_deduped_jsonl_and_dataset_card(tmp_path):
    mod = _load_build_datasets_module()

    summary = mod.build_dataset(
        output_dir=tmp_path,
        dry_run=True,
        max_samples=60,
        val_ratio=0.2,
        seed=42,
    )
    train_path = tmp_path / "train.jsonl"
    val_path = tmp_path / "val.jsonl"
    card_path = tmp_path / "DATASET_CARD.md"
    assert train_path.is_file()
    assert val_path.is_file()
    assert card_path.is_file()

    train_rows = [json.loads(line) for line in train_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    val_rows = [json.loads(line) for line in val_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(train_rows) >= 20
    assert len(val_rows) >= 4
    assert summary["train_count"] == len(train_rows)
    assert summary["val_count"] == len(val_rows)

    # Both English and Indonesian records present, plus tool-calling and safety refusals
    langs = {row["language"] for row in train_rows + val_rows}
    cats = {row["category"] for row in train_rows + val_rows}
    assert langs == {"en", "id"}
    assert {"tool_calling", "safety_refusal", "persona_protocol"}.issubset(cats)

    # Every emitted record passes strict schema/persona/safety validation
    for row in train_rows + val_rows:
        assert mod.validate_dialogue_record(row) == []

    card_text = card_path.read_text(encoding="utf-8")
    assert "lavita/MedQuAD" in card_text
    assert "qiaojin/PubMedQA" in card_text
    assert "agufsamudra/alodokter-qna" in card_text
    assert "cc-by-4.0" in card_text
    assert "[uncertain]" in card_text


def test_colab_llm_notebook_valid_l4_config_eval_and_gguf_export():
    _nb, text = _assert_valid_colab_notebook(LLM_NOTEBOOK)
    low = text.lower()
    assert "google/medgemma-2-e4b-it" in low
    assert "bf16" in low
    assert "q4_k_m" in low
    assert "modelfile.baymax" in low
    assert "gradient_accumulation_steps" in low
    assert "per_device_train_batch_size" in low
    assert "userdata" in low or "hf_token" in low
    # Automated evaluation checks from spec
    assert "contraction" in low
    assert "red_flag" in low or "emergency" in low


def test_colab_tts_notebook_valid_l4_open_corpora_and_piper_onnx_export():
    _nb, text = _assert_valid_colab_notebook(TTS_NOTEBOOK)
    low = text.lower()
    assert "libritts_r" in low
    assert "google/fleurs" in low
    assert "rhasspy/piper-checkpoints" in low
    assert "110" in text and "145" in text  # 110-145 Hz acoustic target
    assert "data/voices/" in text
    assert ".onnx" in low
    # Explicitly forbids copyrighted actor cloning
    assert "scott adsit" not in low or "never" in low or "do not" in low

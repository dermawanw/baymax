import json
from baymax.rag import MedicalRAG, RAGPassage


def test_rag_retrieves_grounded_en_and_id_medical_references():
    rag = MedicalRAG()

    en_hits = rag.retrieve("What causes a tension headache and how can I rest safely?", language="en", top_k=2)
    assert len(en_hits) >= 1
    assert isinstance(en_hits[0], RAGPassage)
    assert en_hits[0].language == "en"
    assert en_hits[0].source
    assert en_hits[0].url.startswith("https://")
    assert en_hits[0].license
    assert "headache" in (en_hits[0].title + " " + en_hits[0].summary).lower()

    id_hits = rag.retrieve("Apa penyebab sakit kepala karena kurang tidur dan dehidrasi?", language="id", top_k=2)
    assert len(id_hits) >= 1
    assert id_hits[0].language == "id"
    assert id_hits[0].source
    assert id_hits[0].url.startswith("https://")

    bmi_hits = rag.retrieve("Bagaimana cara memahami kategori BMI normal atau overweight?", language="id", top_k=2)
    assert len(bmi_hits) >= 1
    assert "bmi" in (bmi_hits[0].title + " " + bmi_hits[0].summary).lower()


def test_rag_abstains_on_unrelated_queries_and_formats_attributed_context():
    rag = MedicalRAG()

    # Completely unrelated everyday topic must NOT inject spurious medical passages
    unrelated = rag.retrieve("What is the weather like on Mars tomorrow?", language="en")
    assert unrelated == []

    hits = rag.retrieve("fever self care hydration when to see a doctor", language="en", top_k=2)
    assert len(hits) >= 1
    block = rag.format_context(hits)
    assert hits[0].source in block
    assert hits[0].title in block
    assert "do not diagnose" in block.lower() or "educational" in block.lower()


def test_rag_loads_optional_extra_corpus_directory(tmp_path):
    custom_doc = [
        {
            "id": "custom-stretch-id",
            "language": "id",
            "topic": "neck_stretch",
            "title": "Peregangan Leher Ringan di Meja Kerja",
            "source": "Panduan Ergonomi Lokal",
            "url": "https://www.who.int/news-room/fact-sheets/detail/physical-activity",
            "license": "CC BY-NC-SA 3.0 IGO",
            "keywords": ["leher kaku", "peregangan leher", "ergonomi meja"],
            "summary": "Istirahatkan leher setiap 30 menit dengan gerakan memutar bahu perlahan. Hentikan bila muncul nyeri tajam dan konsultasikan ke tenaga medis.",
        }
    ]
    (tmp_path / "extra.json").write_text(json.dumps(custom_doc, ensure_ascii=False), encoding="utf-8")

    rag = MedicalRAG(extra_corpus_dir=tmp_path)
    hits = rag.retrieve("Bagaimana peregangan leher kaku di meja kerja?", language="id", top_k=1)
    assert len(hits) == 1
    assert hits[0].id == "custom-stretch-id"

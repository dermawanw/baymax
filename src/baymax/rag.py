from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re

DEFAULT_CORPUS_FILE = Path(__file__).resolve().parent / "knowledge" / "medical_guidelines.json"
DEFAULT_EXTRA_CORPUS_DIR = Path("data/rag_corpus")

_WORD_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    {
        "am",
        "an",
        "as",
        "at",
        "be",
        "by",
        "do",
        "he",
        "if",
        "in",
        "is",
        "it",
        "me",
        "my",
        "no",
        "of",
        "on",
        "or",
        "so",
        "to",
        "up",
        "us",
        "we",
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "what",
        "how",
        "why",
        "can",
        "are",
        "you",
        "your",
        "from",
        "about",
        "have",
        "has",
        "will",
        "should",
        "could",
        "when",
        "where",
        "who",
        "does",
        "did",
        "like",
        "dan",
        "yang",
        "untuk",
        "dengan",
        "dari",
        "pada",
        "dalam",
        "apa",
        "bagaimana",
        "kenapa",
        "mengapa",
        "saya",
        "anda",
        "bisa",
        "dapat",
        "cara",
        "adalah",
        "atau",
        "jika",
        "bila",
        "kalau",
        "saat",
        "ini",
        "itu",
        "ada",
        "ke",
        "di",
        "ya",
        "tidak",
    }
)


@dataclass(frozen=True)
class RAGPassage:
    id: str
    language: str
    topic: str
    title: str
    source: str
    url: str
    license: str
    summary: str
    score: float = 0.0


def _tokenize(text: str) -> list[str]:
    tokens = _WORD_RE.findall((text or "").lower())
    return [tok for tok in tokens if len(tok) >= 2 and tok not in _STOPWORDS]


class MedicalRAG:
    """Lightweight offline BM25 Medical RAG grounded in curated open-licensed references."""

    def __init__(
        self,
        *,
        corpus_file: Path = DEFAULT_CORPUS_FILE,
        extra_corpus_dir: Path | None = DEFAULT_EXTRA_CORPUS_DIR,
    ) -> None:
        self._docs: list[dict] = []
        self._doc_tokens: list[list[str]] = []
        self._keyword_sets: list[set[str]] = []
        self._df: dict[str, int] = {}
        self._avgdl: float = 1.0

        self._load_file(Path(corpus_file))
        if extra_corpus_dir is not None:
            extra_dir = Path(extra_corpus_dir)
            if extra_dir.is_dir():
                for json_file in sorted(extra_dir.glob("*.json")):
                    self._load_file(json_file)
        self._build_index()

    def _load_file(self, path: Path) -> None:
        if not path.is_file():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(raw, list):
            return
        for item in raw:
            if not isinstance(item, dict):
                continue
            if not item.get("id") or not item.get("summary") or not item.get("source"):
                continue
            self._docs.append(item)

    def _build_index(self) -> None:
        self._doc_tokens = []
        self._keyword_sets = []
        self._df = {}
        total_len = 0

        for doc in self._docs:
            kw_list = doc.get("keywords") or []
            kw_text = " ".join(str(k) for k in kw_list)
            combined = f"{doc.get('title', '')} {kw_text} {kw_text} {doc.get('summary', '')}"
            tokens = _tokenize(combined)
            self._doc_tokens.append(tokens)
            self._keyword_sets.append(set(_tokenize(f"{doc.get('title', '')} {kw_text}")))
            total_len += len(tokens)
            for uniq in set(tokens):
                self._df[uniq] = self._df.get(uniq, 0) + 1

        self._avgdl = max(1.0, total_len / max(1, len(self._docs)))

    @property
    def document_count(self) -> int:
        return len(self._docs)

    def retrieve(
        self,
        query: str,
        *,
        language: str | None = None,
        top_k: int = 2,
        min_score: float = 1.2,
    ) -> list[RAGPassage]:
        """Return top-k grounded passages passing strict BM25 relevance threshold."""
        q_tokens = _tokenize(query)
        if not q_tokens or not self._docs:
            return []

        n_docs = len(self._docs)
        k1 = 1.4
        b = 0.75
        q_unique = set(q_tokens)
        scored: list[tuple[float, dict]] = []

        for idx, doc in enumerate(self._docs):
            doc_toks = self._doc_tokens[idx]
            if not doc_toks:
                continue
            dl = len(doc_toks)
            tf_map: dict[str, int] = {}
            for tok in doc_toks:
                tf_map[tok] = tf_map.get(tok, 0) + 1

            score = 0.0
            matched_terms = 0
            for q_tok in q_unique:
                tf = tf_map.get(q_tok, 0)
                if tf <= 0:
                    continue
                matched_terms += 1
                df = self._df.get(q_tok, 0)
                idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
                denom = tf + k1 * (1.0 - b + b * dl / self._avgdl)
                score += idf * ((tf * (k1 + 1.0)) / max(1e-6, denom))

            if matched_terms == 0:
                continue

            # Require direct topic/keyword grounding or multi-term overlap to prevent spurious RAG hits.
            kw_overlap = len(q_unique & self._keyword_sets[idx])
            if kw_overlap == 0 and matched_terms < 2:
                continue
            score += 0.65 * kw_overlap
            if language and str(doc.get("language", "")).lower() == language.lower():
                score *= 1.35

            if score >= min_score:
                scored.append((score, doc))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        results: list[RAGPassage] = []
        for score, doc in scored[: max(1, int(top_k))]:
            results.append(
                RAGPassage(
                    id=str(doc["id"]),
                    language=str(doc.get("language", "en")),
                    topic=str(doc.get("topic", "")),
                    title=str(doc.get("title", "")),
                    source=str(doc["source"]),
                    url=str(doc.get("url", "")),
                    license=str(doc.get("license", "")),
                    summary=str(doc["summary"]),
                    score=round(score, 3),
                )
            )
        return results

    def format_context(self, passages: Sequence[RAGPassage]) -> str:
        """Format retrieved passages into a strict source-grounded system note."""
        if not passages:
            return ""
        lines = [
            "GROUNDED EDUCATIONAL MEDICAL REFERENCES (use strictly as factual background; "
            "do not diagnose, do not prescribe doses, and always recommend consulting a medical professional):"
        ]
        for item in passages:
            lines.append(
                f"- [{item.title}] (Source: {item.source}; URL: {item.url}): {item.summary}"
            )
        return "\n".join(lines)

"""Modular Lexical RAG over Markdown troubleshooting runbooks using BM25."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_SECTION_SPLIT_RE = re.compile(r"(?=^##\s+)", re.MULTILINE)


@dataclass(frozen=True)
class SOPChunk:
    """A single troubleshooting SOP section parsed from a Markdown file."""

    source_file: str
    title: str
    content: str
    tokens: tuple[str, ...]


def tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric tokenization suitable for error logs and CLI commands."""
    return _TOKEN_RE.findall(text.lower())


class LexicalRAG:
    """Lightweight BM25 retriever over Markdown files in config/knowledge_base/."""

    def __init__(self, knowledge_base_dir: str | Path, k1: float = 1.5, b: float = 0.75) -> None:
        self.kb_dir = Path(knowledge_base_dir)
        self.k1 = k1
        self.b = b
        self.chunks: list[SOPChunk] = []
        self._doc_freqs: Counter[str] = Counter()
        self._avg_doc_len: float = 0.0
        self.load_index()

    def load_index(self) -> None:
        """Scan and index all *.md files in the knowledge base directory."""
        self.chunks.clear()
        self._doc_freqs.clear()

        if not self.kb_dir.exists():
            return

        for md_path in sorted(self.kb_dir.glob("*.md")):
            if md_path.name.lower() == "readme.md":
                continue
            try:
                raw = md_path.read_text(encoding="utf-8")
            except OSError:
                continue

            sections = _SECTION_SPLIT_RE.split(raw)
            for section in sections:
                stripped = section.strip()
                if not stripped.startswith("## "):
                    continue
                first_line = stripped.splitlines()[0].lstrip("#").strip()
                tokens = tuple(tokenize(stripped))
                if not tokens:
                    continue
                self.chunks.append(
                    SOPChunk(
                        source_file=md_path.name,
                        title=first_line,
                        content=stripped,
                        tokens=tokens,
                    )
                )
                for unique_tok in set(tokens):
                    self._doc_freqs[unique_tok] += 1

        if self.chunks:
            self._avg_doc_len = sum(len(c.tokens) for c in self.chunks) / len(self.chunks)
        else:
            self._avg_doc_len = 0.0

    def _bm25_score(self, query_tokens: list[str], chunk: SOPChunk) -> float:
        if not self.chunks or not query_tokens:
            return 0.0

        n_docs = len(self.chunks)
        doc_len = len(chunk.tokens)
        tf_map = Counter(chunk.tokens)
        score = 0.0

        for term in query_tokens:
            df = self._doc_freqs.get(term, 0)
            if df == 0:
                continue
            idf = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)
            tf = tf_map.get(term, 0)
            if tf == 0:
                continue
            denom = tf + self.k1 * (1.0 - self.b + self.b * (doc_len / max(self._avg_doc_len, 1.0)))
            score += idf * ((tf * (self.k1 + 1.0)) / denom)

        return score

    def retrieve(
        self,
        query_text: str,
        top_k: int = 2,
        max_tokens: int = 200,
    ) -> list[SOPChunk]:
        """Return top_k most relevant SOP chunks bounded to max_tokens total."""
        if not self.chunks or not query_text.strip():
            return []

        query_tokens = tokenize(query_text)
        scored: list[tuple[float, SOPChunk]] = []
        for chunk in self.chunks:
            score = self._bm25_score(query_tokens, chunk)
            if score > 0:
                scored.append((score, chunk))

        scored.sort(key=lambda item: item[0], reverse=True)

        selected: list[SOPChunk] = []
        remaining_words = max_tokens

        for _, chunk in scored[:top_k]:
            words = chunk.content.split()
            if remaining_words <= 20:
                break
            if len(words) > remaining_words:
                truncated = " ".join(words[:remaining_words]) + " ..."
                selected.append(
                    SOPChunk(
                        source_file=chunk.source_file,
                        title=chunk.title,
                        content=truncated,
                        tokens=chunk.tokens,
                    )
                )
                remaining_words = 0
            else:
                selected.append(chunk)
                remaining_words -= len(words)

        return selected

    def format_context(self, chunks: list[SOPChunk]) -> str:
        """Format retrieved SOP chunks into a compact string for the LLM prompt."""
        if not chunks:
            return "No matching SOP found in the knowledge base."
        parts = [f"[{c.source_file} :: {c.title}]\n{c.content}" for c in chunks]
        return "\n\n".join(parts)

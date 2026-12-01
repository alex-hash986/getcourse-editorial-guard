"""Разбиение Markdown и локальный поиск в ChromaDB."""

import hashlib
import re
from collections import Counter
from pathlib import Path

import chromadb
import yaml

ROOT = Path(__file__).resolve().parents[1]
INDEX_PATH = ROOT / "app" / "chroma"
COLLECTION = "editorial-sections-v2"
LEGACY_COLLECTION = "editorial-sections-v1"
DEFAULT_MIN_SCORE = 0.17
MAX_CHUNK = 3000
HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
WORD = re.compile(r"\b[^\W_]{3,}\b")
STOP_WORDS = set(
    "getcourse как для при что это или если где когда кто чем чего какой какая "
    "какие можно нужно после перед есть текст статье статьи проверка проверить".split()
)


def _sections(markdown, title):
    headings, lines = [(0, title)], []
    fence = ""
    for line in markdown.splitlines():
        marker = FENCE.match(line)
        if marker:
            run, rest = marker.groups()
            if not fence:
                fence = run
            elif run.startswith(fence) and not rest.strip():
                fence = ""
            lines.append(line)
            continue
        heading = HEADING.match(line) if not fence else None
        if heading:
            yield headings, "\n".join(lines).strip()
            hashes, name = heading.groups()
            level = len(hashes)
            headings = [(depth, name) for depth, name in headings if 0 < depth < level]
            headings.append((level, re.sub(r"\s+#+$", "", name)))
            lines = []
        else:
            lines.append(line)
    yield headings, "\n".join(lines).strip()


def _pieces(body):
    while len(body) > MAX_CHUNK:
        cut = body.rfind("\n", 0, MAX_CHUNK + 1)
        if cut < MAX_CHUNK // 2:
            cut = body.rfind(" ", 0, MAX_CHUNK + 1)
        if cut < MAX_CHUNK // 2:
            cut = MAX_CHUNK
        yield body[:cut].rstrip()
        body = body[cut:].lstrip()
    if body:
        yield body


def _chunks(path):
    markdown = path.read_text(encoding="utf-8-sig")
    fields = {}
    if markdown.startswith("---\n"):
        header, markdown = markdown[4:].split("\n---\n", 1)
        fields = yaml.safe_load(header) or {}
        if not isinstance(fields, dict):
            raise ValueError(f"Некорректные метаданные в {path.name}")
    for headings, body in _sections(markdown, path.stem):
        topic = headings[0][1]
        section = headings[-1][1]
        metadata = {
            "file": f"kb/{path.name}",
            "source": str(fields.get("source") or f"kb/{path.name}"),
            "section": section,
            "topic": topic,
            "category": str(fields.get("category") or "uncategorized"),
            "updated": str(fields.get("updated") or ""),
        }
        for piece in _pieces(body):
            yield metadata, piece, " ".join(name for _, name in headings)


def _vector(text, *, include_bigrams=True):
    """Лексический вектор по словам, парам слов и триграммам."""
    features = Counter()
    for words in (WORD.findall(line) for line in text.casefold().replace("ё", "е").splitlines()):
        if include_bigrams:
            for left, right in zip(words, words[1:]):
                if left not in STOP_WORDS or right not in STOP_WORDS:
                    features[f"{left} {right}"] += 2
        for word in words:
            if word in STOP_WORDS:
                continue
            features["=" + word] += 2
            padded = "^" + word
            features.update(padded[i:i + 3] for i in range(len(padded) - 2))
    vector = [0.0] * 4096
    for feature, count in features.items():
        hashed = int.from_bytes(hashlib.blake2s(feature.encode(), digest_size=4).digest(), "little")
        sign = 1 if hashed & 4096 else -1
        vector[hashed % len(vector)] += sign * count ** 0.5
    return vector


class KnowledgeIndex:
    def __init__(self, path=INDEX_PATH):
        self.client = chromadb.PersistentClient(path=str(path))

    def rebuild(self, kb_dir=ROOT / "kb"):
        if not kb_dir.is_dir():
            raise ValueError(f"Каталог базы знаний не найден: {kb_dir}")

        chunks = {}
        for path in sorted(kb_dir.glob("*.md")):
            for metadata, body, headings in _chunks(path):
                key = "\n".join((metadata["file"], headings, body))
                chunks[hashlib.sha256(key.encode()).hexdigest()] = (metadata, body, headings)

        collection = self.client.get_or_create_collection(
            COLLECTION, configuration={"hnsw": {"space": "cosine"}}, embedding_function=None
        )
        previous = set(collection.get(include=[])["ids"])
        if chunks:
            collection.upsert(
                ids=list(chunks),
                metadatas=[metadata for metadata, _, _ in chunks.values()],
                documents=[body for _, body, _ in chunks.values()],
                embeddings=[_vector(f"{headings}\n{headings}\n{body}") for _, body, headings in chunks.values()],
            )
        stale = previous - chunks.keys()
        if stale:
            collection.delete(ids=sorted(stale))
        return len(chunks)

    def search(self, query, *, top_k=5, min_score=DEFAULT_MIN_SCORE):
        if not 1 <= top_k <= 10 or not 0 < min_score <= 1:
            raise ValueError("top_k должен быть от 1 до 10, min_score — больше 0 и до 1.")
        include_bigrams = True
        try:
            collection = self.client.get_collection(COLLECTION, embedding_function=None)
        except chromadb.errors.NotFoundError:
            try:
                collection = self.client.get_collection(LEGACY_COLLECTION, embedding_function=None)
            except chromadb.errors.NotFoundError:
                return []
            include_bigrams = False
        count = collection.count()
        vector = _vector(query, include_bigrams=include_bigrams)
        if not count or not any(vector):
            return []
        result = collection.query(
            query_embeddings=[vector],
            n_results=min(top_k, count),
            include=["documents", "metadatas", "distances"],
        )
        hits = []
        for body, metadata, distance in zip(
            result["documents"][0], result["metadatas"][0], result["distances"][0], strict=True
        ):
            score = min(1.0, 1.0 - distance)
            if score >= min_score:
                hits.append({**metadata, "text": body, "score": score})
        return hits

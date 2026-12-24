"""Question -> the k most relevant chunks."""

from dataclasses import dataclass

from app.config import settings
from app.db import connect
from app.embeddings import embed_query, reranker

CANDIDATES = 30  # how many results each search contributes before fusion / reranking
COLUMNS = "path, chunk_index, url, heading, anchors, content"


@dataclass(frozen=True)
class Result:
    path: str
    chunk_index: int
    url: str
    heading: str
    anchors: list[str]
    content: str
    score: float

    @property
    def key(self) -> tuple[str, int]:
        return self.path, self.chunk_index


def vector_search(conn, question: str, limit: int) -> list[Result]:
    vector = str(embed_query(question))
    rows = conn.execute(
        # <=> is pgvector's cosine distance: smaller means closer.
        f"SELECT {COLUMNS}, 1 - (embedding <=> %s::vector) FROM chunks "
        "ORDER BY embedding <=> %s::vector, path, chunk_index LIMIT %s",
        (vector, vector, limit),
    ).fetchall()
    return [Result(*row) for row in rows]


def keyword_search(conn, question: str, limit: int) -> list[Result]:
    # plainto_tsquery requires ALL words (a & b & c), which is too strict for a
    # question, so join them with OR and let ts_rank order the matches.
    rows = conn.execute(
        f"""
        WITH q AS (
            SELECT replace(plainto_tsquery('english', %s)::text, '&', '|')::tsquery AS query
        )
        SELECT {COLUMNS}, ts_rank_cd(tsv, q.query, 1) AS score FROM chunks, q
        WHERE tsv @@ q.query
        ORDER BY score DESC, path, chunk_index LIMIT %s
        """,
        (question, limit),
    ).fetchall()
    return [Result(*row) for row in rows]


def fuse(rankings: list[list[Result]], k: int = 60) -> list[Result]:
    """Reciprocal rank fusion: only positions matter, so the two score scales never mix."""
    scores: dict[tuple[str, int], float] = {}
    items: dict[tuple[str, int], Result] = {}
    for ranking in rankings:
        for rank, result in enumerate(ranking):
            scores[result.key] = scores.get(result.key, 0.0) + 1 / (k + rank + 1)
            items.setdefault(result.key, result)
    return [items[key] for key in sorted(scores, key=lambda key: (-scores[key], key))]


def rerank(question: str, results: list[Result]) -> list[Result]:
    """A cross-encoder reads question and chunk together: more accurate, but slower."""
    pairs = [(question, f"{r.heading}\n\n{r.content}") for r in results]
    scores = reranker().predict(pairs)
    return [r for _, r in sorted(zip(scores, results), key=lambda pair: -pair[0])]


def search(question: str, k: int = 5, hybrid: bool | None = None,
           use_reranker: bool | None = None) -> list[Result]:
    hybrid = settings.hybrid if hybrid is None else hybrid
    use_reranker = settings.rerank if use_reranker is None else use_reranker
    limit = CANDIDATES if hybrid or use_reranker else k

    with connect() as conn:
        results = vector_search(conn, question, limit)
        if hybrid:
            results = fuse([results, keyword_search(conn, question, limit)])[:limit]
    if use_reranker and results:
        results = rerank(question, results)
    return results[:k]

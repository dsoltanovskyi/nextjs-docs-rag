from functools import lru_cache

from sentence_transformers import CrossEncoder, SentenceTransformer

from app.config import settings

# The bge models expect this prefix on questions, but not on documents.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


@lru_cache  # load each model once per process (memoisation)
def embedder() -> SentenceTransformer:
    return SentenceTransformer(settings.embedding_model)


@lru_cache
def reranker() -> CrossEncoder:
    return CrossEncoder(settings.reranker_model)


def count_tokens(text: str) -> int:
    return len(embedder().tokenizer.tokenize(text))


def embed_documents(texts: list[str]) -> list[list[float]]:
    return embedder().encode(texts, normalize_embeddings=True, batch_size=64).tolist()


def embed_query(question: str) -> list[float]:
    return embedder().encode(QUERY_PREFIX + question, normalize_embeddings=True).tolist()

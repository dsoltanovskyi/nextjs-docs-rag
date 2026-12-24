"""Usage (from backend/): python -m app.ingest [--chunk-tokens 450]"""

import argparse
import hashlib
import json

from app.chunking import Chunk, load_chunks
from app.config import ROOT, settings
from app.db import connect
from app.embeddings import count_tokens, embed_documents


def digest(chunk: Chunk) -> str:
    fields = [settings.embedding_model, chunk.url, chunk.heading, chunk.anchors, chunk.content]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def ingest(chunk_tokens: int) -> dict[str, int]:
    chunks = load_chunks(settings.docs_dir, chunk_tokens, count_tokens)
    if not chunks:
        raise SystemExit(f"No docs found in {settings.docs_dir}")  # never wipe the table

    # One transaction: readers see the old data until everything is written.
    with connect() as conn:
        conn.execute((ROOT / "backend/schema.sql").read_text())
        rows = conn.execute("SELECT path, chunk_index, hash FROM chunks").fetchall()
        existing = {(path, index): h for path, index, h in rows}

        changed = [c for c in chunks if existing.get((c.path, c.chunk_index)) != digest(c)]
        vectors = embed_documents([c.text for c in changed]) if changed else []
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO chunks (path, chunk_index, url, heading, anchors, content, hash, embedding)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s::vector)
                ON CONFLICT (path, chunk_index) DO UPDATE SET
                    url = excluded.url, heading = excluded.heading, anchors = excluded.anchors,
                    content = excluded.content, hash = excluded.hash, embedding = excluded.embedding
                """,
                [(c.path, c.chunk_index, c.url, c.heading, c.anchors, c.content, digest(c), str(v))
                 for c, v in zip(changed, vectors)],
            )
            stale = set(existing) - {(c.path, c.chunk_index) for c in chunks}
            cur.executemany("DELETE FROM chunks WHERE path = %s AND chunk_index = %s", list(stale))
        total = conn.execute("SELECT count(*) FROM chunks").fetchone()[0]

    return {"total": total, "written": len(changed), "deleted": len(stale)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--chunk-tokens", type=int, default=settings.chunk_tokens)
    print(ingest(parser.parse_args().chunk_tokens))

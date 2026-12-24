import json
import logging
from contextlib import asynccontextmanager
from dataclasses import asdict

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.answer import answer_events
from app.config import settings
from app.db import connect
from app.embeddings import embedder, reranker
from app.ratelimit import rate_limit
from app.retrieval import search

logger = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app: FastAPI):
    embedder()  # load models at startup so the first question is not slow
    if settings.rerank:
        reranker()
    yield


app = FastAPI(title="Next.js docs RAG", lifespan=lifespan)


class Question(BaseModel):
    """Request body, validated automatically (like zod `.parse`)."""

    question: str = Field(min_length=3, max_length=1000)


# Plain `def`, not `async def`: FastAPI runs it in a thread pool,
# so the blocking database call does not freeze the event loop.
@app.get("/health")
def health():
    try:
        # `with` closes the connection on exit (similar to `using` in TypeScript).
        with connect() as conn:
            row = conn.execute(
                "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
            ).fetchone()
    except psycopg.Error:
        logger.exception("health check: database error")
        raise HTTPException(503, "database unavailable")

    if row is None:
        raise HTTPException(503, "pgvector extension is not installed")
    return {"status": "ok", "pgvector": row[0]}


@app.get("/search", dependencies=[Depends(rate_limit)])
def search_endpoint(q: str = Query(min_length=3, max_length=1000)):
    try:
        return [asdict(result) for result in search(q)]
    except psycopg.Error:
        logger.exception("search failed")
        raise HTTPException(503, "database unavailable")


@app.post("/ask", dependencies=[Depends(rate_limit)])
def ask(body: Question):
    """Server-sent events: one `data: {json}` message per event."""
    stream = (f"data: {json.dumps(event)}\n\n" for event in answer_events(body.question))
    return StreamingResponse(stream, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})

# Next.js docs assistant (RAG)

Ask a question about Next.js, get an answer built only from the official documentation, with links to the sections it used. Docs version: `v16.5.3`.

FastAPI · PostgreSQL + pgvector · sentence-transformers · Claude API · React + TypeScript

```mermaid
flowchart LR
    subgraph Ingestion
        D[docs/*.mdx] --> C[split by headings] --> E[bge-small embeddings] --> DB[(Postgres<br/>pgvector + tsvector)]
    end
    subgraph Question
        UI[React chat] -->|POST /ask| API[FastAPI]
        API --> V[vector search, top 30]
        API --> K[full-text search, top 30]
        V --> F[rank fusion]
        K --> F
        F --> R[cross-encoder rerank, top 5]
        R --> L[Claude with citations]
        L -->|server-sent events| UI
    end
    DB --- V
    DB --- K
```

## Run it

Needs Docker, Python 3.11 and Node 22+.

```bash
cp .env.example .env            # set POSTGRES_PASSWORD and ANTHROPIC_API_KEY
docker compose up -d --wait

git clone --depth 1 --branch v16.5.3 --filter=blob:none --sparse \
  https://github.com/vercel/next.js data/next.js
git -C data/next.js sparse-checkout set docs

cd backend
python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m app.ingest                       # safe to re-run
.venv/bin/uvicorn app.main:app --port 8001
```

In a second terminal:

```bash
cd frontend && npm install && npm run dev
```

Without an API key everything except answer generation works: the chat shows the retrieved sources.

## Evaluation

50 questions in [`evals/questions.jsonl`](evals/questions.jsonl): 40 answerable, each labelled with the doc sections that answer it, and 10 that the docs cannot answer.

```bash
backend/.venv/bin/python evals/run.py --name my-run             # retrieval, free
backend/.venv/bin/python evals/run.py --name my-run --answers   # plus Claude, costs money
```

### Retrieval

recall@5 is the share of the 40 answerable questions with at least one correct section in the top 5. Latency was measured on an Apple M4 Pro with warm models. Raw runs are in [`evals/results`](evals/results).

| Run | Chunk tokens | Hybrid | Rerank | recall@5 | recall@5 (page) | MRR@5 | p50 / p95 ms |
|---|---|---|---|---|---|---|---|
| chunk-450 (baseline) | 450 | – | – | 0.800 | 0.825 | 0.615 | 31 / 38 |
| chunk-250 | 250 | – | – | 0.800 | 0.825 | 0.600 | 38 / 49 |
| chunk-350 | 350 | – | – | 0.825 | 0.850 | 0.637 | 33 / 37 |
| hybrid-350 | 350 | yes | – | 0.850 | 0.850 | 0.668 | 50 / 69 |
| rerank-350 | 350 | – | yes | 0.900 | 0.925 | 0.715 | 125 / 200 |
| **hybrid + rerank (default)** | 350 | yes | yes | **0.925** | **0.950** | **0.724** | 139 / 159 |

What the numbers support:

- Reranking gives the clear gain (+3 questions over chunk-350).
- Chunk size and hybrid search each move one question. On 40 questions that is 2.5 points, which is within noise.

### Answers

**Not measured yet:** no Claude API key was available.

| Metric | Value |
|---|---|
| Faithfulness (LLM judge: every claim supported by the retrieved text) | — |
| Correct refusals on unanswerable questions | — |
| False refusals on answerable questions | — |
| Total latency p50 / p95 | — |
| Cost per question | — |

### Limits of this evaluation

- The questions and labels were written by the same person (with AI help) who built the system, after reading the docs.
- Settings were chosen on the same questions they are reported on. There is no held-out set.
- After the first runs, missing correct sources were added to questions 12 and 13, and all runs were repeated.

## Design notes

- **Chunks** follow headings. Headings inside code fences are ignored, long sections are split on paragraphs, and each chunk carries its heading path.
- **Pages Router stubs.** Many `pages/` files only point to an `app/` page through `source:`. They are expanded, and `<AppOnly>` / `<PagesOnly>` blocks are filtered per router.
- **No duplicates.** The primary key is `(file, chunk number)`. Unchanged chunks are not re-embedded and vanished ones are deleted.
- **Citations** use Claude's `search_result` blocks, so a marker always points to a passage that was actually sent.
- **Exact vector search.** A few thousand rows do not need an approximate index.
- **Rate limit** (20 requests per minute per IP, `RATE_LIMIT_PER_MINUTE`) is in memory, for a single process.

## Known limitations

- Single-turn: follow-up questions do not see the chat history.
- The top 5 can contain the same section twice (two chunks, or App and Pages versions).
- A very long unbroken string can push a chunk past the embedder's 512-token limit, where it is truncated.
- No authentication. Do not expose it publicly with your API key.

## Tests

```bash
cd backend && .venv/bin/pytest
```

The tests replace search and Claude with fakes, so they need no key and spend nothing. They do need a `.env` file.

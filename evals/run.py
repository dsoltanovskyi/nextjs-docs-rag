"""Run from the repository root:
    backend/.venv/bin/python evals/run.py --name baseline [--answers]

Retrieval metrics are free and local. --answers calls Claude (costs money).
"""

import argparse
import json
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "backend"))

from app.answer import REFUSAL, answer_events, cost_usd  # noqa: E402
from app.chunking import SITE  # noqa: E402
from app.config import settings  # noqa: E402
from app.db import connect  # noqa: E402
from app.retrieval import Result, search  # noqa: E402

VERDICT = {
    "type": "object",
    "properties": {"faithful": {"type": "boolean"}, "unsupported": {"type": "string"}},
    "required": ["faithful", "unsupported"],
    "additionalProperties": False,
}


def matches(url: str, anchors: list[str], source: str) -> bool:
    """`page#anchor` matches that section and its subsections, `page` matches the whole page."""
    page, _, anchor = source.partition("#")
    return url.split("#")[0] == f"{SITE}/{page}" and (not anchor or anchor in anchors)


def first_hit(results: list[Result], sources: list[str]) -> int | None:
    """1-based position of the first correct result."""
    return next((rank for rank, r in enumerate(results, 1)
                 if any(matches(r.url, r.anchors, s) for s in sources)), None)


def check_labels(questions: list[dict]) -> None:
    """A typo in an expected source would silently lower recall, so fail loudly."""
    with connect() as conn:
        rows = conn.execute("SELECT url, anchors FROM chunks").fetchall()
    missing = sorted({s for q in questions for s in q["sources"]
                      if not any(matches(url, anchors, s) for url, anchors in rows)})
    if missing:
        raise SystemExit("Expected sources not found in the database:\n  " + "\n  ".join(missing))


def percentile(values: list[float], p: int) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(p / 100 * (len(ordered) - 1)))]


def judge(client, question: str, text: str, results: list[Result]) -> tuple[dict, float]:
    passages = "\n\n".join(f"<passage>\n{r.heading}\n{r.content}\n</passage>" for r in results)
    message = client.messages.create(
        model=settings.claude_model,
        max_tokens=4000,
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": VERDICT}},
        messages=[{"role": "user", "content": (
            f"{passages}\n\n<question>{question}</question>\n<answer>{text}</answer>\n\n"
            "Is every factual claim in the answer supported by the passages? "
            "Set faithful=false if any claim is not, and quote the unsupported claims."
        )}],
    )
    verdict = json.loads(next(b.text for b in message.content if b.type == "text"))
    return verdict, cost_usd(message.usage.input_tokens, message.usage.output_tokens)


def evaluate_answers(questions: list[dict], rows: list[dict]) -> dict:
    import anthropic

    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    judge_cost = 0.0
    for question, row in zip(questions, rows):
        events = list(answer_events(question["question"]))
        errors = [e["message"] for e in events if e["type"] == "error"]
        if errors:
            raise SystemExit(f"Question {question['id']} failed: {errors[0]}")
        done = events[-1]
        text = "".join(e["text"] for e in events if e["type"] == "text")
        row.update(answer=text, refused=text.strip().startswith(REFUSAL),
                   first_token_ms=done["first_token_ms"], total_ms=done["total_ms"],
                   cost_usd=done["cost_usd"])
        if question["sources"] and not row["refused"]:
            verdict, cost = judge(client, question["question"], text, search(question["question"]))
            judge_cost += cost
            row.update(verdict)
        print(f"  {question['id']:>2} {'refused' if row['refused'] else 'answered'}", flush=True)

    answerable = [r for q, r in zip(questions, rows) if q["sources"]]
    unanswerable = [r for q, r in zip(questions, rows) if not q["sources"]]
    judged = [r for r in answerable if "faithful" in r]
    return {
        "faithfulness": round(sum(r["faithful"] for r in judged) / len(judged), 3) if judged else None,
        "correct_refusals": f"{sum(r['refused'] for r in unanswerable)}/{len(unanswerable)}",
        "false_refusals": f"{sum(r['refused'] for r in answerable)}/{len(answerable)}",
        "first_token_ms_p50": statistics.median(r["first_token_ms"] for r in rows),
        "total_ms_p50": statistics.median(r["total_ms"] for r in rows),
        "total_ms_p95": percentile([r["total_ms"] for r in rows], 95),
        "cost_per_question_usd": round(statistics.mean(r["cost_usd"] for r in rows), 6),
        "judge_cost_total_usd": round(judge_cost, 4),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    parser.add_argument("--answers", action="store_true")
    args = parser.parse_args()
    if args.answers and not settings.anthropic_api_key:
        raise SystemExit("--answers needs ANTHROPIC_API_KEY in .env")

    questions = [json.loads(line) for line in (HERE / "questions.jsonl").read_text().splitlines()]
    check_labels(questions)
    search("warm up: load the models before measuring latency")

    rows, latencies, section_hits, page_hits, reciprocal = [], [], [], [], []
    for q in questions:
        started = time.perf_counter()
        results = search(q["question"])
        latencies.append((time.perf_counter() - started) * 1000)
        row = {"id": q["id"], "question": q["question"],
               "top": [r.url.removeprefix(SITE + "/") for r in results]}
        if q["sources"]:
            rank = first_hit(results, q["sources"])
            row["rank"] = rank
            section_hits.append(rank is not None)
            page_hits.append(first_hit(results, [s.split("#")[0] for s in q["sources"]]) is not None)
            reciprocal.append(1 / rank if rank else 0)
        rows.append(row)

    metrics = {
        "recall@5": round(statistics.mean(section_hits), 3),
        "recall@5_page": round(statistics.mean(page_hits), 3),
        "mrr@5": round(statistics.mean(reciprocal), 3),
        "retrieval_ms_p50": round(statistics.median(latencies), 1),
        "retrieval_ms_p95": round(percentile(latencies, 95), 1),
    }
    if args.answers:
        metrics.update(evaluate_answers(questions, rows))

    docs_commit = subprocess.run(["git", "-C", str(settings.docs_dir), "rev-parse", "HEAD"],
                                 capture_output=True, text=True).stdout.strip()
    with connect() as conn:
        chunk_count = conn.execute("SELECT count(*) FROM chunks").fetchone()[0]
    report = {
        "name": args.name,
        "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "config": {"chunk_tokens": settings.chunk_tokens, "chunks": chunk_count,
                   "hybrid": settings.hybrid, "rerank": settings.rerank,
                   "embedding_model": settings.embedding_model, "docs_commit": docs_commit,
                   "claude_model": settings.claude_model if args.answers else None},
        "questions": len(questions),
        "metrics": metrics,
        "rows": rows,
    }
    path = HERE / "results" / f"{args.name}.json"
    path.write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps(metrics, indent=1))
    print("missed:", [r["id"] for r in rows if "rank" in r and r["rank"] is None])


if __name__ == "__main__":
    main()

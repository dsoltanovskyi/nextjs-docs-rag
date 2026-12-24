"""Question -> retrieved chunks -> Claude -> stream of events for the UI and the evals."""

import logging
import time
from collections.abc import Iterator

import anthropic
import psycopg

from app.config import settings
from app.retrieval import Result, search

logger = logging.getLogger("uvicorn.error")

REFUSAL = "I couldn't find this in the Next.js documentation."
SYSTEM = f"""You answer questions about Next.js using only the search results in the user message.
Do not use anything you know from elsewhere.
If the search results do not contain the answer, reply with this sentence first, exactly:
"{REFUSAL}"
You may then say in one sentence what closely related topic they do cover.
If they answer only part of the question, answer that part and say what is missing.
The App Router and the Pages Router differ: say which one your answer applies to.
Be concise. Use Markdown, with code blocks for code."""


def cost_usd(input_tokens: int, output_tokens: int) -> float:
    return (input_tokens * settings.price_input_per_mtok
            + output_tokens * settings.price_output_per_mtok) / 1_000_000


def request_for(question: str, results: list[Result]) -> dict:
    blocks = [{
        "type": "search_result",
        "source": r.url,
        "title": r.heading,
        "content": [{"type": "text", "text": r.content}],
        "citations": {"enabled": True},  # Claude then tells us which result backs each claim
    } for r in results]
    return {
        "model": settings.claude_model,
        "max_tokens": 4000,  # includes thinking tokens
        "system": SYSTEM,
        "output_config": {"effort": settings.claude_effort},
        "messages": [{"role": "user", "content": blocks + [{"type": "text", "text": question}]}],
    }


# A generator, like `function*` in TypeScript: each `yield` is one event.
def answer_events(question: str) -> Iterator[dict]:
    started = time.perf_counter()

    def elapsed_ms() -> int:
        return round((time.perf_counter() - started) * 1000)

    try:
        results = search(question)
    except psycopg.Error:
        logger.exception("search failed")
        yield {"type": "error", "message": "The database is unavailable."}
        return
    retrieval_ms = elapsed_ms()
    yield {"type": "sources", "sources": [
        {"n": i, "url": r.url, "title": r.heading} for i, r in enumerate(results, 1)]}

    if not settings.anthropic_api_key:
        yield {"type": "error", "message":
               "ANTHROPIC_API_KEY is not set, so only the retrieved sources are shown."}
        return

    first_token_ms = None
    cited: set[int] = set()
    try:
        client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
        with client.messages.stream(**request_for(question, results)) as stream:
            for event in stream:
                if event.type == "content_block_delta":
                    if event.delta.type == "text_delta":
                        first_token_ms = first_token_ms or elapsed_ms()
                        yield {"type": "text", "text": event.delta.text}
                    elif event.delta.type == "citations_delta":
                        cited.add(event.delta.citation.search_result_index + 1)
                elif event.type == "content_block_stop":
                    # Emit markers after the sentence they support, not before it.
                    for n in sorted(cited):
                        yield {"type": "citation", "n": n}
                    cited.clear()
            message = stream.get_final_message()
    except anthropic.APIError:
        logger.exception("Claude API error")
        yield {"type": "error", "message": "The language model request failed."}
        return

    if message.stop_reason in ("refusal", "max_tokens"):
        yield {"type": "error", "message": f"The answer is incomplete ({message.stop_reason})."}

    usage = message.usage
    done = {
        "type": "done",
        "retrieval_ms": retrieval_ms,
        "first_token_ms": first_token_ms,
        "total_ms": elapsed_ms(),
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "cost_usd": round(cost_usd(usage.input_tokens, usage.output_tokens), 6),
    }
    logger.info("answered question=%r %s", question[:200],
                {k: v for k, v in done.items() if k != "type"})
    yield done

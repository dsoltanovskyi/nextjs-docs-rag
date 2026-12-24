"""API behaviour with search and Claude replaced by fakes: no database, key or money."""

import json
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from app import answer, ratelimit
from app.config import settings
from app.main import app
from app.retrieval import Result

client = TestClient(app)


class FakeStream:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def __iter__(self):
        citation = NS(type="citations_delta", citation=NS(search_result_index=0))
        text = NS(type="text_delta", text="Use revalidateTag.")
        yield NS(type="content_block_delta", delta=citation)
        yield NS(type="content_block_delta", delta=text)
        yield NS(type="content_block_stop")

    def get_final_message(self):
        return NS(stop_reason="end_turn", usage=NS(input_tokens=1000, output_tokens=100))


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    ratelimit.hits.clear()
    result = Result("a.mdx", 0, "https://nextjs.org/docs/a", "A", [], "text", 1.0)
    monkeypatch.setattr(answer, "search", lambda question: [result])
    monkeypatch.setattr(settings, "anthropic_api_key", "fake")
    monkeypatch.setattr(answer.anthropic, "Anthropic",
                        lambda **_: NS(messages=NS(stream=lambda **_: FakeStream())))


def events(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line]


def ask():
    return client.post("/ask", json={"question": "How do I revalidate?"})


def test_stream_order_citation_after_text_and_cost():
    got = events(ask())
    assert [e["type"] for e in got] == ["sources", "text", "citation", "done"]
    assert got[2]["n"] == 1
    assert got[3]["cost_usd"] == 0.003  # 1000 * $2/M + 100 * $10/M


def test_without_key_returns_sources_and_an_error(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    assert [e["type"] for e in events(ask())] == ["sources", "error"]


def test_search_results_are_sent_with_citations_enabled():
    request = answer.request_for("q?", answer.search("q?"))
    block = request["messages"][0]["content"][0]
    assert block["type"] == "search_result" and block["citations"] == {"enabled": True}


def test_question_is_validated():
    assert client.post("/ask", json={"question": "x" * 1001}).status_code == 422


def test_rate_limit(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_per_minute", 2)
    codes = [ask().status_code for _ in range(3)]
    assert codes == [200, 200, 429]

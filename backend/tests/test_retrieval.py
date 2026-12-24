from app.retrieval import Result, fuse


def result(name: str) -> Result:
    return Result(name, 0, "u", "h", [], "c", 0.0)


def test_fusion_prefers_items_found_by_both_searches():
    vector = [result("a"), result("b")]
    keyword = [result("c"), result("b")]
    assert [r.path for r in fuse([vector, keyword])] == ["b", "a", "c"]

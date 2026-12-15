"""阶段 C 测试：报告级论断-证据校验。"""
from backend.server.evidence_service import evidence_for_report


def test_evidence_for_report_marks_supported_and_unsupported():
    report = {
        "answer": "混合检索用 RRF 融合两路召回结果。Kubernetes 的 Pod 可以自动扩容。",
        "orderedData": [
            {"url": "https://example.com/a", "title": "Doc A",
             "content": "混合检索把 BM25 与向量两路召回结果用 RRF 按名次融合，公式是 1/(k+rank)。"},
        ],
    }
    out = evidence_for_report(report)
    assert out["claim_count"] == 2
    statuses = [c["status"] for c in out["claims"]]
    assert statuses[0] == "supported"
    assert statuses[1] == "unsupported"
    assert out["claims"][0]["evidence"][0]["url"].startswith("https://example.com/")


def test_evidence_without_sources_is_unverifiable():
    out = evidence_for_report({"answer": "这是一个没有任何来源支持的结论，包含足够的信息量。", "orderedData": []})
    assert out["claim_count"] == 1
    assert out["claims"][0]["status"] == "unverifiable"

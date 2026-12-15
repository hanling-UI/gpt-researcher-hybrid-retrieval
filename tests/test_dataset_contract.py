"""阶段 B/E 测试：评测集字段契约与 gold 证据存在性。"""
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "evals" / "datasets" / "queries_v1.json"
REQUIRED_FIELDS = [
    "query_id", "query", "topic", "time_range", "gold_source_ids", "required_facts",
    "acceptable_synonyms", "wrong_conclusions", "annotator", "labeled_at",
    "snapshot", "snapshot_version", "reviewed_by", "reviewed_at", "review_action",
]


def _flat(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def test_dataset_fields_and_gold_evidence_exist():
    data = json.loads(DATASET.read_text(encoding="utf-8"))
    queries = data["queries"]
    assert 30 <= len(queries) <= 50
    for q in queries:
        for f in REQUIRED_FIELDS:
            assert f in q, f"{q.get('query_id')} 缺字段 {f}"
        assert q["required_facts"], q["query_id"]
        snapshot = ROOT / q["snapshot"]
        assert snapshot.exists(), q["snapshot"]
        assert hashlib.sha1(snapshot.read_bytes()).hexdigest()[:16] == q["snapshot_version"]
        pages = json.loads(snapshot.read_text(encoding="utf-8"))["pages"]
        flat_texts = [_flat(pg.get("raw_content") or "") for pg in pages]
        for fact in q["required_facts"]:
            assert any(_flat(fact) in text for text in flat_texts), \
                f"{q['query_id']} 的必需事实不在快照中: {fact}"


def test_env_example_has_placeholders_and_no_secret_values():
    example = ROOT / ".env.example"
    assert example.exists()
    text = example.read_text(encoding="utf-8")
    assert "EVIDENCE_DB_PATH" in text and "REPORT_STORE_PATH" in text
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("OPENAI_API_KEY=") or s.startswith("TAVILY_API_KEY="):
            value = s.split("=", 1)[1].strip()
            assert value == "", "示例文件里不应出现真实 key"
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in gitignore

"""Offline, topic-separated claim replay. Run from the repository root."""
from collections import defaultdict
from contextlib import closing
import json
from pathlib import Path

from gpt_researcher.evidence.claims import _terms, verify_claim
from gpt_researcher.evidence.store import connect, ingest_pages, map_chunks

ROOT = Path(__file__).resolve().parents[1]
HOLDOUT = {"rrf", "zh"}
# Paired controls are kept separate from the snapshot labels.
CONTROLS = [
    ("接口请求延迟下降了3%", "接口请求延迟下降了30%"),
    ("订单接口错误率为0.5%", "订单接口错误率为5%"),
    ("服务平均响应时间为250ms", "服务平均响应时间为350ms"),
    ("系统最多允许重试3次", "系统最多允许重试4次"),
    ("2026年5月发布新版本", "2025年5月发布新版本"),
    ("新接口于2026-10-12启用", "新接口于2026-12-10启用"),
    ("批量任务自6月30日起暂停", "批量任务自7月30日起暂停"),
    ("服务端从2026年起限制请求次数", "服务端从2024年起限制请求次数"),
    ("系统支持批量导出报告", "系统不支持批量导出报告"),
    ("普通用户不允许直接修改权限", "普通用户允许直接修改权限"),
    ("后台服务未开启自动重试", "后台服务开启自动重试"),
    ("客户端可以使用离线模式", "客户端不能使用离线模式"),
]


def samples():
    rows = json.loads((ROOT / "evals/datasets/queries_v1.json").read_text(encoding="utf8"))["queries"]
    groups = defaultdict(list)
    for row in rows:
        groups[row["topic"]].append(row)
    seen = set()
    for topic, records in groups.items():
        split = "held_out" if topic in HOLDOUT else "development"
        pages = json.loads((ROOT / records[0]["snapshot"]).read_text(encoding="utf8"))["pages"]
        with closing(connect(":memory:")) as db:
            ingest_pages(db, pages)
            chunks = map_chunks(db)
        labels = defaultdict(set)
        for q in records:
            for fact in q["required_facts"]:
                labels[True, fact].update(q["gold_source_ids"])
            for negative in q["wrong_conclusions"]:
                labels[False, negative]  # materialize negative with no supporting sources
        for (positive, claim), sources in labels.items():
            if claim in seen:
                continue
            seen.add(claim)
            if positive:
                # Only credit a link to a labeled source containing the fact.
                sources = {c["chunk_id"] for c in chunks
                           if c["source_id"] in sources and claim in c["text"]}
            yield split, claim, positive, sources, chunks
    for fact, error in CONTROLS:
        chunks = [{"chunk_id": "control", "text": fact}]
        yield "controls", fact, True, {"control"}, chunks
        yield "controls", error, False, set(), chunks


def replay():
    report = {}
    for split, claim, positive, sources, chunks in samples():
        bucket = report.setdefault(split, {})
        terms = _terms(claim)
        old = [c["chunk_id"] for c in chunks if len(terms & _terms(c["text"])) >= 2]
        result = verify_claim(claim, chunks)
        for key, supported, ids, review in [
            ("before", bool(old), old[:5], False),
            ("after", result["status"] == "supported", result["evidence_ids"],
             result["status"] == "needs_review"),
        ]:
            stats = bucket.setdefault(key, dict(facts=0, errors=0, supported_facts=0,
                                                correct_links=0, false_support=0, review=0))
            stats["facts" if positive else "errors"] += 1
            stats["supported_facts"] += int(positive and supported)
            stats["correct_links"] += int(positive and supported and bool(sources.intersection(ids)))
            stats["false_support"] += int(not positive and supported)
            stats["review"] += int(review)
    return report


if __name__ == "__main__":
    print(json.dumps(replay(), indent=2))

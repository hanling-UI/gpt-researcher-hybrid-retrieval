"""比较两次 replay（固定语料、相同配置）的指标波动，输出 eval_results/replay_stability.json。

用法：python eval_replay_stability.py [run1.json] [run2.json]
默认比较 eval_results/replay_run1.json 与 eval_results/replay.json。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_A = ROOT / "eval_results" / "replay_run1.json"
DEFAULT_B = ROOT / "eval_results" / "replay.json"
OUT = ROOT / "eval_results" / "replay_stability.json"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    a_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_A
    b_path = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_B
    a, b = _load(a_path), _load(b_path)
    modes_a = a["summary"]["modes"]
    modes_b = b["summary"]["modes"]
    modes = sorted(set(modes_a) & set(modes_b))
    deltas = {}
    max_rank_delta = 0.0
    for mode in modes:
        ma, mb = modes_a[mode], modes_b[mode]
        d = {}
        for key in ("recall_at_k", "mrr", "ndcg_at_k"):
            diff = round(abs(mb[key] - ma[key]), 4)
            d[key] = diff
            max_rank_delta = max(max_rank_delta, diff)
        budget_delta = {}
        for b_key in ma.get("budgets", {}):
            if b_key in mb.get("budgets", {}):
                vd = round(abs(mb["budgets"][b_key]["fact_coverage"]
                               - ma["budgets"][b_key]["fact_coverage"]), 4)
                budget_delta[b_key] = vd
                max_rank_delta = max(max_rank_delta, vd)
        d["budgets_fact_coverage_delta"] = budget_delta
        d["latency_ms_a"] = ma.get("avg_latency_ms")
        d["latency_ms_b"] = mb.get("avg_latency_ms")
        d["queries"] = mb.get("queries")
        deltas[mode] = d
    payload = {
        "run_a": str(a_path.name), "run_b": str(b_path.name),
        "dataset": b.get("run_meta", {}).get("dataset"),
        "dataset_version": b.get("run_meta", {}).get("dataset_version"),
        "max_abs_metric_delta": round(max_rank_delta, 4),
        "by_mode": deltas,
        "note": ("两次运行的 rank/预算指标是否一致可看这里的差值；延迟受网络与本机负载影响，"
                 "不作为稳定性结论。两次运行是同一固定快照，未重新联网检索。"),
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in payload.items() if k != "by_mode"}, ensure_ascii=False, indent=2))
    print("wrote", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

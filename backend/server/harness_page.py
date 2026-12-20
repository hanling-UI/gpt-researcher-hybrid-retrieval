"""评测回放报告页：分数 → 失败 query → 证据/检索轨迹。"""
from __future__ import annotations

HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>检索性能评测</title>
<style>
  :root { color-scheme: dark; }
  body { font-family: -apple-system, "Microsoft YaHei", sans-serif; margin: 0; background: #12161c; color: #e5e7eb; }
  .wrap { max-width: 1180px; margin: 0 auto; padding: 24px 18px 80px; }
  h1 { font-size: 22px; margin: 0 0 6px; }
  h2 { font-size: 17px; margin: 26px 0 10px; }
  a { color: #67e8f9; }
  .muted { color: #9ca3af; font-size: 12px; line-height: 1.7; }
  table { border-collapse: collapse; width: 100%; font-size: 13px; margin: 8px 0 14px; }
  th, td { border-bottom: 1px solid #26303b; padding: 6px 8px; text-align: left; vertical-align: top; }
  th { color: #cbd5e1; font-weight: 600; background: #171d25; }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  .card { background: #171d25; border: 1px solid #253040; border-radius: 10px; padding: 12px 14px; margin: 10px 0; }
  button { background: transparent; border: 1px solid #3b4a5c; color: #e5e7eb; border-radius: 6px; padding: 3px 8px; cursor: pointer; }
  select, input { background: #12161c; color: #e5e7eb; border: 1px solid #3b4a5c; border-radius: 6px; padding: 4px 8px; }
  pre { white-space: pre-wrap; word-break: break-word; font-size: 12px; background: #0e1319; padding: 8px; border-radius: 6px; max-height: 260px; overflow: auto; }
  .tag { display: inline-block; font-size: 11px; padding: 1px 8px; border-radius: 999px; background: #26303b; margin-right: 6px; }
  .low { color: #fca5a5; }
  .ok { color: #86efac; }
  tr.detail td { background: #10161d; }
  .hidden { display: none; }
  .fail-item { cursor: pointer; margin: 3px 0; color: #fca5a5; }
  .fail-item:hover { text-decoration: underline; }
</style>
</head>
<body>
<div class="wrap">
  <h1>检索性能评测（固定语料）</h1>
  <p style="color:#5eead4">本页比较固定查询集上的检索效果。查看单份报告的原文和标注，请回到研究首页打开对应会话，点击「查看本次研究证据」。</p>
  <div class="muted" id="meta">加载中…</div>

  <h2>各配置指标（点击表格行可筛选明细）</h2>
  <div id="summary"></div>

  <h2>上下文预算对照（证据覆盖率）</h2>
  <div id="budgetSummary"></div>

  <h2>两次运行稳定性</h2>
  <div id="stability" class="muted">加载中…</div>

  <h2>低覆盖与失败 query（点击跳到明细）</h2>
  <div id="failures"></div>

  <h2>逐 query 明细 <span class="muted">（点击“证据/轨迹”展开）</span></h2>
  <div style="margin:8px 0">
    配置：<select id="modeFilter"><option value="">全部</option></select>
    <span class="muted"> 数据来自 eval_results/replay.json（评测脚本输出）</span>
  </div>
  <div id="details"></div>
</div>
<script>
let DATA = null;
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function pct(v) { return (v == null || isNaN(v)) ? '-' : (Number(v) * 100).toFixed(1) + '%'; }
function num(v) { return (v == null || isNaN(v)) ? '-' : Number(v).toFixed(4); }

function renderAll() {
  DATA = window.__REPLAY__ || null;
  if (!DATA) { document.getElementById('meta').textContent = '没有评测数据：先运行 python eval_replay.py'; return; }
  const meta = DATA.run_meta || {};
  document.getElementById('meta').innerHTML =
    '数据集：' + esc(meta.dataset) + '（' + esc(meta.dataset_version) + '） · 查询 ' + esc(meta.queries) +
    ' · rank K=' + esc(meta.rank_k) + ' · embedding ' + esc(meta.embedding_model) +
    ' · rerank ' + esc(meta.rerank_backend) + ' · 预算档 ' + esc((meta.budgets || []).join('/')) +
    '<br>说明：Recall@K/MRR/nDCG 基于块是否含必需事实（词级）；预算指标为截断后上下文中的证据覆盖率；成本只记录上下文预算与字符，未计真实 API 费用。';

  const modes = (DATA.summary && DATA.summary.modes) || {};
  let sh = '<table><tr><th>配置</th><th class="num">Recall@K</th><th class="num">MRR</th><th class="num">nDCG@K</th><th class="num">平均延迟(ms)</th><th class="num">query 数</th></tr>';
  Object.keys(modes).forEach(m => {
    const x = modes[m];
    sh += '<tr class="summary-row" data-mode="' + esc(m) + '"><td>' + esc(m) + '</td><td class="num">' + pct(x.recall_at_k) +
      '</td><td class="num">' + num(x.mrr) + '</td><td class="num">' + num(x.ndcg_at_k) + '</td><td class="num">' +
      esc(x.avg_latency_ms) + '</td><td class="num">' + esc(x.queries) + '</td></tr>';
  });
  sh += '</table>';
  document.getElementById('summary').innerHTML = sh;

  let bh = '<table><tr><th>配置</th>' + (meta.budgets || []).map(b => '<th class="num">' + esc(b) + ' 字符</th>').join('') + '</tr>';
  Object.keys(modes).forEach(m => {
    const b = modes[m].budgets || {};
    bh += '<tr><td>' + esc(m) + '</td>' + (meta.budgets || []).map(k => {
      const v = b[String(k)] || b[k];
      return '<td class="num">' + (v ? pct(v.fact_coverage) + ' <span class="muted">(' + v.avg_chars + '字)</span>' : '-') + '</td>';
    }).join('') + '</tr>';
  });
  bh += '</table>';
  document.getElementById('budgetSummary').innerHTML = bh;

  // failures: errors + low coverage
  const errors = DATA.errors || [];
  const low = DATA.low_coverage_cases || [];
  let fh = '<div>程序错误：<b>' + errors.length + '</b> 条；低覆盖 case（最小预算下覆盖=0）：<b>' + low.length + '</b> 条</div>';
  const list = errors.concat(low);
  if (!list.length) fh += '<div class="muted">没有失败/低覆盖 case。</div>';
  list.slice(0, 200).forEach(f => {
    fh += '<div class="fail-item" data-query="' + esc(f.query_id) + '" data-mode="' + esc(f.mode) + '">' +
      esc(f.query_id) + ' · ' + esc(f.mode) + ' — ' + esc(f.reason) + '</div>';
  });
  document.getElementById('failures').innerHTML = fh;

  // detail filter
  const sel = document.getElementById('modeFilter');
  Object.keys(modes).forEach(m => { const o = document.createElement('option'); o.value = m; o.textContent = m; sel.appendChild(o); });
  sel.onchange = renderDetails;
  renderDetails();

  document.querySelectorAll('.summary-row').forEach(tr => tr.addEventListener('click', () => {
    sel.value = tr.dataset.mode; renderDetails(); window.scrollTo({top: 0, behavior: 'smooth'});
  }));
  document.querySelectorAll('.fail-item').forEach(el => el.addEventListener('click', () => jump(el.dataset.query, el.dataset.mode)));
}

function renderDetails(expandKey) {
  const sel = document.getElementById('modeFilter');
  const mode = sel ? sel.value : '';
  const rows = (DATA.rows || []).filter(r => !mode || r.mode === mode);
  let h = '<table><tr><th>query</th><th>配置</th><th class="num">Recall@K</th><th class="num">MRR</th><th class="num">nDCG@K</th><th class="num">延迟(ms)</th><th>状态</th><th></th></tr>';
  rows.forEach((r, i) => {
    const key = r.query_id + '__' + r.mode;
    const rm = r.rank_metrics || {};
    const status = r.error ? '<span class="low">错误</span>' : (r.budgets && r.budgets[String(Math.min(...(DATA.run_meta.budgets || [1000])))] && r.budgets[String(Math.min(...(DATA.run_meta.budgets || [1000])))].fact_coverage === 0 ? '<span class="low">低覆盖</span>' : '<span class="ok">有覆盖</span>');
    h += '<tr id="row-' + i + '" data-key="' + esc(key) + '"><td>' + esc(r.query_id) + '<div class="muted">' + esc(r.query) + '</div></td><td>' + esc(r.mode) +
      '</td><td class="num">' + pct(rm.recall_at_k) + '</td><td class="num">' + num(rm.mrr) + '</td><td class="num">' + num(rm.ndcg_at_k) +
      '</td><td class="num">' + esc(r.latency_ms) + '</td><td>' + status + '</td><td><button data-key="' + esc(key) + '">证据/轨迹</button></td></tr>';
    const open = expandKey === key ? ' open' : '';
    h += '<tr class="hidden detail-row-' + i + '" id="d-' + i + '"><td colspan="8"><details' + open + '><summary>证据块与检索 trace</summary>';
    h += '<div class="muted">trace：</div><pre>' + esc(JSON.stringify(r.trace || [], null, 2)) + '</pre>';
    h += '<div class="muted">Top 块：</div>';
    if (r.top_blocks && r.top_blocks.length) {
      h += '<table><tr><th>rank</th><th>来源/标题</th><th class="num">字符</th><th>含必需事实</th></tr>' + r.top_blocks.map(b =>
        '<tr><td>' + esc(b.rank) + '</td><td>' + esc(b.title_or_source) + '</td><td class="num">' + esc(b.chars) +
        '</td><td>' + (b.fact_hit ? '是' : '否') + '</td></tr>').join('') + '</table>';
    } else h += '<div class="muted">无</div>';
    if (r.budgets) h += '<div class="muted">预算覆盖：</div><pre>' + esc(JSON.stringify(r.budgets, null, 2)) + '</pre>';
    if (r.error) h += '<div class="low">错误：' + esc(r.error) + '</div>';
    h += '</details></td></tr>';
  });
  h += '</table>';
  document.getElementById('details').innerHTML = h;
  document.querySelectorAll('#details button[data-key]').forEach(btn => btn.addEventListener('click', () => {
    const tr = btn.closest('tr'); const i = tr.id.split('-')[1];
    const d = document.getElementById('d-' + i); d.classList.toggle('hidden');
    const det = d.querySelector('details'); if (det) det.open = true;
  }));
  if (expandKey) {
    const rowsKeys = Array.from(document.querySelectorAll('#details tr[id^="row-"]')).map(tr => tr.dataset.key);
    const idx = rowsKeys.indexOf(expandKey);
    if (idx >= 0) {
      const d = document.getElementById('d-' + idx); if (d) { d.classList.remove('hidden'); const det = d.querySelector('details'); if (det) det.open = true; }
    }
  }
}

function jump(query, mode) {
  const sel = document.getElementById('modeFilter');
  if (sel) { sel.value = mode; renderDetails(query + '__' + mode); }
  setTimeout(() => {
    const el = document.querySelector('#details tr[data-key="' + CSS.escape(query + '__' + mode) + '"]');
    if (el) el.scrollIntoView({behavior: 'smooth', block: 'center'});
  }, 50);
}

async function loadStability() {
  try {
    const r = await fetch('/api/eval/stability');
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const s = await r.json();
    document.getElementById('stability').innerHTML =
      '两次运行（' + esc(s.run_a) + ' vs ' + esc(s.run_b) + '）指标最大绝对差：<b>' + esc(s.max_abs_metric_delta) + '</b>' +
      '<div class="muted">' + esc(s.note) + '</div>';
  } catch (e) {
    document.getElementById('stability').textContent = '没有稳定性对比数据（可运行 eval_replay_stability.py）';
  }
}

window.__REPLAY__ = __REPLAY_JSON__;
renderAll();
loadStability();
</script>
</body>
</html>
"""


def render_eval_report(replay: dict) -> str:
    import json

    return HTML.replace("__REPLAY_JSON__", json.dumps(replay, ensure_ascii=False))

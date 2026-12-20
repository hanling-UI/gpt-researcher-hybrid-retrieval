"""论断-证据检查页（服务端渲染外壳，数据由 /api/reports/{id}/evidence 提供）。"""
from __future__ import annotations

import json


def render_evidence_page(research_id: str) -> str:
    rid_json = json.dumps(research_id, ensure_ascii=False).replace("<", r"\u003c")
    return TEMPLATE.replace("__RID_JSON__", rid_json)


TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>论断证据检查</title>
<style>
  :root { color-scheme: dark; --aqua: #5eead4; --muted: #a6b6c4; --border: #2c3844; }
  * { box-sizing: border-box; }
  body { margin: 0 auto; padding: 36px 20px 64px; max-width: 1040px; min-height: 100vh;
    font: 15px/1.7 -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif;
    color: #ebf3f9; background: radial-gradient(ellipse at top left, #14272c, transparent 50%), #0d1118;
    overflow-wrap: anywhere; }
  h1 { font-size: clamp(22px, 3vw, 29px); margin: 0 0 8px; }
  h1::before { content: ""; display: inline-block; width: 5px; height: 1em; vertical-align: -.12em;
    margin-right: 12px; background: var(--aqua); border-radius: 4px; }
  #topic { color: var(--aqua); font-weight: 600; font-size: 16px; }
  #notice:not(:empty) { margin-top: 12px; padding: 10px 14px; color: #ffd79a; background: #392e21; border-radius: 8px; }
  .small { font-size: 13px; color: var(--muted); }
  .card, .claim { background: #151d26; border: 1px solid var(--border); padding: 16px 20px; border-radius: 14px; margin: 14px 0; }
  .source { display: flex; gap: 12px; padding: 9px 0; align-items: baseline; border-top: 1px solid var(--border); }
  .source:first-of-type { margin-top: 9px; }
  .source:last-child { padding-bottom: 0; }
  .source time { font-size: 12px; color: var(--muted); margin-left: auto; white-space: nowrap; }
  .src-ok, .src-failed { flex-shrink: 0; font-size: 12px; color: #7be1b3; }
  .src-failed { color: #ffa39e; }
  .claim { --state: #b4c2d1; border-left: 3px solid var(--state); }
  .needs_review { --state: #f9c875; }
  .supported { --state: #62debd; }
  .unsupported { --state: #ff9f9b; }
  .tag, .manual { display: inline-block; padding: 2px 9px; margin: 0 10px 4px 0; border-radius: 6px;
    font-size: 12px; background: color-mix(in srgb, var(--state) 12%, transparent); color: var(--state); }
  .manual { --state: #95c5ff; margin-left: 8px; }
  a, summary { color: var(--aqua); cursor: pointer; text-decoration: none; }
  a:hover, summary:hover { text-decoration: underline; }
  summary { font-size: 14px; padding: 3px 0; }
  pre { white-space: pre-wrap; overflow-wrap: anywhere; background: #0d141c; color: #d4e2ed;
    margin: 6px 0 12px; padding: 12px 14px; border-radius: 8px; font: inherit; font-size: 14px; }
  button { margin: 3px 8px 3px 0; padding: 6px 14px; font: inherit; font-size: 13px;
    border: 1px solid #405361; color: #deedf3; border-radius: 8px; background: #202c38; cursor: pointer; }
  button:hover, button[aria-pressed="true"] { background: #173f3c; color: var(--aqua); border-color: #31b7a5; }
  :focus-visible { outline: 2px solid var(--aqua); outline-offset: 3px; }
  @media (max-width: 580px) {
    body { padding: 20px 12px 40px; }
    .claim, .card { padding: 13px; }
    .source time { display: none; }
    button { padding: 7px 9px; margin-right: 5px; }
  }
</style>
</head>
<body>
<h1>论断证据检查</h1>
<div id="topic"></div>
<div id="notice" role="status"></div>
<p class="small">
  展开论断下方的来源，核对原文中的数字、日期和否定表述。文本匹配仅供定位，语义需要人工判断。
  每次标注都会单独保存，页面显示最近一次判断。
</p>
<div id="content">加载中…</div>
<script>
const rid = __RID_JSON__;
function href(url) {
  return /^https?:\/\//i.test(url) ? esc(url) : '#';
}
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
const STATUS_LABEL = { needs_review: '需复核', supported: '文本匹配', unsupported: '未找到支持来源', unverifiable: '无可校验来源' };
const LABEL_LABEL = { support: '人工:支持', contradict: '人工:矛盾', irrelevant: '人工:无关' };

function latestAnnotations(annotations) {
  const map = {};
  (annotations || []).forEach(a => { map[a.claim_id] = a; });
  return map;
}

function render(d) {
  const el = document.getElementById('content');
  const expanded = new Set(Array.from(el.querySelectorAll('details[open]'), node => node.dataset.ref));
  document.getElementById('topic').textContent =
    (d.demo ? '离线演示 · 预置材料（标注仅保存在演示库）' : '研究主题') + ' · ' + (d.question || rid);
  document.getElementById('notice').textContent = d.notice || '';
  const anns = latestAnnotations(d.annotations);
  const sources = (d.sources || []);
  const rows = sources.map(s =>
        '<div class="source"><span class="' + (s.status === 'ok' ? 'src-ok' : 'src-failed') + '">' +
        (s.status === 'ok' ? '已获取' : '未获取') + '</span> <a href="' + href(s.url) + '" target="_blank" rel="noopener noreferrer">' +
        esc(s.title || s.url) + '</a>' +
        (s.fetched_at ? '<time datetime="' + esc(s.fetched_at) + '">' + esc(s.fetched_at.slice(0,10)) + '</time>' : '') + '</div>').join('');
  let sourcesHtml = rows ? '<div class="card"><b>来源（' + sources.length + '）</b>' + rows + '</div>'
                         : '<div class="small">本次运行没有记录到来源。</div>';

  if (sources.length > 4 && d.claims?.length) {
    sourcesHtml = '<details class="card" data-ref="sources"><summary>查看来源清单（' +
      sources.length + '）</summary>' + rows + '</details>';
  }
  const claims = (d.claims || []);
  if (!claims.length) {
    el.innerHTML = sourcesHtml + '<div class="small">没有可检查的论断（报告为空或没有来源）。</div>';
    return;
  }
  const claimsHtml = claims.map((c, i) => {
    const ev = (c.evidence && c.evidence.length)
      ? c.evidence.map((e, j) => '<details data-ref="' + i + '-' + j + '"><summary>' + esc(e.title || e.url) + '</summary>' +
          '<div class="small"><a href="' + href(e.url) + '" target="_blank" rel="noopener noreferrer">' + esc(e.url) + '</a></div>' +
          '<pre>' + esc(e.snippet || '该历史来源没有保存原文，请打开链接核对。') + '</pre></details>').join('')
      : '<div class="small">未找到支持来源</div>';
    const a = anns[c.claim_id];
    const manual = a ? '<span class="manual">' + (LABEL_LABEL[a.label] || esc(a.label)) + '</span>' : '';
    const buttons = !d.can_annotate || !c.claim_id ? '' : ['support','contradict','irrelevant'].map(l =>
      '<button data-claim="' + esc(c.claim_id) + '" data-label="' + l + '" aria-pressed="' + (a?.label === l) + '">' +
      ({support:'标为支持', contradict:'标为矛盾', irrelevant:'标为无关'}[l]) + '</button>').join('');
    return '<div class="claim ' + esc(c.status) + '"><span class="tag">' + esc(STATUS_LABEL[c.status] || c.status) + '</span>' +
      esc(c.claim) + manual +
      (c.review_reason ? '<div class="small">' + esc(c.review_reason) + '</div>' : '') +
      (c.evidence?.length ? '<div class="small" style="margin-top:6px">证据片段（点开查看原文）</div>' : '') + ev +
      '<div style="margin-top:8px">' + buttons + '</div>' +
      '</div>';
  }).join('');
  el.innerHTML = sourcesHtml + claimsHtml;
  el.querySelectorAll('details').forEach(node => { node.open = expanded.has(node.dataset.ref); });
  el.querySelectorAll('button[data-claim]').forEach(button => {
    button.addEventListener('click', () => annotate(button.dataset.claim, button.dataset.label));
  });
}

let revision = 0;
async function load() {
  const request = ++revision;
  try {
    const r = await fetch('/api/reports/' + encodeURIComponent(rid) + '/evidence');
    if (request !== revision) return;
    if (!r.ok) { document.getElementById('topic').textContent = ''; document.getElementById('content').textContent = '加载失败：HTTP ' + r.status; return; }
    const payload = await r.json();
    if (request === revision) render(payload);
  } catch (e) {
    if (request !== revision) return;
    document.getElementById('content').textContent = '加载失败：' + e;
  }
}

async function annotate(claimId, label) {
  try {
    const r = await fetch('/api/research/' + encodeURIComponent(rid) + '/claims/' + encodeURIComponent(claimId) + '/label', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ label: label, note: '' }),
    });
    if (!r.ok) {
      const err = await r.json().catch(() => ({}));
      document.getElementById('notice').textContent = '标注未保存：' + (err.detail || '请刷新后再试');
      return;
    }
    await load();
  } catch (e) { document.getElementById('notice').textContent = '标注未保存，请检查网络后重试。'; }
}

window.addEventListener('focus', load);
load();
</script>
</body>
</html>
"""

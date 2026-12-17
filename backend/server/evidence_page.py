"""论断-证据检查页（服务端渲染外壳，数据由 /api/reports/{id}/evidence 提供）。"""
from __future__ import annotations

import json


def render_evidence_page(research_id: str) -> str:
    rid_json = json.dumps(research_id, ensure_ascii=False).replace("<", r"\u003c")
    return TEMPLATE.replace("__RID_JSON__", rid_json)


TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>论断证据检查</title>
<style>
  :root { color-scheme: light; }
  body { font-family: -apple-system, "Microsoft YaHei", sans-serif; max-width: 980px; margin: 24px auto; padding: 0 16px; color: #1f2937; }
  h2 { margin-bottom: 6px; }
  .claim { border: 1px solid #e5e7eb; border-radius: 8px; padding: 12px; margin: 10px 0; }
  .needs_review { background: #fff3cf; }
  .supported { background: #ecfdf5; }
  .unsupported { background: #fef2f2; }
  .unverifiable { background: #f3f4f6; }
  .tag { font-size: 12px; padding: 1px 8px; border-radius: 999px; background: #e5e7eb; margin-right: 6px; }
  .manual { font-size: 12px; padding: 1px 8px; border-radius: 999px; background: #dbeafe; margin-left: 6px; }
  .small { color: #6b7280; font-size: 12px; }
  .source { border-bottom: 1px dashed #e5e7eb; padding: 4px 0; }
  .src-ok { color: #166534; }
  .src-failed { color: #b91c1c; }
  pre { white-space: pre-wrap; word-break: break-word; background: #f8fafc; padding: 8px; border-radius: 6px; font-size: 12px; }
  a { color: #1d4ed8; word-break: break-all; }
  button { margin-right: 4px; padding: 2px 8px; font-size: 12px; border: 1px solid #d1d5db; border-radius: 5px; background: #fff; cursor: pointer; }
  .card { border: 1px solid #e5e7eb; border-radius: 8px; padding: 12px; margin: 12px 0; }
  details summary { cursor: pointer; color: #1d4ed8; }
</style>
</head>
<body>
<h2>论断证据检查</h2>
<p class="small">
  系统逐句匹配本次研究来源，提示数字、日期和否定表述的差异。语义仍需人工核对。
  <b>needs_review</b>=请核对高风险差异或弱匹配；<b>supported</b>=来源文本匹配；<b>unsupported</b>=未找到重叠来源；<b>unverifiable</b>=没有可校验来源。
  人工标注会以追加记录方式保存（不覆盖历史）。
</p>
<div id="content">加载中…</div>
<script>
const rid = __RID_JSON__;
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
  const anns = latestAnnotations(d.annotations);
  const sources = (d.sources || []);
  const sourcesHtml = sources.length
    ? '<div class="card"><b>来源（' + sources.length + '）</b>' + sources.map(s =>
        '<div class="source"><span class="' + (s.status === 'ok' ? 'src-ok' : 'src-failed') + '">[' +
        esc(s.status) + ']</span> <a href="' + esc(s.url) + '" target="_blank" rel="noopener noreferrer">' +
        esc(s.title || s.url) + '</a>' +
        (s.fetched_at ? '<span class="small"> · ' + esc(s.fetched_at) + '</span>' : '') + '</div>').join('') +
      '</div>'
    : '<div class="small">本次运行没有记录到来源。</div>';

  const claims = (d.claims || []);
  if (!claims.length) {
    el.innerHTML = sourcesHtml + '<div class="small">没有可检查的论断（报告为空或没有来源）。</div>';
    return;
  }
  const claimsHtml = claims.map(c => {
    const ev = (c.evidence && c.evidence.length)
      ? c.evidence.map(e => '<details><summary>' + esc(e.title || e.url) + '</summary>' +
          '<div class="small"><a href="' + esc(e.url) + '" target="_blank" rel="noopener noreferrer">' + esc(e.url) + '</a></div>' +
          '<pre>' + esc(e.snippet || '') + '</pre></details>').join('')
      : '<div class="small">未找到支持来源</div>';
    const a = anns[c.claim_id];
    const manual = a ? '<span class="manual">' + (LABEL_LABEL[a.label] || esc(a.label)) + '</span>' : '';
    const buttons = ['support','contradict','irrelevant'].map(l =>
      '<button data-claim="' + esc(c.claim_id) + '" data-label="' + l + '">' +
      ({support:'标为支持', contradict:'标为矛盾', irrelevant:'标为无关'}[l]) + '</button>').join('');
    return '<div class="claim ' + esc(c.status) + '"><span class="tag">' + esc(STATUS_LABEL[c.status] || c.status) + '</span>' +
      esc(c.claim) + manual +
      (c.review_reason ? '<div class="small">' + esc(c.review_reason) + '</div>' : '') +
      '<div class="small" style="margin-top:6px">证据片段（点开查看原文）</div>' + ev +
      '<div style="margin-top:8px">' + buttons + '</div>' +
      (c.best_overlap ? '<div class="small">最佳词级重叠数：' + esc(c.best_overlap) + '</div>' : '') +
      '</div>';
  }).join('');
  el.innerHTML = sourcesHtml + claimsHtml;
  el.querySelectorAll('button[data-claim]').forEach(button => {
    button.addEventListener('click', () => annotate(button.dataset.claim, button.dataset.label));
  });
}

async function load() {
  try {
    const r = await fetch('/api/reports/' + encodeURIComponent(rid) + '/evidence');
    if (!r.ok) { document.getElementById('content').textContent = '加载失败：HTTP ' + r.status; return; }
    render(await r.json());
  } catch (e) {
    document.getElementById('content').textContent = '加载失败：' + e;
  }
}

async function annotate(claimId, label) {
  try {
    const r = await fetch('/api/research/' + encodeURIComponent(rid) + '/claims/' + encodeURIComponent(claimId) + '/label', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ label: label, note: '' }),
    });
    if (!r.ok) { alert('标注失败：HTTP ' + r.status); return; }
    await load();
  } catch (e) { alert('标注失败：' + e); }
}

load();
</script>
</body>
</html>
"""

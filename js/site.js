/* ㉙ 투자 케이스 사이트의 공용 화면 함수 — 대시보드 app.js의 같은 함수를 옮겨 둔 것 (invest.js가 쓴다).
 * $ · esc · fmt · toast · api · bkFind(회사 찾기) · 근거 원문 창(evOpen · evLi · evA · evClick).
 * 대시보드 app.js에서 이 함수들을 고치면 여기도 맞춘다. 다른 것은 원문 창을 머리줄 바로 아래에 띄우는 한 줄뿐이다.
 */
'use strict';

const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmt = (v, d = 0) => (v == null || v === '' || isNaN(v) ? '' : Number(v).toLocaleString('ko-KR', { maximumFractionDigits: d, minimumFractionDigits: d }));

const squash = (s) => String(s ?? '').replace(/\s+/g, '');

/* ------------------------------------------------------------ 공통 */
function toast(msg, err = false, ms = 3200) {
  const t = $('#toast');
  t.textContent = msg; t.className = 'toast' + (err ? ' err' : '');
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.add('hidden'), ms);
}
async function api(path, opts) {
  const r = await fetch(path, opts);
  const ct = r.headers.get('content-type') || '';
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).error || msg; } catch (e) { /* 무시 */ }
    throw new Error(msg);
  }
  return ct.includes('application/json') ? r.json() : r;
}

/* ------------------------------------------------------------ 회사 찾기 */
async function bkFind(name) {
  const list = await api('/api/search?q=' + encodeURIComponent(name));
  if (!list.length) {        // 못 찾으면 비슷한 이름을 알리기만 한다 — 고르지 않는다 (넣은 이름 안에 다른 회사 이름이 들어 있을 수 있어서)
    const near = await api('/api/search/near?q=' + encodeURIComponent(name)).catch(() => []);
    throw new Error(near.length
      ? `회사를 찾지 못했습니다 — DART 공시 회사명이 다를 수 있습니다. 비슷한 이름: ${near.map((c) => `${c.corp_name}(${c.stock_code || '비상장'})`).join(', ')}`
      : '회사를 찾지 못했습니다 — DART 공시 회사명이나 종목코드 6자리로 넣어 보세요.');
  }
  return list.find((c) => c.corp_name === name && c.stock_code) || list.find((c) => c.corp_name === name) || list.find((c) => c.stock_code) || list[0];
}

/* ------------------------------------------------------------ 근거 원문 창 (상장 유지 점검·자금 흐름 추적·12개월 상환 부담·처음 맡는 회사 요약·후속사건 점검 공용)
   근거 = { rc: 접수번호, t: 공시 제목, marks: [{ label, texts, sec }] } — 원문을 띄우고 marks 자리마다 형광펜을 칠한다.
   label = 항목 이름(여럿이면 어느 것이든), texts = 값 글자 후보(앞에서부터), sec = 이 제목 뒤에서만 찾는다 (배열이면 차례로 지나간 뒤). */
const evp = { rc: null, seq: 0, on: null };
const EV_GAP = 600;                    // 항목 이름과 값이 이보다 멀면(붙여 쓴 글자 수) 그 이름의 값으로 보지 않는다
const DART_VIEW = 'https://dart.fss.or.kr/dsaf001/main.do?rcpNo=';
const evKey = (ev, say) => `${ev.rc}|${say || ''}`;

function evLoad(rc, my) {
  const fr = $('#evDoc');
  if (evp.rc === rc && fr.contentDocument && fr.contentDocument.body) return Promise.resolve(true);
  evp.rc = null;
  return fetch('/api/doc?rcept_no=' + rc).then((r) => { if (!r.ok) throw new Error(r.statusText); return r.text(); })
    .then((h) => (my !== evp.seq ? false : new Promise((resolve) => { fr.onload = () => { evp.rc = rc; resolve(true); }; fr.srcdoc = h; })))
    .catch(() => false);
}

function evIndex(doc) {                // 원문 글자를 빈칸 없이 이어 붙인 글 + 글자가 든 노드들 (긴 정기보고서도 빨리 훑도록 노드 단위로만 적는다)
  const w = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT, null);
  const nodes = [], starts = [], parts = [];
  let n = 0;
  while (w.nextNode()) {
    const node = w.currentNode, tag = node.parentNode && node.parentNode.nodeName;
    if (tag === 'STYLE' || tag === 'SCRIPT') continue;
    const t = node.nodeValue.replace(/\s+/g, '');
    if (!t) continue;
    nodes.push(node); starts.push(n); parts.push(t); n += t.length;
  }
  return { nodes, starts, s: parts.join('') };
}
function evSpot(ix, p) {               // 이어 붙인 글의 p번째 글자 → [노드 번호, 그 노드 안의 자리]
  let lo = 0, hi = ix.nodes.length - 1;
  while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (ix.starts[mid] <= p) lo = mid; else hi = mid - 1; }
  const t = ix.nodes[lo].nodeValue;
  let k = p - ix.starts[lo];
  for (let i = 0; i < t.length; i++) { if (/\s/.test(t[i])) continue; if (k-- === 0) return [lo, i]; }
  return [lo, Math.max(0, t.length - 1)];
}
function evEdgeOk(ix, a, b) {          // 숫자가 더 긴 숫자의 한 토막이면 안 된다 — 같은 칸 안의 앞뒤 글자를 본다 (옆 칸 숫자와는 붙어 있어도 된다)
  if (/\d/.test(ix.s[a])) {
    const [id, o] = evSpot(ix, a), c = ix.nodes[id].nodeValue[o - 1];
    if (c && /[\d,.]/.test(c)) return false;
  }
  if (/\d/.test(ix.s[b - 1])) {
    const [id, o] = evSpot(ix, b - 1);
    if (/^\d|^[,.]\d/.test(ix.nodes[id].nodeValue.slice(o + 1, o + 3))) return false;
  }
  return true;
}
function evFind(ix, m) {               // 칠할 자리 하나 → { a, b(값), la, lb(항목 이름), text } 또는 null
  const s = ix.s;
  let from = 0;
  if (Array.isArray(m.sec)) {          // 길잡이 여러 개 = 차례로 좁혀 간다 (절 제목 → 표 제목 → 그 줄의 납입일 …). 못 찾은 길잡이는 건너뛴다
    m.sec.forEach((a) => { const k = squash(a), i = k ? s.indexOf(k, from) : -1; if (i >= 0) from = i + k.length; });
  } else if (m.sec) { const i = s.indexOf(squash(m.sec)); if (i >= 0) from = i; }
  const labels = [].concat(m.label || []).map(squash).filter(Boolean);
  for (const raw of m.texts || []) {
    const t = squash(raw);
    if (!t) continue;
    let bare = -1;
    for (let i = s.indexOf(t, from); i >= 0; i = s.indexOf(t, i + 1)) {
      if (!evEdgeOk(ix, i, i + t.length)) continue;
      if (!labels.length) return { a: i, b: i + t.length, text: raw };
      const lo = Math.max(from, i - EV_GAP), seg = s.slice(lo, i);
      let at = -1, len = 0;
      labels.forEach((L) => { const k = seg.lastIndexOf(L); if (k > at) { at = k; len = L.length; } });      // 값에 가장 가까운 이름
      if (at >= 0) return { a: i, b: i + t.length, la: lo + at, lb: lo + at + len, text: raw };
      if (bare < 0) bare = i;
    }
    if (bare >= 0 && t.length >= 9) return { a: bare, b: bare + t.length, text: raw };      // 이름 없이도 믿을 만큼 긴 값만
  }
  return null;
}
function evWrap(doc, ix, a, b, cls) {  // a~b를 <mark>로 감싼다 (여러 칸에 걸치면 칸마다). 뒤쪽 자리부터 감싸야 앞쪽 자리가 그대로 남는다
  const [n0, o0] = evSpot(ix, a), [n1, o1] = evSpot(ix, b - 1);
  let first = null;
  for (let id = n1; id >= n0; id--) {
    const node = ix.nodes[id], t = node.nodeValue;
    const s = id === n0 ? o0 : t.search(/\S/);
    const e = id === n1 ? o1 : t.length - 1 - t.match(/\s*$/)[0].length;
    if (!node.parentNode || s < 0 || e < s) continue;
    try {
      const r = doc.createRange(), mk = doc.createElement('mark');
      r.setStart(node, s); r.setEnd(node, e + 1); mk.className = cls; r.surroundContents(mk); first = mk;
    } catch (err) { /* 겹침 무시 */ }
  }
  return first;
}
async function evOpen(ev, say, key) {
  const pane = $('#evPane'), note = $('#evNote'), my = ++evp.seq;
  evp.on = key || null;
  pane.style.top = Math.round($('.top').getBoundingClientRect().bottom) + 'px';      // 탭 줄이 없다 — 머리줄 바로 아래부터
  pane.classList.remove('hidden'); document.body.classList.add('evopen');
  $('#evTitle').textContent = ev.t || ev.rc; $('#evTitle').title = ev.t || '';
  $('#evLink').href = DART_VIEW + ev.rc;
  const head = say ? `<b>${esc(say)}</b>` : '';
  note.innerHTML = `${head}<div class="muted">원문을 불러오는 중…</div>`;
  const ok = await evLoad(ev.rc, my);
  if (my !== evp.seq) return;
  const doc = $('#evDoc').contentDocument;
  if (!ok || !doc || !doc.body) { note.innerHTML = `${head}<div class="muted">원문을 불러오지 못했습니다. 위의 'DART에서 열기'로 확인하세요.</div>`; return; }
  clearMarks(doc);
  const marks = ev.marks || [], win = doc.defaultView;
  if (!marks.length) { note.innerHTML = `${head}<div class="muted">이 공시 전체가 근거입니다 (따로 칠할 숫자가 없음).</div>`; win.scrollTo(0, 0); return; }
  const ix = evIndex(doc), spots = marks.map((m) => evFind(ix, m)), ranges = [], els = {};
  spots.forEach((p, i) => { if (!p) return; ranges.push({ a: p.a, b: p.b, cls: 'ev', i }); if (p.la != null) ranges.push({ a: p.la, b: p.lb, cls: 'lab', i }); });
  ranges.sort((x, y) => y.a - x.a || (x.cls === 'ev' ? -1 : 1));
  let floor = Infinity;
  ranges.forEach((r) => {
    if (r.b > floor) return;                              // 이미 칠한 자리와 겹침
    const el = evWrap(doc, ix, r.a, r.b, r.cls);
    floor = r.a;
    if (el && r.cls === 'ev') els[r.i] = el;
  });
  const first = spots.findIndex((p, i) => p && els[i]);
  if (first >= 0) {                                       // 원문 창 안에서만 움직인다 — 세로는 위쪽 1/3 자리로, 가로는 표가 넓어 값이 가려질 때만
    const r = els[first].getBoundingClientRect();
    const left = r.left < 0 || r.right > win.innerWidth ? Math.max(0, r.left + win.scrollX - win.innerWidth / 2) : win.scrollX;
    win.scrollTo({ top: Math.max(0, r.top + win.scrollY - win.innerHeight / 3), left, behavior: 'auto' });
  }
  const name = (m) => [].concat(m.label || [])[0] || '';
  const hit = marks.map((m, i) => (spots[i] ? `<span class="q">${esc(`${name(m)} ${spots[i].text}`.trim())}</span>` : '')).join('');
  const miss = marks.filter((m, i) => !spots[i]).map((m) => esc(`${name(m)} ${(m.texts || [])[0] || ''}`.trim()));
  note.innerHTML = `${head}${hit ? `<div>형광펜 ${hit}</div>` : ''}`
    + (miss.length ? `<div class="muted">원문에서 같은 글자를 찾지 못함: ${miss.join(' · ')} — ${hit ? '칠한 곳 둘레를 보거나 ' : ''}DART에서 열어 확인하세요.</div>` : '');
}
function evClose() {
  evp.seq += 1; evp.on = null;
  $('#evPane').classList.add('hidden'); document.body.classList.remove('evopen');
  document.querySelectorAll('.evline.on, .evdoc.on').forEach((n) => n.classList.remove('on'));
}
/* 근거가 달린 줄·공시 이름을 그린다. store = 그 탭이 화면에 그려 둔 근거 목록 (data-ev 번호로 다시 찾는다) */
function evLi(store, text, ev) {
  if (!ev) return `<li>${esc(text)}</li>`;
  const id = store.push({ ev, say: text }) - 1;
  return `<li class="evline${evp.on === evKey(ev, text) ? ' on' : ''}" data-ev="${id}" title="누르면 원문 창에서 이 숫자를 찾아 형광펜으로 칠합니다">${esc(text)}<button class="evbtn">근거</button></li>`;
}
function evA(store, x, title) {        // x = { t, rc } 공시 (원문 창에서 연다) 또는 { t, url } 바깥 자료 (새 창)
  if (!x.rc) return `<a class="link" target="_blank" rel="noopener" href="${esc(x.url)}">${esc(x.t)} ↗</a>`;
  const ev = { rc: x.rc, t: title || x.t, marks: x.marks || [] };
  const id = store.push({ ev, say: x.say || '' }) - 1;
  return `<a class="link evdoc${evp.on === evKey(ev, x.say) ? ' on' : ''}" data-ev="${id}" href="${DART_VIEW}${esc(x.rc)}" target="_blank" rel="noopener" title="누르면 원문 창에서 엽니다">${esc(x.t)}</a>`;
}
function evClick(store, e) {           // 탭의 click 처리에서 먼저 부른다 → 근거를 열었으면 true
  const el = e.target.closest('[data-ev]');
  const x = el && store[+el.dataset.ev];
  if (!x || e.ctrlKey || e.metaKey || e.shiftKey) return false;
  e.preventDefault();
  document.querySelectorAll('.evline.on, .evdoc.on').forEach((n) => n.classList.remove('on'));
  el.classList.add('on');
  evOpen(x.ev, x.say, evKey(x.ev, x.say));
  if (window.innerWidth > 1000) el.scrollIntoView({ block: 'nearest' });       // 본문이 좁아지며 줄이 밀려도 누른 줄이 보이게
  else { const r = el.getBoundingClientRect(), room = window.innerHeight * 0.38; if (r.bottom > room - 8) window.scrollBy({ top: r.bottom - room + 24 }); }
  return true;
}


function clearMarks(doc) {
  doc.querySelectorAll('mark.ev, mark.lab').forEach((m) => {
    const p = m.parentNode;
    while (m.firstChild) p.insertBefore(m.firstChild, m);
    p.removeChild(m); p.normalize();
  });
}

window.addEventListener('DOMContentLoaded', () => {
  $('#evClose').onclick = evClose;
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('#evPane').classList.contains('hidden')) evClose(); });
});

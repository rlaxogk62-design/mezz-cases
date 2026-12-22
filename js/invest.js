/* ㉙ 투자 케이스 화면 — 판단 · 결과 · 채점은 invest.py가 한다. 이 화면은 달을 고르고 [돌리기]를 누르는 곳과 성적표만 보여 준다 (적는 칸 없음).
 * PC 대시보드와 별도 사이트(build_web.py --site=invest) 두 곳에서 쓴다. 기록은 PC는 data/invest 폴더, 별도 사이트는 그 브라우저의 저장소에 두고,
 * 둘 사이는 [내보내기] · [가져오기]로 옮긴다. 대시보드 웹판에는 싣지 않는다.
 * 흐름: 달 고르기 → [돌리기] → 그 달 전환사채 발행결정을 접수 순서대로 한 건씩 판단해 저장(step) → 판단을 저장한 뒤에 결과 가져오기(settle) → 성적표(board)
 * $, esc, fmt, toast, evA, evClick을 쓴다 (PC는 app.js, 별도 사이트는 site.js).
 */
'use strict';
(function () {
  const box = $('#invTab');
  if (!box || box.dataset.on) return;
  box.dataset.on = '1';
  const WEB = !!window.CBR_WEB;
  const css = document.createElement('link');
  css.rel = 'stylesheet'; css.href = WEB ? `css/invest.css?v=${(window.CBR_CONFIG || {}).version || ''}` : '/static/invest.css';
  document.head.appendChild(css);

  /** 서버 길 — DART 하루 한도(020)에 걸리면 오류에 quota 표시를 붙인다 (서버는 429로 답한다) */
  async function ask(url, body) {
    const r = await fetch(url, body === undefined ? undefined : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    let j = null;
    try { j = await r.json(); } catch (e) { /* 내용 없음 */ }
    if (!r.ok) {
      const err = new Error((j && j.error) || r.statusText || '요청이 실패했습니다.');
      err.quota = r.status === 429 || !!(j && j.quota);
      throw err;
    }
    return j;
  }
  const S = { rules: null, board: null, ym: '', evs: [], open: new Set(), cases: {}, run: null, log: [], running: false, stop: false };

  /* ---------------------------------------------------------------- 글자 */
  const trim0 = (t) => t.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
  const num = (v, d = 2) => (v == null ? '—' : trim0(fmt(v, d)));
  const pc = (v, d = 1) => (v == null ? '—' : `${num(v, d)}%`);
  const sign = (v, d = 1) => (v == null ? '—' : `${v > 0 ? '+' : ''}${num(v, d)}%`);
  function won(v) {
    if (v == null) return '—';
    const x = Math.abs(v) / 1e8;
    return (v < 0 ? '-' : '') + (x > 0 && x < 1 ? `${fmt(Math.abs(v) / 1e4)}만원` : `${x >= 100 ? fmt(x) : num(x)}억원`);
  }
  const at = (t) => String(t || '').replace('T', ' ').slice(0, 16);
  const one = (v) => (v == null ? '—' : v.toFixed(1));
  const KIND = { CB: '전환사채', BW: '신주인수권부사채', EB: '교환사채' };
  const VC = { 좋음: 'good', 본전: 'info', 나쁨: 'bad', '아직 모름': 'line0' };
  const vpill = (v) => (v ? `<span class="bkpill ${VC[v] || 'line0'}">${esc(v)}</span>` : '<span class="muted">결과 전</span>');
  const lines = (xs) => ((xs || []).length ? `<ul class="ivmiss">${xs.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : '');
  const evb = (ev, say) => (ev ? `<button class="evbtn evdoc" data-ev="${S.evs.push({ ev, say }) - 1}" title="누르면 원문 창에서 이 칸을 찾아 칠합니다">근거</button>` : '');
  const lastYm = (() => { const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - 1); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`; })();

  box.innerHTML = `
  <section class="hero">
    <div class="eyebrow">메자닌 투자 · 규칙 판단과 실제 결과</div>
    <h1>정해 둔 규칙이 내린 투자 판단과 그 뒤에 일어난 일</h1>
    <p>달을 고르고 <b>[돌리기]</b>를 누르면 그 달의 전환사채 발행결정을 접수 순서대로 읽습니다. 건마다 <b>발행일까지 나온 공시</b>로 12개 항목을 0~10점으로 매기고,
      판단 규칙으로 넣는다 · 안 넣는다를 정해 저장합니다. 판단을 저장한 뒤에야 발행 뒤의 공시와 주가로 결과를 가져와 채점합니다. 사람도 AI도 판단하지 않습니다.</p>
    <div class="searchrow ivrun">
      <label class="vd">발행결정 공시를 낸 달<input id="ivYm" type="month" value="2021-01" min="2016-01" max="${lastYm}"></label>
      <button id="ivRun" class="primary">돌리기</button><button id="ivStop" disabled>멈춤</button>
    </div>
    <p class="ivcap" id="ivCap"></p>
    <div class="heroart" aria-hidden="true"><i class="main"></i><i class="inset"></i></div>
  </section>
  <div id="ivProg"></div>
  <div class="card ivboard" id="ivBoard"><p class="note">성적표를 읽는 중…</p></div>
  <div class="card" id="ivList"></div>
  <details class="card lsrules" id="ivRules"><summary><span class="kicker">기준</span><span>판단 규칙 · 결과 나누기 · 점수 기준표</span></summary><div id="ivRulesBody"></div></details>
  <div class="card"><div class="cardhead"><span class="kicker">옮기기</span>기록 옮기기 <span class="muted">${WEB ? '기록은 이 브라우저에만 있습니다 — 브라우저 기록을 지우면 사라지니 가끔 내보내 두세요' : '기록은 이 PC의 대시보드 폴더에 있습니다'}</span>
    <span class="ivmove"><button class="mini" id="ivExport" title="기록과 달마다 돌린 자취를 파일 하나로 받습니다">내보내기</button><button class="mini" id="ivImport" title="내보낸 파일을 이 기록에 더합니다 — 판단은 먼저 한 쪽을 둡니다">가져오기</button></span>
    <input type="file" id="ivFile" accept=".json,application/json" hidden></div><div id="ivMoved"></div></div>`;

  /* ---------------------------------------------------------------- 기준 */
  /** 점수 기준표 한 항목 — 잴 것마다 구간과 점수, 출처. 상한은 그 아래 */
  const ruleRows = (i, s) => [...s.parts.map((p, n) => `<tr${n ? '' : ` id="ivR${i.no}"`}><td>${n ? '' : `<b>${esc(i.no)}. ${esc(i.name)}</b>`}</td><td data-h="잴 것">${esc(p.name)}</td>
      <td data-h="구간">${p.say.map((t, k) => `<span class="ivband">${esc(t)}<em>${fmt(p.bands[k][2])}</em></span>`).join('')}</td><td data-h="출처"><small>${esc(p.src)}</small></td></tr>`),
    ...s.caps.map((k) => `<tr class="ivcap"><td></td><td data-h="상한">상한 — ${esc(k.label)}</td><td data-h="구간"><span class="ivband">최대<em>${fmt(k.max)}</em></span></td><td data-h="출처"><small>${esc(k.src)}</small></td></tr>`)].join('');
  function rulesDraw() {
    const R = S.rules, A = R.auto, J = R.judge;
    const two = (xs) => `<div class="scroll"><table class="lsrule ivtwocol">${xs.map(([k, x]) => `<tr><td><b>${esc(k)}</b></td><td>${esc(x)}</td></tr>`).join('')}</table></div>`;
    $('#ivRulesBody').innerHTML = `<div class="ivh" id="ivJudgeT">판단 규칙 ${fmt(J.ver)}판 <small>${esc(J.made)}에 정함 · 결과를 보기 전에 정해 둔 규칙 · 위에서부터 봅니다</small></div>
      <ol class="ivjr">${J.rules.map((x) => `<li>${esc(x.say)}</li>`).join('')}</ol><p class="lsrules-say">${esc(J.note)}</p>
      <div class="ivh">결과 나누기 <small>발행 뒤의 공시와 주가로</small></div>${two(R.result)}
      <div class="ivh">채점</div>${two(R.grade)}
      <div class="ivh">12개 항목</div><p class="lsrules-say">${esc(R.note)}</p>
      <div class="scroll"><table class="lsrule"><tr class="h"><th>묶음</th><th>항목</th><th>보는 것</th></tr>${R.items.map((i, n) => {
        const first = !n || R.items[n - 1].group !== i.group;
        return `<tr><td>${first ? `<b>${esc(i.group)}. ${esc(R.groups[i.group])}</b>` : ''}</td><td data-h="항목">${esc(i.no)}. ${esc(i.name)}${A.gate.includes(i.no) ? ` <small>관문 항목 — ${fmt(A.gate_low)}점 미만이면 안 넣는다</small>` : ''}</td><td data-h="보는 것">${esc(i.what)}</td></tr>`;
      }).join('')}</table></div>
      <div class="ivh" id="ivRuleT">점수 기준표 <small>${fmt(A.ver)}판 · 잰 값이 위에서부터 처음 맞는 구간의 점수를 받습니다 · 항목 점수는 잰 것들의 평균</small></div>
      <div class="scroll"><table class="lsrule ivrule"><tr class="h"><th>항목</th><th>잴 것</th><th>구간과 점수</th><th>출처</th></tr>${R.items.map((i) => ruleRows(i, A.items[i.no])).join('')}</table></div>
      <ul class="kfhow">${R.how.map(([t, x]) => `<li><b>${esc(t)}</b> — ${esc(x)}</li>`).join('')}</ul>
      <p class="lsrules-say">참고한 기사: ${R.src.map((x) => `<a class="link" target="_blank" rel="noopener" href="${esc(x.url)}">${esc(x.t)} ↗</a>`).join(' ')}</p>`;
    $('#ivCap').textContent = `한 번 누를 때 ${fmt(R.run[WEB ? 'web' : 'pc'])}건까지 판단하고, 이어서 판단해 둔 건의 결과를 가져옵니다. DART 하루 호출 한도${WEB ? '를 대시보드 웹판과 같이 쓰므로' : '를 아끼려고'} 나눠 돌립니다 — 다시 누르면 남은 건부터 이어 갑니다.`;
  }

  /* ---------------------------------------------------------------- 성적표 */
  const frac = (x) => (x.n ? `${fmt(x.k)} / ${fmt(x.n)}` : '0 / 0');
  const rate = (x) => (x.pct == null ? '—' : pc(x.pct, 1));
  function boardDraw() {
    const b = S.board, T = b.table, L = b.lines, R = S.rules, H = ['좋음', '본전', '나쁨', '아직 모름', '결과 전'];
    const span = b.ym || (b.months.length ? `${b.months[0]} ~ ${b.months[b.months.length - 1]}` : '아직 돌린 달이 없습니다');
    const sk = b.skipped.n, ex = b.excluded, C = b.calls;
    const more = ex.length + sk['건너뜀'] + sk['오류'] ? `<details class="ivmore"><summary>성적표에서 뺀 건 ${fmt(ex.length)}건 · 건너뛴 발행결정 ${fmt(sk['건너뜀'])}건 · 오류 ${fmt(sk['오류'])}건</summary>
        ${ex.length ? `<ul>${ex.map((x) => `<li><b>${esc(x.id)}</b> — ${esc(x.why)}</li>`).join('')}</ul>` : ''}
        ${b.skipped.rows.length ? `<ul>${b.skipped.rows.map((x) => `<li>${esc(x.ym)} ${evA(S.evs, { rc: x.rc, t: x.rc })} <span class="bkpill ${x.kind === '오류' ? 'bad' : 'line0'}">${esc(x.kind)}</span> ${esc(x.why)}</li>`).join('')}</ul>` : ''}</details>` : '';
    $('#ivBoard').innerHTML = `<div class="cardhead"><span class="kicker">성적표</span>판단 규칙 ${fmt(b.ver)}판 <span class="muted">${esc(span)}</span>
        <label class="ivym">달<select id="ivBoardYm"><option value="">전체</option>${b.months.map((m) => `<option${m === b.ym ? ' selected' : ''}>${esc(m)}</option>`).join('')}</select></label></div>
      <div class="ivkeys">
        <div><span>넣는다 가운데 나쁨</span><b>${rate(L.bad_in)}</b><small>${frac(L.bad_in)}건 · 전체에서 나쁨은 ${frac(L.bad_all)}건 (${rate(L.bad_all)})</small></div>
        <div><span>안 넣는다 가운데 좋음</span><b>${rate(L.miss)}</b><small>${frac(L.miss)}건 — 놓친 기회</small></div>
        <div><span>맞음</span><b>${rate(L.hit)}</b><small>${frac(L.hit)}건 — 결과가 나온 건 가운데</small></div>
      </div>
      <div class="scroll"><table class="bktable ivtable"><tr><th class="l">판단</th>${H.map((h) => `<th>${h}</th>`).join('')}<th>합</th></tr>
        ${R.decide.map((k) => `<tr><td class="l"><b>${esc(k)}</b></td>${H.map((h) => `<td>${fmt(T[k][h])}</td>`).join('')}<td>${fmt(H.reduce((s, h) => s + T[k][h], 0))}</td></tr>`).join('')}</table></div>
      <p class="note">판단 못 함 · 아직 모름 · 결과 전은 채점하지 않습니다. 건수가 적으면 비율이 크게 흔들립니다. DART 호출(이 ${WEB ? '브라우저' : 'PC'}에서 센 것): 달 목록 ${fmt(C.list)}회 · 판단 ${fmt(C.judge)}회 · 결과 ${fmt(C.result)}회</p>${more}`;
  }
  function rowHtml(r) {
    const g = r.out ? `<span class="bkpill warn" title="${esc(r.out)}">뺌</span>` : r.grade ? `<span class="bkpill ${r.grade === '맞음' ? 'good' : 'bad'}">${esc(r.grade)}</span>${r.miss ? '<small>놓친 기회</small>' : ''}` : '<span class="muted">—</span>';
    return `<details class="ivrow" data-id="${esc(r.id)}"${S.open.has(r.id) ? ' open' : ''}><summary>
        <span class="d">${esc(r.issue || '')}</span><span class="n"><b>${esc(r.name || '')}</b><small>제${esc(r.tm)}회 · ${esc(r.id)}</small></span>
        <span class="j"><b>${esc(r.decision)}</b><small>${esc(r.line || '')}</small></span><span class="v">${vpill(r.v)}${r.err ? '<small>가져오지 못함</small>' : ''}</span><span class="g">${g}</span></summary>
      <div class="ivcase" id="ivC${esc(r.id)}"></div></details>`;
  }
  function listDraw() {
    S.evs.length = 0;
    const rows = S.board.rows;
    $('#ivList').innerHTML = `<div class="cardhead"><span class="kicker">건</span>판단한 건 <span class="muted">${fmt(rows.length)}건 · 접수 순서 · 줄을 누르면 점수와 결과 근거</span></div>
      ${rows.length ? `<div class="ivrows"><div class="ivrh"><span>발행일</span><span>회사 · 회차</span><span>판단 · 걸린 규칙</span><span>결과</span><span>채점</span></div>${rows.map(rowHtml).join('')}</div>`
        : '<p class="kfsay">아직 판단한 건이 없습니다. 위에서 달을 고르고 [돌리기]를 누릅니다.</p>'}`;
    boardDraw();
    S.open.forEach((id) => { if (rows.some((r) => r.id === id)) caseLoad(id); else S.open.delete(id); });
  }
  async function boardLoad() {
    S.board = await ask(`/api/invest/board${S.ym ? `?ym=${encodeURIComponent(S.ym)}` : ''}`);
    S.cases = {};
    listDraw();
  }

  /* ---------------------------------------------------------------- 건 하나 (보기만) — 판단 · 12개 점수 · 결과 근거 */
  /** 접힌 줄의 막대 — 3점 미만이면 빨강 (판단 규칙이 세는 '낮은 항목') */
  function bar(A, no) {
    const x = A.items[no];
    if (x.score == null) return `<span class="bkpill warn" title="${esc(x.why || '')}">확인 못 함</span>`;
    const red = x.score < S.rules.auto.gate_low;
    return `<span class="ivbar${red ? ' bad' : ''}" aria-hidden="true"><i style="width:${x.score * 10}%"></i></span><b class="ivsc">${one(x.score)}</b>${x.cap ? '<small class="ivcapd">상한</small>' : ''}`;
  }
  /** 펼친 항목의 점수 내역 — 잰 값 → 구간 → 점수, 평균하는 셈, 상한 */
  function autoT(A, no) {
    const x = A.items[no], got = x.parts.filter((p) => p.pt != null);
    const val = (p) => (p.pt != null ? `<span class="v">${esc(p.show == null ? String(p.v) : p.show)}</span>${evb(p.ev, p.name)}${p.note ? `<small>${esc(p.note)}</small>` : ''}`
      : `<span class="${p.na ? 'muted' : 'warnc'}">${p.na ? '해당 없음' : '확인 못 함'}</span>${p.why ? `<small>${esc(p.why)}</small>` : ''}`);
    const rows = x.parts.map((p) => `<tr${p.pt == null ? ' class="off"' : ''}><td class="k">${esc(p.name)}</td><td>${val(p)}</td><td class="b">${p.band ? esc(p.band) : '—'}</td><td class="n">${p.pt != null ? fmt(p.pt) : p.na ? '세지 않음' : '—'}</td></tr>`).join('');
    const sum = got.reduce((a, p) => a + p.pt, 0);
    const how = got.length ? `(${got.map((p) => fmt(p.pt)).join(' + ')}) ÷ ${fmt(got.length)} = ${num(sum / got.length, 2)}` : '';
    const caps = x.caps.filter((k) => !k.na).map((k) => `<li>${esc(k.label)} → 최대 ${fmt(k.max)}점: ${k.hit == null ? `확인 못 함${k.why ? ` — ${esc(k.why)}` : ''}` : k.hit ? `<b class="warnc">걸림</b>${k.show ? ` (${esc(k.show)})` : ''}` : '걸리지 않음'}</li>`).join('');
    const end = x.score == null ? `<p class="kfsay"><b>확인 못 함</b> — ${esc(x.why || '')}</p>`
      : `<p class="kfsay">항목 점수 <b>${one(x.score)}</b> <span class="muted">잰 것 ${fmt(x.seen)}/${fmt(x.need)}개 평균 ${how}${x.cap ? ` → 상한 ‘${esc(x.cap.label)}’에 걸려 ${fmt(x.cap.max)}점` : ''}</span></p>`;
    return `<table class="ivscore"><tr class="h"><th>잴 것</th><th>잰 값</th><th>구간</th><th class="n">점수</th></tr>${rows}</table>${caps ? `<ul class="ivcaps">${caps}</ul>` : ''}${end}
      <button class="mini" data-rule="${no}">이 항목 기준표</button>`;
  }
  function ivAuto(c) {
    const A = c.auto, { groups, items: all } = S.rules, gate = S.rules.auto.gate;
    return `${A.why ? `<div class="alert warn">${esc(A.why)}</div>` : ''}${Object.entries(groups).map(([g, name]) => `<div class="ivgrp">${esc(g)}. ${esc(name)}</div>${all.filter((i) => i.group === g).map((i) => `<details class="ivitem"><summary><span class="no">${i.no}</span><b>${esc(i.name)}</b><span class="q">${esc(i.what)}${gate.includes(i.no) ? ' <em class="ivgate">관문 항목</em>' : ''}</span><span class="g">${bar(A, i.no)}</span></summary>
        <div class="ivbody">${autoT(A, i.no)}</div></details>`).join('')}`).join('')}`;
  }
  function resultHtml(r) {
    const f = r.flow, t = r.touched || {}, tb = r.table, share = (x) => (f.face ? pc((x / f.face) * 100, 1) : '—'), STEP = { conversion: '전환', buyback: '되사거나 상환' };
    const rows = [['주식으로 전환', f.conv], ['되사거나 상환', f.back], ['되산 뒤 다시 잔액에 든 것 (재매각, 또는 회사가 가진 사채를 잔액에 넣어 적음)', f.resold ? -f.resold : 0], ['남은 것', f.left],
      ['공시 없이 줄어든 것 (상환 · 전환 · 소각 가운데 무엇인지 모름)', f.gap]];
    const said = !tb ? '' : tb.balance == null ? `${esc(tb.date)} 정기보고서 미상환 표에서 이 회차 잔액을 읽지 못했습니다${tb.why ? ` — ${esc(tb.why)}` : ''}`
      : tb.seen === false ? `${esc(tb.date)} 정기보고서 미상환 표에 이 회차가 없습니다 — 잔액 0으로 봅니다` : `${esc(tb.date)} 정기보고서 미상환 표의 이 회차 잔액 ${won(tb.balance)}`;
    return `<p class="kfsay">${vpill(r.v)} ${esc(r.why)}</p>
      <div class="ivtwo"><div><div class="ivh">발행액 ${won(f.face)}이 간 곳</div><table class="bktable"><tr><th class="l">갈래</th><th>금액</th><th>비율</th></tr>
        ${rows.filter((x) => x[1] || x[0] === '남은 것').map(([k, x]) => `<tr><td class="l w">${k}</td><td>${won(x)}</td><td>${share(x)}</td></tr>`).join('')}</table>
        ${(f.steps || []).length ? `<ul class="lswhy">${f.steps.map((s) => `<li>${esc(s.date || '')} ${STEP[s.type] || ''} ${won(s.amount)} → 남은 것 ${won(s.left)}${s.resold ? ` (되산 사채 ${won(s.resold)}이 다시 잔액에 듦)` : ''}${s.why ? ` (${esc(s.why)})` : ''} — ${evA(S.evs, { rc: s.rc, t: '공시' })}</li>`).join('')}</ul>` : ''}
        ${(f.odd || []).length ? `<div class="ivh">쓰지 않은 공시 잔액</div><ul class="lswhy">${f.odd.map((o) => `<li>${esc(o.date || '')} ${esc(o.why)} — ${evA(S.evs, { rc: o.rc, t: '공시' })}</li>`).join('')}</ul>` : ''}
        ${tb ? `<p class="note">${said} — ${evA(S.evs, { rc: tb.rc, t: tb.title || '보고서' })}</p>` : ''}</div>
      <div><div class="ivh">주가와 전환가</div><p class="kfsay">${t.hit == null ? `전환할 수 있는 동안의 주가를 찾지 못했습니다.${r.px_why ? ` ${esc(r.px_why)}` : ''}` : t.hit ? `종가가 그날 전환가를 <b>${esc(t.date)}</b>에 처음 넘었습니다 (${num(t.close)}원 > ${num(t.strike)}원). 넘은 날은 ${fmt(t.days)}일입니다.` : '전환할 수 있는 동안 종가가 그날 전환가를 <b>한 번도 넘지 못했습니다</b>.'}</p>
        ${t.best ? `<p class="note">가장 높았던 날 ${esc(t.best[0])}: 종가가 그날 전환가의 ${pc(t.best[1] * 100, 0)} · 본 거래일 ${fmt(t.n)}일</p>` : ''}
        ${r.ret != null ? `<table class="bktable"><tr><th class="l">${esc(r.period[0])} → ${esc(r.period[1])}</th><th>등락률</th></tr><tr><td class="l">이 회사 주가</td><td>${sign(r.ret)}</td></tr><tr><td class="l">시장 — 상장된 시장의 지수</td><td>${sign(r.mkt)}</td></tr><tr class="kfmain"><td class="l">회사 몫 (판단에 쓰지 않음)</td><td>${sign(r.own)}</td></tr></table>` : ''}</div></div>
      ${(r.events || []).length ? `<div class="ivh">발행 뒤의 큰 공시</div><ul class="lswhy">${r.events.map((e) => `<li>${esc(e.date)} ${evA(S.evs, { rc: e.rc, t: e.title })}${e.unpaid ? ' <span class="bkpill bad">나쁨의 근거</span>' : e.late ? ' <span class="bkpill line0">만기 뒤 — 세지 않음</span>' : ''}</li>`).join('')}</ul>` : ''}
      <p class="note">결과 판정 ${fmt(r.rv || 1)}판 · 결과를 처음 가져온 시각 ${esc(at(r.first_at))} · 마지막으로 가져온 시각 ${esc(at(r.at))}</p>`;
  }
  function caseHtml(c) {
    const d = c.deal, j = c.judge, r = c.result, K = c.calls || {};
    const head = `<p class="kfsay">발행일 ${esc(d.issue)} · 발행액 ${won(d.face)} · 전환가 ${num(d.price)}원 · 만기 ${esc(d.maturity || '—')}${d.method ? ` · ${esc(d.method)}` : ''}</p>
      <p class="note">${evA(S.evs, { rc: d.rc, t: d.title || '발행결정' })}${d.first && d.first.rc !== d.rc ? ` · 처음 공시 ${evA(S.evs, { rc: d.first.rc, t: d.first.date })}` : ''}${(c.reports || []).map((x) => ` · ${evA(S.evs, { rc: x.rc, t: x.t })}`).join('')}</p>${lines(c.errs)}`;
    const judge = j ? `<div class="ivh">판단 <small>판단 규칙 ${fmt(j.ver)}판 · 기준표 ${fmt(j.score_ver)}판 · ${esc(at(j.at))}에 저장 · 지문 ${esc(j.hash || '')}</small></div>
      <p class="kfsay"><b>${esc(j.decision)}</b></p><ul class="ivjr">${j.rules.map((x) => `<li>${esc(x.say)}</li>`).join('')}</ul>
      ${c.out ? `<div class="alert warn">성적표에서 뺀 건입니다 — ${esc(c.out)}</div>` : ''}` : '<p class="note">판단을 저장하지 않은 기록입니다.</p>';
    const res = r ? resultHtml(r) : c.result_err ? `<div class="alert warn">결과를 가져오지 못했습니다 — ${esc(c.result_err.why)} (${esc(at(c.result_err.at))}). 30일이 지나면 그 달을 돌릴 때 다시 가져옵니다.</div>`
      : '<p class="note">결과는 아직 가져오지 않았습니다 — 그 달을 다시 돌리면 판단을 저장한 건부터 가져옵니다.</p>';
    return `${head}${judge}
      <div class="ivh">12개 항목 점수 <small>판단할 때 기준표 ${fmt(c.auto.ver)}판으로 매긴 0~10점 · 총점은 내지 않습니다</small> <button class="mini" data-rule="">기준표</button> <button class="mini" data-all="${esc(c.id)}">모두 펼치기</button></div>
      <div class="ivauto">${ivAuto(c)}</div>
      <div class="ivh">결과</div>${res}${c.seen ? `<p class="note">결과를 본 시각 ${esc(at(c.seen.at))} — ${esc(c.seen.why || '')}</p>` : ''}
      <p class="note">DART 호출: 판단 ${K.judge == null ? '—' : `${fmt(K.judge)}회`} · 결과 ${K.result == null ? '—' : `${fmt(K.result)}회`}</p>`;
  }
  async function caseLoad(id) {
    const el = $(`#ivC${id}`);
    if (!el) return;
    if (!S.cases[id]) {
      el.innerHTML = '<p class="note">여는 중…</p>';
      try { S.cases[id] = await ask(`/api/invest/case?id=${encodeURIComponent(id)}`); } catch (err) { el.innerHTML = `<div class="alert warn">기록을 열지 못했습니다 — ${esc(err.message)}</div>`; return; }
    }
    const now = $(`#ivC${id}`);
    if (now) now.innerHTML = caseHtml(S.cases[id]);
  }

  /* ---------------------------------------------------------------- 돌리기 — 한 건씩 판단해 저장하고, 판단을 저장한 건의 결과를 가져온다 */
  function runUi() {
    $('#ivRun').disabled = S.running; $('#ivYm').disabled = S.running;
    $('#ivStop').disabled = !S.running || S.stop; $('#ivStop').textContent = S.stop ? '멈추는 중…' : '멈춤';
  }
  function progDraw() {
    const R = S.run;
    if (!R) { $('#ivProg').innerHTML = ''; return; }
    const D = R.done || {}, secs = R.t1 && S.running ? ` ${fmt(Math.round((Date.now() - R.t1) / 1000))}초` : '';
    const li = (x) => (x.settle ? `<li><span class="muted">결과</span> ${esc(x.id)} → ${x.err ? `<span class="warnc">가져오지 못함</span> ${esc(x.err)}` : `${vpill(x.v)} <small>${esc(x.why)}</small>`} <em>DART ${fmt(x.calls)}회</em></li>`
      : x.id ? `<li><span class="muted">판단</span> ${esc(x.issue || '')} <b>${esc(x.name || '')}</b> → <b>${esc(x.decision || '')}</b> <small>${esc(x.line || '')}</small> <em>DART ${fmt(x.calls)}회</em></li>`
        : `<li><span class="muted">${esc(x.kind)}</span> ${evA(S.evs, { rc: x.rc, t: x.rc })} ${esc(x.skip)} <em>DART ${fmt(x.calls)}회</em></li>`);
    $('#ivProg').innerHTML = `<div class="card ivprog"><div class="cardhead"><span class="kicker">돌리기</span>${esc(R.ym)} <span class="muted">${R.n == null ? '' : `발행결정 ${fmt(R.n)}건 · 판단 ${fmt(D['판단'])} · 건너뜀 ${fmt(D['건너뜀'])} · 오류 ${fmt(D['오류'])} · 남은 ${fmt(R.left)}`}</span></div>
      <p class="kfsay">${esc(R.phase)}${secs}</p>
      ${R.quota ? '<div class="alert warn">오늘 DART 호출 한도에 걸렸습니다. 판단 중이던 건은 저장하지 않았습니다 — 내일 [돌리기]를 누르면 그 건부터 이어 갑니다.</div>' : ''}
      ${S.log.length ? `<ul class="ivlog">${S.log.map(li).join('')}</ul>` : ''}
      <p class="note">이번에 부른 DART: 판단 ${fmt(R.judge)}회 · 결과 ${fmt(R.result)}회${!S.running && R.left ? ` · 이 달에 남은 ${fmt(R.left)}건은 [돌리기]를 다시 누르면 이어 갑니다` : ''}</p></div>`;
  }
  async function run() {
    if (S.running) return;
    const ym = $('#ivYm').value;
    if (!/^\d{4}-\d{2}$/.test(ym)) { toast('달을 골라 주세요.', true); return; }
    const cap = S.rules.run[WEB ? 'web' : 'pc'], plan = () => ask(`/api/invest/plan?ym=${encodeURIComponent(ym)}`);
    S.running = true; S.stop = false; S.log = [];
    S.run = { ym, n: null, done: null, left: 0, judge: 0, result: 0, phase: '그 달의 발행결정 목록을 읽는 중…', t1: Date.now(), quota: false };
    runUi(); progDraw();
    const tick = setInterval(progDraw, 1000);
    const seen = (p) => Object.assign(S.run, { n: p.n, done: p.done, left: p.todo.length });
    try {
      let p = await plan();
      seen(p);
      const todo = p.todo.slice(0, cap);
      for (let i = 0; i < todo.length && !S.stop; i += 1) {
        Object.assign(S.run, { phase: `판단하는 중 — ${i + 1} / ${todo.length}번째 발행결정 (발행일까지의 공시와 시세를 모읍니다)`, t1: Date.now() }); progDraw();
        const r = await ask('/api/invest/step', { ym, rc: todo[i] });
        S.run.judge += r.calls || 0; S.log.push(r);
        p = await plan(); seen(p); progDraw();
      }
      const todo2 = S.stop ? [] : p.settle.slice(0, cap);
      for (let i = 0; i < todo2.length && !S.stop; i += 1) {
        Object.assign(S.run, { phase: `결과를 가져오는 중 — ${i + 1} / ${todo2.length}번째 (발행 뒤의 공시와 주가)`, t1: Date.now() }); progDraw();
        const r = await ask('/api/invest/settle', { id: todo2[i] });
        S.run.result += r.calls || 0; S.log.push({ ...r, settle: true }); progDraw();
      }
      S.run.phase = S.stop ? '멈췄습니다.' : todo.length || todo2.length ? '끝났습니다.' : '이 달에는 판단할 건도 결과를 가져올 건도 남지 않았습니다.';
    } catch (err) {
      if (err.quota) Object.assign(S.run, { quota: true, phase: '한도에 걸려 멈췄습니다.' });
      else { S.run.phase = `오류로 멈췄습니다 — ${err.message}`; toast(err.message, true, 7000); }
    } finally {
      clearInterval(tick); S.running = false; S.stop = false; S.run.t1 = 0; runUi();
      S.ym = ''; await boardLoad().catch((err) => toast(err.message, true, 7000));
      progDraw();
    }
  }

  /* ---------------------------------------------------------------- 옮기기 — 다른 PC · 브라우저와 기록을 주고받는다 */
  /* 파일은 받은 글 그대로 옮긴다 — 브라우저가 읽고 다시 쓰면 5000000000.0이 5000000000이 되어 글자가 바뀐다 */
  async function exportAll() {
    const r = await fetch('/api/invest/export');
    if (!r.ok) throw new Error('기록을 꺼내지 못했습니다.');
    const text = await r.text(), b = JSON.parse(text);
    const day = String(b.at || '').slice(0, 10).replace(/-/g, '');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([text], { type: 'application/json' }));
    a.download = `mezz-cases-${day}.json`;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    toast(`기록 ${fmt(b.cases.length)}건을 파일로 받았습니다.`);
  }
  function movedDraw(r) {
    const n = (x) => fmt(x.length);
    $('#ivMoved').innerHTML = `<div class="alert ${r.skipped.length || r.warn.length ? 'warn' : 'info'} ivmoved"><b>가져오기</b> 더함 ${n(r.added)}건 · 합침 ${n(r.merged)}건 · 같음 ${n(r.same)}건 · 들이지 않음 ${n(r.skipped)}건
      ${r.skipped.length ? `<ul>${r.skipped.map((x) => `<li>${esc(x.name || x.id)}${x.tm ? ` 제${esc(x.tm)}회` : ''} — ${esc(x.why)}</li>`).join('')}</ul>` : ''}
      ${r.warn.length ? `<ul>${r.warn.map((w) => `<li>${esc(w)}</li>`).join('')}</ul>` : ''}<button class="mini" data-movedclose="1">닫기</button></div>`;
  }
  async function importFile(file) {
    const text = await file.text();
    try { JSON.parse(text); } catch (err) { toast('JSON 파일이 아닙니다 — [내보내기]로 받은 파일을 고르세요.', true, 7000); return; }
    try {
      const res = await fetch('/api/invest/import', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{"bundle":' + text + '}' });
      const out = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(out.error || res.statusText);
      S.board = out.board; S.ym = ''; S.cases = {}; listDraw(); movedDraw(out.report);
      toast(`가져왔습니다 — 더함 ${fmt(out.report.added.length)}건 · 합침 ${fmt(out.report.merged.length)}건.`);
    } catch (err) { toast(err.message, true, 7000); }
  }

  /* ---------------------------------------------------------------- 누르는 것 */
  box.addEventListener('toggle', (e) => {
    const el = e.target;
    if (!el.classList || !el.classList.contains('ivrow')) return;
    const id = el.dataset.id;
    if (el.open) { S.open.add(id); caseLoad(id); } else S.open.delete(id);
  }, true);
  box.addEventListener('change', (e) => {
    if (e.target.id === 'ivBoardYm') { S.ym = e.target.value; boardLoad().catch((err) => toast(err.message, true, 7000)); }
  });
  box.addEventListener('click', (e) => {
    if (evClick(S.evs, e)) return;
    const b = e.target.closest('button');
    if (!b) return;
    const d = b.dataset;
    if (b.id === 'ivRun') run();
    else if (b.id === 'ivStop') { S.stop = true; runUi(); }
    else if (b.id === 'ivExport') exportAll().catch((err) => toast(err.message, true, 7000));
    else if (b.id === 'ivImport') { $('#ivFile').value = ''; $('#ivFile').click(); }
    else if (d.movedclose) $('#ivMoved').innerHTML = '';
    else if (d.all) {
      const xs = [...$(`#ivC${d.all}`).querySelectorAll('.ivitem')], all = xs.every((x) => x.open);
      xs.forEach((x) => { x.open = !all; }); b.textContent = all ? '모두 펼치기' : '모두 접기';
    } else if (d.rule != null) {
      const r = $('#ivRules'), t = $(d.rule ? `#ivR${d.rule}` : '#ivJudgeT');
      r.open = true; (t || r).scrollIntoView({ block: 'start', behavior: 'smooth' });
    }
  });
  $('#ivFile').addEventListener('change', (e) => { const f = e.target.files[0]; if (f) importFile(f); });

  (async () => {
    try {
      S.rules = await ask('/api/invest/rules'); rulesDraw();
      await boardLoad();
    } catch (err) {
      $('#ivBoard').innerHTML = WEB ? `<div class="alert warn">기록을 불러오지 못했습니다 — ${esc(err.message)}. 페이지를 새로 고친 뒤에도 같으면 이 사이트의 저장소(쿠키 및 사이트 데이터) 설정을 확인하세요.</div>`
        : `<div class="alert warn">기록을 불러오지 못했습니다 — ${esc(err.message)}. 대시보드를 다시 띄운 뒤에도 같으면 invest.py를 확인하세요.</div>`;
    }
  })();
}());

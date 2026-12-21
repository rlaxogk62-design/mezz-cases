/* ㉙ 투자 케이스 화면 — 자료 모으기·계산·저장은 invest.py. PC 대시보드와 별도 사이트(build_web.py --site=invest) 두 곳에서 쓴다.
 * 기록은 PC는 data/invest 폴더, 별도 사이트는 그 브라우저의 저장소에 두고, 둘 사이는 [내보내기] · [가져오기]로 옮긴다. 대시보드 웹판에는 싣지 않는다.
 * 흐름: 건 고르기 → 사실 칸(발행일까지 나온 공시와 시세)과 12개 항목 점수(기준표대로 0~10점) → 판단 적기(적고 싶을 때만) → [판단 고정] → AI 판단·결과·채점 → 놓친 것
 * 고정하기 전에는 발행일 뒤의 일을 이 화면에 쓰지 않는다 — 봉해 둔 것은 시각과 지문만 보인다.
 * $, esc, fmt, toast, api, bkFind, evA, evLi, evClick을 쓴다 (PC는 app.js, 별도 사이트는 site.js).
 */
'use strict';
(function () {
  const box = $('#invTab');
  if (!box || box.dataset.on) return;
  box.dataset.on = '1';
  const css = document.createElement('link');
  const WEB = !!window.CBR_WEB;
  css.rel = 'stylesheet'; css.href = WEB ? `css/invest.css?v=${(window.CBR_CONFIG || {}).version || ''}` : '/static/invest.css';
  document.head.appendChild(css);

  const get = (path) => api(`/api/invest/${path}`);
  const post = (path, body) => api(`/api/invest/${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  const S = { rules: null, list: null, c: null, evs: [], open: new Set(), ak: '', edit: '', way: 'month', found: null, arm: '', busy: false, pend: null, timer: 0, sending: null };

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
  const KIND = { CB: '전환사채', BW: '신주인수권부사채', EB: '교환사채' };
  const locked = () => !!(S.c && S.c.locked);
  const dis = () => (locked() ? ' disabled' : '');
  const evb = (ev, say) => (ev ? `<button class="evbtn evdoc" data-ev="${S.evs.push({ ev, say }) - 1}" title="누르면 원문 창에서 이 칸을 찾아 칠합니다">근거</button>` : '');

  box.innerHTML = `
  <section class="hero">
    <div class="eyebrow">메자닌 투자 · 케이스 기록</div>
    <h1>발행일에 알 수 있던 것만 보고 내린 투자 판단</h1>
    <p>전환사채 하나를 고르면 <b>발행일까지 나온 공시</b>와 그날까지의 주가·금리로 사실 칸을 채우고, 12개 항목을 정해 둔 <b>기준표대로 0~10점</b> 매깁니다. 판단과 확률은 적고 싶을 때만 적습니다.
      판단을 고정해야 <b>AI 판단과 실제 결과</b>가 열리고, 그때부터는 고칠 수 없습니다.</p>
    <div class="heroart" aria-hidden="true"><i class="main"></i><i class="inset"></i></div>
  </section>
  <div class="card"><div class="cardhead">내 기록 <span class="muted">${WEB ? '이 브라우저에만 저장합니다 — 브라우저 기록을 지우면 사라지니 가끔 내보내 두세요' : '이 PC의 대시보드 폴더에만 저장합니다'}</span>
    <span class="ivmove"><button class="mini" id="ivExport" title="기록 전부를 파일 하나로 받습니다 (봉해 둔 AI 판단 · 결과는 봉한 그대로)">내보내기</button><button class="mini" id="ivImport" title="내보낸 파일을 이 기록에 더합니다">가져오기</button></span>
    <input type="file" id="ivFile" accept=".json,application/json" hidden></div><div id="ivList"></div><div id="ivMoved"></div></div>
  <details class="card lsrules" id="ivPick"><summary><span class="kicker">새 건</span><span>전환사채 고르기</span></summary>
    <div class="ptseg"><button data-way="month" class="on">접수 순서로</button><button data-way="corp">회사 이름으로</button></div>
    <div class="bkform ivway" data-for="month"><label>발행결정 공시를 낸 달<input id="ivYm" type="month" value="2023-01" min="2016-01"></label></div>
    <div class="bkform ivway hidden" data-for="corp"><label class="grow">회사 이름 또는 종목코드<input id="ivName" placeholder="예: 회사A 또는 123456" autocomplete="off"></label></div>
    <div class="scbar"><button id="ivFind" class="primary alt">발행결정 찾기</button><span id="ivProg" class="muted"></span></div>
    <div class="note">결과가 좋았던 건만 고르지 않도록 접수 순서를 먼저 둡니다. 순서대로 볼 때의 이름은 그때 공시에 적힌 이름이고, 상장폐지된 회사도 들어갑니다.</div>
    <div id="ivFound"></div>
  </details>
  <details class="card lsrules" id="ivRules"><summary><span class="kicker">기준</span><span>무엇을 보고, 어떻게 셈하는지</span></summary><div id="ivRulesBody"></div></details>
  <div id="ivCase"></div>`;

  /* ---------------------------------------------------------------- 기준표 · 기록 목록 · 건 고르기 */
  /** 점수 기준표 한 항목 — 잴 것마다 구간과 점수, 출처. 상한은 그 아래 */
  const ruleRows = (i, s) => [...s.parts.map((p, n) => `<tr${n ? '' : ` id="ivR${i.no}"`}><td>${n ? '' : `<b>${esc(i.no)}. ${esc(i.name)}</b>`}</td><td data-h="잴 것">${esc(p.name)}</td>
      <td data-h="구간">${p.say.map((t, k) => `<span class="ivband">${esc(t)}<em>${fmt(p.bands[k][2])}</em></span>`).join('')}</td><td data-h="출처"><small>${esc(p.src)}</small></td></tr>`),
    ...s.caps.map((k) => `<tr class="ivcap"><td></td><td data-h="상한">상한 — ${esc(k.label)}</td><td data-h="구간"><span class="ivband">최대<em>${fmt(k.max)}</em></span></td><td data-h="출처"><small>${esc(k.src)}</small></td></tr>`)].join('');
  function rulesDraw() {
    const R = S.rules, A = R.auto;
    $('#ivRulesBody').innerHTML = `<p class="lsrules-say">${esc(R.note)}</p><div class="scroll"><table class="lsrule"><tr class="h"><th>묶음</th><th>항목</th><th>보는 것</th></tr>${R.items.map((i, n) => {
      const first = !n || R.items[n - 1].group !== i.group;
      return `<tr><td>${first ? `<b>${esc(i.group)}. ${esc(R.groups[i.group])}</b>` : ''}</td><td data-h="항목">${esc(i.no)}. ${esc(i.name)}${A.gate.includes(i.no) ? ` <small>${fmt(A.gate_low)}점 미만이면 ‘안 넣는다’에서 시작</small>` : ''}</td><td data-h="보는 것">${esc(i.what)}</td></tr>`;
    }).join('')}</table></div>
      <div class="ivh" id="ivRuleT">점수 기준표 <small>${fmt(A.ver)}판 · 잰 값이 위에서부터 처음 맞는 구간의 점수를 받습니다 · 항목 점수는 잰 것들의 평균</small></div>
      <div class="scroll"><table class="lsrule ivrule"><tr class="h"><th>항목</th><th>잴 것</th><th>구간과 점수</th><th>출처</th></tr>${R.items.map((i) => ruleRows(i, A.items[i.no])).join('')}</table></div><ul class="kfhow">${R.how.map(([t, x]) => `<li><b>${esc(t)}</b> — ${esc(x)}</li>`).join('')}</ul>
      <p class="lsrules-say">참고한 기사: ${R.src.map((x) => `<a class="link" target="_blank" rel="noopener" href="${esc(x.url)}">${esc(x.t)} ↗</a>`).join(' ')}</p>`;
  }
  const b2 = (v) => (v == null ? '—' : num(v, 2));
  function listDraw() {
    const o = S.list, s = o.sum, row = (r, k) => (r.score || []).find((x) => x.key === k);
    $('#ivList').innerHTML = (o.list.length ? `<div class="scroll"><table class="bktable ivlist"><tr><th class="l">회사 · 회차</th><th>발행일</th><th class="l">상태</th><th class="l">내 판단</th><th title="(확률 − 결과)², 0에 가까울수록 맞힌 것">전환가 넘음 점수</th><th title="(확률 − 결과)², 0에 가까울수록 맞힌 것">못 돌려받음 점수</th><th></th></tr>
      ${o.list.map((r) => `<tr${S.c && S.c.id === r.id ? ' class="on"' : ''}><td class="l"><b>${esc(r.name)}</b><small>제${esc(r.tm)}회 ${esc(KIND[r.kind] || r.kind)} · ${esc(r.id)}</small></td><td>${esc(r.issue)}</td>
        <td class="l">${r.locked ? `<span class="bkpill good">고정</span><small>${esc(at(r.locked))}</small>` : `<span class="bkpill warn">적는 중</span>${r.left ? `<small>빈칸 ${fmt(r.left)}개</small>` : ''}`}</td><td class="l">${esc(r.decide || '—')}</td>
        <td>${b2((row(r, 'p_up') || {}).b_mine)}</td><td>${b2((row(r, 'p_loss') || {}).b_mine)}</td><td><button class="mini" data-open="${esc(r.id)}">열기</button></td></tr>`).join('')}</table></div>`
      : '<p class="kfsay">아직 기록이 없습니다. 아래 ‘전환사채 고르기’에서 시작합니다.</p>')
      + (s.mine.n ? `<p class="note">채점된 예측 ${fmt(s.mine.n)}개의 평균 — 내 예측 ${b2(s.mine.avg)}${s.ai.n ? ` · AI ${b2(s.ai.avg)} (${fmt(s.ai.n)}개)` : ''}${s.base.n ? ` · 단순 예측 ${b2(s.base.avg)} (${fmt(s.base.n)}개)` : ''}. 0에 가까울수록 맞힌 것이고, 늘 50%라고 적으면 0.25입니다.</p>` : '')
      + (o.dropped.length ? `<details class="ivdrops"><summary>뺀 기록 ${fmt(o.dropped.length)}건</summary><ul>${o.dropped.map((d) => `<li>${esc(d.name)} 제${esc(d.tm)}회 (${esc(d.issue)}) — ${esc(d.why)} <span class="muted">${esc(at(d.at))}</span></li>`).join('')}</ul></details>` : '');
  }
  function foundDraw() {
    const f = S.found;
    if (!f) { $('#ivFound').innerHTML = ''; return; }
    if (!f.rows.length) { $('#ivFound').innerHTML = `<p class="kfsay">${f.ym ? '그 달에 낸 전환사채 발행결정이 없습니다.' : '이 회사의 전환사채 발행결정을 찾지 못했습니다.'}</p>`; return; }
    const M = !!f.ym;
    $('#ivFound').innerHTML = `<div class="scroll"><table class="bktable ivfound"><tr><th class="l">${M ? '접수일' : '결의일'}</th>${M ? '<th class="l">회사 (그때 이름)</th>' : ''}<th>회차</th><th>발행액</th><th>납입 예정일</th><th></th></tr>
      ${f.rows.map((r) => `<tr><td class="l">${esc(r.date || r.decided || '')}</td>${M ? `<td class="l">${esc(r.name || '')}${r.method ? `<small>${esc(r.method)}</small>` : ''}</td>` : ''}<td>${esc(r.tm || '')}</td><td>${won(r.amount)}</td><td>${esc(r.pay || '—')}</td><td><button class="mini" data-new="${esc(r.rc)}">이 건으로</button></td></tr>`).join('')}</table></div>
      ${M ? `<p class="note">그 달의 첫 공시 ${fmt(f.n)}건 가운데 ${fmt(f.skip + 1)}~${fmt(f.skip + f.rows.length)}번째입니다 (정정 공시와 코넥스는 빼고 셉니다).
        ${f.skip ? '<button class="mini" data-skip="-15">앞 15건</button>' : ''} ${f.skip + f.rows.length < f.n ? '<button class="mini" data-skip="15">다음 15건</button>' : ''}</p>` : ''}`;
  }
  /** 시간이 걸리는 일 — 초를 세어 보여 주고, 끝날 때까지 다시 누르지 못하게 */
  async function wait(el, say, fn) {
    if (S.busy) return undefined;
    S.busy = true;
    const t0 = Date.now(), tick = () => { if (el) el.textContent = `${say} ${Math.round((Date.now() - t0) / 1000)}초`; }, h = setInterval(tick, 1000);
    tick();
    try { return await fn(); } catch (e) { toast(e.message, true, 7000); return undefined; } finally { clearInterval(h); if (el) el.textContent = ''; S.busy = false; }
  }
  async function find(skip) {
    await wait($('#ivProg'), '공시 목록을 읽는 중…', async () => {
      if (S.way === 'month') S.found = await get(`month?ym=${encodeURIComponent($('#ivYm').value)}&skip=${skip || 0}`);
      else {
        const n = $('#ivName').value.trim();
        if (!n) throw new Error('회사 이름이나 종목코드를 넣어 주세요.');
        S.found = await get(`deals?corp=${(await bkFind(n)).corp_code}`);
      }
    });
    foundDraw();
  }
  async function listLoad() { S.list = await get('cases'); listDraw(); }
  async function open(id, go) {
    S.c = await get(`case?id=${encodeURIComponent(id)}`);
    S.edit = ''; S.arm = '';
    draw(); listDraw();
    if (go) { $('#ivPick').open = false; $('#ivRules').open = false; $('#ivCase').scrollIntoView({ block: 'start' }); }
  }

  /* ---------------------------------------------------------------- 저장 — 적는 대로 보내고, 화면은 다시 그리지 않는다 (글 쓰던 자리를 잃지 않게) */
  function put(part) {
    if (locked()) return;
    const p = S.pend || (S.pend = {});
    Object.entries(part).forEach(([k, v]) => { p[k] = k === 'why' || k === 'promise' ? { ...(p[k] || {}), ...v } : v; });
    clearTimeout(S.timer); S.timer = setTimeout(flush, 500);
    const el = $('#ivSaved'); if (el) el.textContent = '저장하는 중…';
  }
  async function flush() {
    clearTimeout(S.timer);
    if (S.sending) await S.sending;
    if (!S.pend) return;
    const mine = S.pend, id = S.c.id;
    S.pend = null;
    S.sending = post('save', { id, mine }).then((c) => { if (S.c && S.c.id === c.id) { S.c = c; side(); } }, (e) => { toast(`저장하지 못했습니다 — ${e.message}`, true, 7000); }).finally(() => { S.sending = null; });
    await S.sending;
  }
  /** 서버가 기록을 바꾸는 일 — 적던 글을 먼저 보내고, 돌아온 기록으로 다시 그린다 */
  async function act(name, body, el, say) {
    await flush();
    const run = async () => { S.c = await post(name, { id: S.c.id, ...(body || {}) }); draw(); return true; };
    const r = el ? await wait(el, say, run) : await run().catch((e) => { toast(e.message, true, 7000); });
    if (r) listLoad().catch(() => {});
    return r;
  }

  /* ---------------------------------------------------------------- 사실 줄 */
  function factRow(no, r) {
    const key = `${no}|${r.k}`, ch = S.c.checked[key], v = String(r.v || '');
    const body = v.length > 170 ? `<details class="ivlong"><summary>${esc(v.slice(0, 140))}…</summary><p>${esc(v)}</p></details>` : `<span class="v">${esc(v)}</span>`;
    const tag = ch ? `<span class="ivck ${ch.s}" title="${esc(`${ch.by} · ${at(ch.at)}`)}">${ch.s === 'ok' ? '원문과 같음' : '원문과 다름'}<i>${esc(ch.by)}</i></span>` : '';
    const btn = locked() ? tag : `<button class="evbtn" data-ck="${ch && ch.s === 'ok' ? '' : 'ok'}" data-key="${esc(key)}" title="원문을 열어 보고 같으면 누릅니다">${ch && ch.s === 'ok' ? '지우기' : '같음'}</button>${ch && ch.s === 'ok' ? '' : `<button class="evbtn" data-ck="${ch && ch.s === 'bad' ? '' : 'edit'}" data-key="${esc(key)}" title="다르면 원문의 값을 적어 둡니다">${ch && ch.s === 'bad' ? '지우기' : '다름'}</button>`}${tag}`;
    return `<tr${ch ? ` class="${ch.s}"` : ''}><th>${esc(r.k)}</th><td>${body}${r.note ? `<small>${esc(r.note)}</small>` : ''}${ch && ch.s === 'bad' ? `<small class="warnc">원문: ${esc(ch.v)}${ch.memo ? ` — ${esc(ch.memo)}` : ''}</small>` : ''}</td><td class="t">${evb(r.ev, r.k)}${btn}</td></tr>
      ${S.edit === key ? `<tr class="ivedit"><th></th><td colspan="2"><input id="ivBadV" placeholder="원문에 적힌 값" maxlength="300"><input id="ivBadM" placeholder="어디가 어떻게 다른지" maxlength="300"><button data-ckbad="${esc(key)}">적기</button><button data-ckno="1">닫기</button></td></tr>` : ''}`;
  }
  const facts = (no, rows) => (rows.length ? `<table class="ivfact">${rows.map((r) => factRow(no, r)).join('')}</table>` : '<p class="note">자동으로 채운 것이 없습니다.</p>');
  const miss = (xs) => ((xs || []).length ? `<ul class="ivmiss">${xs.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : '');
  /* ---------------------------------------------------------------- 점수 — 기준표대로 매긴 0~10점 (invest.auto_score) */
  const one = (v) => (v == null ? '—' : v.toFixed(1));
  const iname = (n) => `${n}. ${esc(S.rules.items.find((i) => i.no === n).name)}`;
  /** 접힌 줄의 막대 — 관문 항목이 기준 미만이면 빨강. 기준표가 바뀐 뒤면 새 판 점수를 옆에 작게 */
  function bar(no) {
    const A = S.c.auto, x = A.items[no], N = S.c.auto_now, nw = N && N.items[no];
    const now = nw && nw.score !== x.score ? `<small class="ivnew" title="기준표 ${fmt(N.ver)}판으로 매기면">새 판 ${nw.score == null ? '확인 못 함' : one(nw.score)}</small>` : '';
    if (x.score == null) return `<span class="bkpill warn" title="${esc(x.why || '')}">확인 못 함</span>${now}`;
    const red = S.rules.auto.gate.includes(no) && x.score < S.rules.auto.gate_low;
    return `<span class="ivbar${red ? ' bad' : ''}" aria-hidden="true"><i style="width:${x.score * 10}%"></i></span><b class="ivsc">${one(x.score)}</b>${x.cap ? '<small class="ivcapd">상한</small>' : ''}${now}`;
  }
  /** 펼친 항목의 점수 내역 — 잰 값 → 구간 → 점수, 평균하는 셈, 상한 */
  function autoT(no) {
    const x = S.c.auto.items[no], got = x.parts.filter((p) => p.pt != null);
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

  function items() {
    const { groups, items: all } = S.rules, m = S.c.mine;
    return Object.entries(groups).map(([g, name]) => `<div class="ivgrp">${esc(g)}. ${esc(name)}</div>${all.filter((i) => i.group === g).map((i) => {
      const f = S.c.facts[i.no] || { rows: [], miss: [] }, memo = (m.why || {})[i.no];
      return `<details class="ivitem" id="ivI${i.no}" data-no="${i.no}"${S.open.has(i.no) ? ' open' : ''}><summary><span class="no">${i.no}</span><b>${esc(i.name)}</b><span class="q">${esc(i.what)}</span><span class="g" data-sc="${i.no}">${bar(i.no)}</span></summary>
        <div class="ivbody"><div id="ivP${i.no}">${autoT(i.no)}</div>
          <div class="ivh">공시에서 옮긴 사실</div>${miss(f.miss)}${facts(i.no, f.rows)}${memo ? `<p class="note">예전에 적어 둔 메모: ${esc(memo)}</p>` : ''}</div></details>`;
    }).join('')}`).join('');
  }

  /* ---------------------------------------------------------------- 조건의 값 */
  const FIX = { 발행총액: ['발행총액', '원'], 최초전환가격: ['전환가', '원'], Refix최소: ['리픽싱 최저 전환가', '원'], Put연회수: ['Put을 한 해에 몇 번', '번'], Call연회수: ['Call을 한 해에 몇 번', '번'], 전환가조정연회수: ['전환가 조정을 한 해에 몇 번', '번'],
    표면이자율: ['표면이자율', '%'], 만기이자율: ['만기이자율', '%'], YTP: ['Put으로 돌려받는 이율 (YTP)', '%'], YTC: ['Call로 사 가는 이율 (YTC)', '%'], Call한도: ['Call 한도', '%'],
    만기일: ['만기일', '날짜'], Put초일: ['Put 시작일', '날짜'], Put말일: ['Put 마지막 날', '날짜'], Call초일: ['Call 시작일', '날짜'], Call말일: ['Call 마지막 날', '날짜'] };
  const fixShow = (k, v) => ((FIX[k] || [])[1] === '%' ? pc(v * 100, 3) : (FIX[k] || [])[1] === '날짜' ? v : `${num(v)}${(FIX[k] || ['', ''])[1]}`);
  const clause = (k) => (S.c.facts['8'].rows.find((r) => (/^(Put|YTP)/.test(k) ? /^Put/ : /^(Call|YTC)/.test(k) ? /^Call/ : /Refix|조정/.test(k) ? /리픽싱/ : /이자율/.test(k) ? /이자율/ : /발행액/).test(r.k)) || {}).ev;
  function value() {
    const v = S.c.facts.value, w = v.worth, L = v.loan, fx = Object.entries(v.fixed || {}), A = w && w.at_loan, P = ['일반사채', '전환권', 'Put', 'Call'];
    const at = A ? ` 회사가 실제로 내던 가장 높은 이자율(연 ${pc(A.rate, 2)})로 계산한 값은 발행액의 <b>${pc((A.total / w.face) * 100)}</b>입니다.` : '';
    const say = w && w.even != null
      ? `계산값이 발행액과 같아지는 할인율(본전 할인율)은 <b>연 ${pc(w.even)}</b>입니다.${L ? ` 회사가 그때 실제로 내던 이자율은 ${pc(L.min, 2)}${L.n > 1 ? `~${pc(L.rate, 2)}` : ''}입니다.` : ''}${at}`
      : w ? `${at} 본전 할인율은 나오지 않습니다 — ${esc(w.why)}.` : v.holes.length ? `계산하지 않았습니다. 원문에서 읽지 못한 조건이 있습니다: <b>${esc(v.holes.join(' · '))}</b>` : '계산하지 않았습니다.';
    const cell = (x) => `<td>${won(x)}<small>${pc((x / w.face) * 100)}</small></td>`;
    const parts = w && (w.parts || A) ? `<table class="bktable ivparts"><tr><th class="l">나눈 값 <small>발행액 ${won(w.face)}에 대한 비율</small></th>${w.parts ? `<th>본전 할인율<small>연 ${pc(w.even)}</small></th>` : ''}${A ? `<th>실제 이자율 가운데 가장 높은 것<small>연 ${pc(A.rate, 2)}</small></th>` : ''}</tr>
      ${P.map((k) => `<tr><td class="l">${k === 'Put' ? 'Put (먼저 돌려받을 권리)' : k === 'Call' ? 'Call (회사 쪽이 사 갈 권리)' : k}</td>${w.parts ? cell(w.parts[k]) : ''}${A ? cell(A.parts[k]) : ''}</tr>`).join('')}
      <tr class="kfmain"><td class="l">합</td>${w.parts ? cell(w.total) : ''}${A ? cell(A.total) : ''}</tr></table>` : '';
    const loans = L ? `<div class="ivh">회사가 그때 실제로 내던 이자율 <small>${esc(L.rep)}${L.scope ? ` ${esc(L.scope)}` : ''} · 이자율이 적힌 차입금 ${fmt(L.n)}줄</small> ${evb(L.ev, '차입이자율')}</div>
      <table class="bktable ivloans"><tr><th class="l">종류</th><th class="l">빌려준 곳</th><th>연 이자율</th><th>남은 금액</th></tr>${w && w.even != null ? [...L.items, { me: 1, rate: w.even }].sort((a, b) => b.rate - a.rate).map(loanRow).join('') : L.items.map(loanRow).join('')}</table>` : '';
    const K = S.c.deal.price;
    return `<p class="kfsay">${say}</p>${parts}
      ${v.holes.length && !locked() ? `<div class="ivfix"><div class="ivh">원문을 보고 직접 넣기 <small>기본값으로 채우지 않습니다. 원문에도 없으면 비워 두고 8번을 ‘확인 못 함’으로 둡니다</small></div>
        ${v.holes.map((k) => `<label>${esc((FIX[k] || [k])[0])}<span><input data-fix="${esc(k)}" placeholder="${(FIX[k] || [])[1] === '날짜' ? '2024-01-27' : ''}" autocomplete="off"><em>${esc((FIX[k] || ['', ''])[1])}</em>${evb(clause(k), (FIX[k] || [k])[0])}</span></label>`).join('')}<button id="ivFix">넣고 계산</button></div>` : ''}
      ${fx.length ? `<p class="note">직접 넣은 칸: ${fx.map(([k, x]) => `${esc((FIX[k] || [k])[0])} <b>${esc(fixShow(k, x))}</b>${locked() ? '' : ` <button class="mini" data-unfix="${esc(k)}">지우기</button>`}`).join(' · ')}</p>` : ''}
      ${loans}${miss((v.miss || []).filter((x) => !/^(원문에서 읽지 못한 조건|본전 할인율이 나오지)/.test(x)))}
      <dl class="ivin"><dt>발행일 종가</dt><dd>${v.S ? `${num(v.S, 0)}원 <small>${esc(v.S_date)} · 전환가 ${num(K)}원</small>` : '—'}</dd><dt>변동성</dt><dd>${v.sigma != null ? `${pc(v.sigma * 100)} <small>발행일까지 ${fmt(v.n_vol)}거래일</small>` : '—'}</dd><dt>무위험 이자율</dt><dd>${v.rf_T ? `${pc(v.rf_T.rate, 2)} <small>만기 ${num(v.rf_T.T, 1)}년에 맞춤</small>` : '—'}</dd></dl>
      <p class="note">${esc(v.src)} · ${esc(v.rf_src)} · 이항모형은 탭 ①과 같은 Temp 방식입니다.</p>
      <label class="ivtext">왜 이 조건을 줬을까<textarea data-text="cond_why" rows="4" maxlength="2000" placeholder="회사가 급했나, 투자자가 많이 받아 갔나 — 위 숫자로 까닭을 적습니다"${dis()}>${esc(S.c.mine.cond_why || '')}</textarea></label>
      <label class="ivtext">거꾸로 푸는 DCF <small>이익이 나는 회사이고 판단이 갈릴 때만</small><textarea data-text="growth" rows="2" maxlength="2000" placeholder="지금 시가총액이 맞으려면 이익이 해마다 몇 % 늘어야 하나"${dis()}>${esc(S.c.mine.growth || '')}</textarea></label>`;
  }
  const loanRow = (i) => (i.me ? `<tr class="kfmain"><td class="l" colspan="2">이 사채의 본전 할인율</td><td>${pc(i.rate)}</td><td></td></tr>`
    : `<tr><td class="l">${esc(i.kind || '—')}</td><td class="l">${esc(i.lender || '—')}</td><td>${esc(i.text || pc(i.rate, 2))}</td><td>${won(i.amount)}</td></tr>`);

  /* ---------------------------------------------------------------- 사업별 시장 환경 */
  const bizOf = () => { const m = S.c.mine.biz; return m && m.length ? m : (S.c.facts.market.biz || []).map((b) => ({ ...b })); };
  function mixSay(biz) {
    const xs = biz.filter((b) => b.share), none = xs.filter((b) => b.chg == null);
    if (!xs.length) return '매출 비중이 적힌 사업이 없습니다.';
    if (none.length) return `지수를 고르지 않은 사업이 있어 가중평균을 내지 않습니다: ${esc(none.map((b) => b.name).join(' · '))}`;
    const w = xs.reduce((s, b) => s + b.share, 0);
    return `매출 비중으로 가중한 등락률 <b>${sign(xs.reduce((s, b) => s + b.share * b.chg, 0) / w)}</b>${w < 99.5 ? ` — 매출의 ${pc(w, 0)}만 셌습니다` : ''}`;
  }
  function market() {
    const f = S.c.facts.market, biz = bizOf(), ab = S.c.mine.abroad || {};
    while (biz.length < 3) biz.push({});
    const TAGS = [['earn', '돈 버는 사업'], ['move', '주가를 움직이는 사업'], ['fund', '이번 자금이 들어가는 사업']];
    return `${miss(f.miss)}<div class="ivtwo"><div><div class="ivh">지수와 금리 <small>발행일까지 1년</small></div>${facts('시장', f.rows)}</div>
      <div><div class="ivh">사업 (최대 3개) <small>${f.kind ? `매출 비중은 ${esc(f.note)} (${esc(f.kind)})` : '매출 비중을 직접 적습니다'}</small> ${evb(f.ev, '사업별 매출')}</div>
      <div class="ivbizs">${biz.map((b, n) => `<div class="ivbiz" data-n="${n}"><div class="r"><input data-b="name" value="${esc(b.name || '')}" placeholder="사업 이름" aria-label="사업 이름" maxlength="60"${dis()}><span><input data-b="share" value="${b.share == null ? '' : esc(num(b.share, 1))}" placeholder="비중" aria-label="매출 비중 (%)"${dis()}><em>%</em></span></div>
        <div class="r"><input data-b="code" value="${esc(b.code || '')}" placeholder="업종지수 코드" aria-label="업종지수 코드" maxlength="20"${dis()}><button data-index="${n}"${dis()}>1년 등락 조회</button><span class="chg" data-chg="${b.chg == null ? '' : b.chg}" data-label="${esc(b.label || '')}">${b.chg == null ? '' : `${esc(b.label || b.code)} <b>${sign(b.chg)}</b>`}</span></div>
        <div class="r tags">${TAGS.map(([k, t]) => `<label><input type="checkbox" data-b="${k}"${b[k] ? ' checked' : ''}${dis()}>${t}</label>`).join('')}</div></div>`).join('')}</div>
      <p class="note" id="ivMix">${mixSay(biz)}</p>
      <p class="note">업종지수는 그 업종 ETF의 종목코드 6자리를 넣습니다. 지수는 KOSPI · KOSDAQ, 해외는 야후 코드(^SOX처럼)로 넣습니다. 거래소 업종지수를 날짜별로 받는 곳은 찾지 못했습니다.</p>
      <div class="ivh">해외 지표 하나</div><div class="ivbiz ab"><div class="r"><input id="ivAb" value="${esc(ab.code || '')}" placeholder="야후 코드" aria-label="해외 지표 코드" maxlength="20"${dis()}><button data-index="ab"${dis()}>1년 등락 조회</button><span class="chg" id="ivAbChg">${ab.chg == null ? '' : `${esc(ab.label || ab.code)} <b>${sign(ab.chg)}</b>`}</span></div></div></div></div>`;
  }
  function bizRead() {
    return [...box.querySelectorAll('.ivbiz[data-n]')].map((el) => {
      const g = (k) => el.querySelector(`[data-b="${k}"]`), c = el.querySelector('.chg'), sh = parseFloat(String(g('share').value).replace(/[,%]/g, ''));
      return { name: g('name').value.trim(), share: isNaN(sh) ? null : sh, code: g('code').value.trim(), label: c.dataset.label || '', chg: c.dataset.chg === '' ? null : +c.dataset.chg, earn: g('earn').checked, move: g('move').checked, fund: g('fund').checked };
    }).filter((b) => b.name || b.share || b.code);
  }

  /* ---------------------------------------------------------------- 약속 · 판단 */
  const ratioSay = () => {
    const r = S.c.ratio;
    return !r.seen ? '지켰는지 확인된 약속이 없습니다.' : r.ratio == null ? `확인된 약속이 ${r.seen}건이라 비율을 내지 않습니다 (3건부터). 지킨 것 ${r.kept}건.` : `확인된 약속 ${r.seen}건 가운데 <b>${r.kept}건을 지켰습니다 (${pc(r.ratio * 100, 0)})</b>`;
  };
  function promise() {
    const f = S.c.facts.promise, m = S.c.mine.promise || {}, MC = { 지킴: 'good', 어김: 'bad', 모름: 'line0' };
    return `<p class="kfsay" id="ivRatio">${ratioSay()}</p>${miss(f.miss)}${f.rows.length ? `<div class="scroll"><table class="bktable ivprom"><tr><th class="l">공시일</th><th class="l">약속한 것</th><th class="l">발행일까지 한 것</th><th class="l">공시로 본 표시</th><th class="l">내 표시</th></tr>
      ${f.rows.map((r) => `<tr><td class="l">${esc(r.date)}<small>${esc(r.kind)}</small></td><td class="l w">${esc(r.what)}</td><td class="l w">${esc(r.done)}${r.why ? `<small>${esc(r.why)}</small>` : ''} ${evb(r.ev, r.what)}</td><td class="l">${r.auto ? `<span class="bkpill ${MC[r.auto]}">${esc(r.auto)}</span>` : '<span class="muted">직접 판단</span>'}</td>
        <td class="l"><select data-prom="${esc(r.id)}" aria-label="내 표시"${dis()}><option value="">그대로</option>${S.rules.marks.map((x) => `<option${m[r.id] === x ? ' selected' : ''}>${x}</option>`).join('')}</select></td></tr>`).join('')}</table></div>` : ''}`;
  }
  function judge() {
    const m = S.c.mine, R = S.rules;
    const p = (k, t, s) => `<label>${t}<span><input data-p="${k}" inputmode="decimal" value="${m[k] == null ? '' : esc(num(m[k], 1))}"${dis()}><em>%</em></span><small>${s}</small></label>`;
    return `<div id="ivGate"></div><div class="ivh">점수가 가장 낮은 두 항목 <small>기준표대로 매긴 점수에서 저절로 고릅니다</small></div><div class="ivlow" id="ivLow"></div>
      <div class="ivh">판단 <small>적고 싶을 때만 — 비워 둬도 고정할 수 있습니다</small></div><div class="chips">${R.decide.map((x) => `<button class="chip${m.decide === x ? ' on' : ''}" data-decide="${esc(x)}"${dis()}>${esc(x)}</button>`).join('')}</div>
      <label class="ivtext${m.decide === R.decide[2] ? '' : ' hidden'}" id="ivTerms">어떤 조건이면 넣나<textarea data-text="terms" rows="2" maxlength="2000"${dis()}>${esc(m.terms || '')}</textarea></label>
      <div class="ivps">${p('p_up', '전환가를 한 번이라도 넘을 확률', '전환할 수 있는 동안 종가가 그날의 전환가를 하루라도 넘을 확률')}${p('p_loss', '돌려받지 못할 확률', '원금이나 이자를 제때 받지 못할 확률')}</div>
      <label class="ivtext">내가 틀린다면 이유는<textarea data-text="wrong" rows="3" maxlength="2000"${dis()}>${esc(m.wrong || '')}</textarea></label>
      <div id="ivLockBox"></div>`;
  }
  /** 적는 동안 바뀌는 곳만 — 점수(약속 표시로 7번이 바뀐다), 가장 낮은 두 항목, 빈칸, 약속 비율, 고정 단추 */
  function side() {
    const c = S.c, m = c.mine, R = S.rules, A = c.auto, key = JSON.stringify([A, c.auto_now]);
    if (key !== S.ak) {
      S.ak = key;
      R.items.forEach((i) => { const el = box.querySelector(`[data-sc="${i.no}"]`); if (el) el.innerHTML = bar(i.no); const t = $(`#ivP${i.no}`); if (t) t.innerHTML = autoT(i.no); });
    }
    $('#ivGate').innerHTML = A.gate.length ? `<div class="alert warn">관문 항목 가운데 ${fmt(R.auto.gate_low)}점 미만: ${A.gate.map((n) => `${iname(n)} ${one(A.items[n].score)}점`).join(' · ')}. ‘안 넣는다’에서 시작해, 그래도 넣을 까닭이 있으면 적습니다.</div>` : '';
    $('#ivLow').innerHTML = A.low.length ? A.low.map((n) => `<button class="mini" data-goto="${n}">${iname(n)} <b>${one(A.items[n].score)}</b></button>`).join('') : '<span class="muted">점수를 낸 항목이 없습니다.</span>';
    $('#ivRatio').innerHTML = ratioSay();
    $('#ivTerms').classList.toggle('hidden', m.decide !== R.decide[2]);
    $('#ivSaved').textContent = c.locked ? '' : c.saved ? `${at(c.saved)} 저장함` : '';
    const left = c.unfilled.length;
    $('#ivLockBox').innerHTML = c.locked ? `<div class="ivlocked"><b>${esc(at(c.locked.at))}에 고정한 판단입니다.</b> 지문 ${esc(c.locked.hash)}${c.tampered ? ' <span class="bkpill bad">지문이 다릅니다 — 고정한 뒤 파일이 바뀌었습니다</span>' : ` — 적은 글과 사실 칸${A.frozen ? `, 기준표 ${fmt(A.ver)}판 점수` : ''}가 그때 그대로입니다.`}</div>`
      : `${left ? `<div class="ivleft2"><b>빈칸 ${fmt(left)}개</b>${c.unfilled.map((x) => `<span>${esc(x)}</span>`).join('')}</div>` : ''}
        <div class="scbar"><button id="ivLock" class="primary alt"${left ? ' disabled' : ''}>${S.arm === 'lock' ? '한 번 더 누르면 고정합니다' : '판단 고정'}</button><span class="muted">${S.arm === 'lock' ? '고정하면 이 기록은 고치거나 뺄 수 없습니다.' : `지금 점수(기준표 ${fmt(A.ver)}판)와 적은 것이 함께 남고, AI 판단과 결과가 열립니다.`}</span></div>`;
  }

  /* ---------------------------------------------------------------- 고정한 뒤 */
  const lines = (t) => esc(t || '').replace(/\n/g, '<br>');
  function afterDraw() {
    const c = S.c, o = c.open || {}, ai = o.ai || c.after.ai, r = o.result, R = S.rules;
    const aiBox = ai ? `<p class="kfsay"><b>${esc(ai.decide || '판단 없음')}</b> · 전환가를 한 번이라도 넘을 확률 ${pc(ai.p_up, 0)} · 돌려받지 못할 확률 ${pc(ai.p_loss, 0)}</p><p class="ivai">${lines(ai.why)}</p>
        <p class="note">${o.ai ? `${esc(at(c.seal.ai.at))}에 봉해 둔 판단입니다 (지문 ${esc(c.seal.ai.hash)}).` : `고정한 뒤에 적은 판단입니다 (${esc(at(ai.at))}).`} 지난 건은 AI가 결과를 이미 알고 있을 수 있어 참고로만 봅니다.</p>`
      : `<p class="note">봉해 둔 AI 판단이 없습니다. 사실 칸을 복사해 AI에게 묻고 답을 적으면 나란히 채점합니다.</p><div class="scbar"><button id="ivAsk">물어볼 글 복사</button></div>
        <div class="ivps"><label>AI의 판단<span><select id="ivAiD"><option value="">고르기</option>${R.decide.map((x) => `<option>${esc(x)}</option>`).join('')}</select></span></label><label>전환가를 넘을 확률<span><input id="ivAiU" inputmode="decimal"><em>%</em></span></label><label>돌려받지 못할 확률<span><input id="ivAiL" inputmode="decimal"><em>%</em></span></label></div>
        <label class="ivtext">이유<textarea id="ivAiW" rows="4" maxlength="4000"></textarea></label><div class="scbar"><button id="ivAiSave">AI 판단 적기</button></div>`;
    return `<div class="card" id="ivS6"><div class="cardhead"><span class="kicker">6</span>AI 판단</div>${aiBox}</div>
      <div class="card" id="ivS7"><div class="cardhead"><span class="kicker">7</span>실제로 일어난 일</div>${r ? result(r) : '<p class="note">발행일 뒤의 공시와 주가를 모읍니다.</p><div class="scbar"><button id="ivResult" class="primary alt">결과 열기</button><span id="ivResProg" class="muted"></span></div>'}</div>
      ${r ? `<div class="card"><div class="cardhead"><span class="kicker">8</span>채점 <span class="muted">(확률 − 결과)² — 0에 가까울수록 맞힌 것</span></div>${scoreT()}</div>
      <div class="card"><div class="cardhead"><span class="kicker">9</span>놓친 것</div><label class="ivtext">발행일에 이미 나와 있었는데 못 본 것, 봤는데 가볍게 본 것<textarea id="ivMissed" rows="5" maxlength="4000">${esc(c.after.missed || '')}</textarea></label><div class="scbar"><button id="ivMissedSave">적기</button></div></div>` : ''}`;
  }
  function result(r) {
    const f = r.flow, t = r.touched, sh = S.c.after.share, share = (x) => (f.face ? pc((x / f.face) * 100, 1) : '—'), loss = S.c.after.loss == null ? r.loss : S.c.after.loss;
    const STEP = { conversion: '전환', buyback: '되사거나 상환' };
    return `<div class="ivtwo"><div><div class="ivh">발행액 ${won(f.face)}이 간 곳</div><table class="bktable"><tr><th class="l">갈래</th><th>금액</th><th>비율</th></tr>
        ${[['주식으로 전환', f.conv], ['되사거나 상환', f.back], ['남은 것', f.left], ['공시 없이 줄어든 것 (만기 상환인지 작은 전환인지 모름)', f.gap]].filter((x) => x[1] || x[0] === '남은 것').map(([k, x]) => `<tr><td class="l w">${k}</td><td>${won(x)}</td><td>${share(x)}</td></tr>`).join('')}</table>
        ${f.steps.length ? `<ul class="lswhy">${f.steps.map((s) => `<li>${esc(s.date || '')} ${STEP[s.type]} ${won(s.amount)} → 남은 것 ${won(s.left)}${s.why ? ` (${esc(s.why)})` : ''} — ${evA(S.evs, { rc: s.rc, t: '공시' })}</li>`).join('')}</ul>` : ''}
        ${r.table ? `<p class="note">${esc(r.table.date)} 정기보고서의 미상환 잔액 ${won(r.table.balance)} — ${evA(S.evs, { rc: r.table.rc, t: '보고서' })}</p>` : ''}</div>
      <div><div class="ivh">주가와 전환가</div><p class="kfsay">${t.hit == null ? `전환할 수 있는 동안의 주가를 찾지 못했습니다.${r.px_why ? ` ${esc(r.px_why)}` : ''}` : t.hit ? `종가가 전환가를 <b>${esc(t.date)}</b>에 처음 넘었습니다 (${num(t.close)}원 > ${num(t.strike)}원). 넘은 날은 ${fmt(t.days)}일입니다.` : `전환할 수 있는 동안 종가가 전환가를 <b>한 번도 넘지 못했습니다</b>.`}</p>
        ${t.best ? `<p class="note">가장 높았던 날 ${esc(t.best[0])}: 종가가 그날 전환가의 ${pc(t.best[1] * 100, 0)} · 본 거래일 ${fmt(t.n)}일</p>` : ''}
        ${r.ret != null ? `<table class="bktable"><tr><th class="l">${esc(r.period[0])} → ${esc(r.period[1])}</th><th>등락률</th></tr><tr><td class="l">이 회사 주가</td><td>${sign(r.ret)}</td></tr><tr><td class="l">시장${sh && sh.avg != null ? ' — 고른 업종지수의 매출 가중평균' : ' — 상장된 시장의 지수'}</td><td>${sign(sh && sh.avg != null ? sh.avg : r.mkt)}</td></tr><tr class="kfmain"><td class="l">회사 몫</td><td>${sign(sh && sh.avg != null ? sh.own : r.own)}</td></tr></table>${sh && sh.why ? `<p class="note">${esc(sh.why)} — 상장된 시장의 지수로 보았습니다.</p>` : ''}` : ''}</div></div>
      <div class="ivh">돌려받지 못했나</div><p class="kfsay">${loss === true ? '원금이나 이자를 제때 받지 못했습니다.' : loss === false ? '남은 원금이 없습니다.' : '공시만으로는 알 수 없습니다. 직접 확인한 뒤 고릅니다.'}</p>
      <div class="chips">${[[true, '돌려받지 못함'], [false, '돌려받음'], [null, '공시대로']].map(([v, n]) => `<button class="chip${(S.c.after.loss ?? null) === v ? ' on' : ''}" data-loss="${v}">${n}</button>`).join('')}</div>
      ${r.events.length ? `<div class="ivh">발행 뒤의 큰 공시</div><ul class="lswhy">${r.events.map((e) => `<li>${esc(e.date)} ${evA(S.evs, { rc: e.rc, t: e.title })}${e.unpaid ? ' <span class="bkpill bad">원리금 미지급</span>' : ''}</li>`).join('')}</ul>` : ''}
      <p class="note">${esc(r.at)}까지 모은 것입니다${S.c.seal.result ? ` (${esc(at(S.c.seal.result.at))}에 봉함, 지문 ${esc(S.c.seal.result.hash)})` : ''}.</p>`;
  }
  function scoreT() {
    const real = (x) => (x == null ? '아직 모름' : x ? '일어남' : '일어나지 않음'), two = (p, b) => `<td>${p == null ? '—' : pc(p, 0)}<small>${b == null ? '점수 없음' : `점수 ${b2(b)}`}</small></td>`;
    return `<div class="scroll"><table class="bktable"><tr><th class="l">예측</th><th>실제</th><th>나</th><th>AI</th><th>단순 예측</th></tr>${(S.c.score || []).map((r) => `<tr><td class="l w">${esc(r.name)}</td><td>${real(r.real)}</td>${two(r.mine, r.b_mine)}${two(r.ai, r.b_ai)}${two(r.base, r.b_base)}</tr>`).join('')}</table></div>
      <p class="note">한 건으로는 실력과 운을 가를 수 없습니다. 기록이 쌓인 뒤의 평균을 봅니다.</p>`;
  }
  function askText() {
    const c = S.c, R = S.rules, out = [`아래는 전환사채 한 건의 발행 당시 자료입니다. 모두 ${c.deal.issue}까지 나온 공시와 시세입니다.`, '이 회사의 발행일 뒤 일을 이미 알고 있으면 그렇다고 먼저 적고, 그 지식은 쓰지 마세요.', '',
      `${c.corp.name} 제${c.deal.tm}회 ${KIND[c.deal.kind] || c.deal.kind} · 발행액 ${won(c.deal.face)} · 전환가 ${num(c.deal.price)}원 · 만기 ${c.deal.maturity}`];
    const rows = (f) => { f.rows.forEach((r) => out.push(`- ${r.k}: ${r.v}${r.note ? ` (${r.note})` : ''}`)); (f.miss || []).forEach((x) => out.push(`- 확인 못 함: ${x}`)); };
    R.items.forEach((i) => { out.push('', `[${i.no}. ${i.name}] ${i.what}`); rows(c.facts[i.no]); });
    const w = c.facts.value.worth;
    out.push('', '[조건의 값]', w && w.even != null ? `- 본전 할인율 연 ${pc(w.even)}` : `- ${w ? w.why : `계산하지 않음: ${c.facts.value.holes.join(' · ')}`}`);
    if (w && w.at_loan) out.push(`- 회사가 실제로 내던 가장 높은 이자율(연 ${pc(w.at_loan.rate, 2)})로 계산한 값은 발행액의 ${pc((w.at_loan.total / w.face) * 100)}`);
    out.push('', '[시장 환경]'); rows(c.facts.market);
    out.push('', '[약속]'); c.facts.promise.rows.forEach((r) => out.push(`- ${r.date} ${r.what} → ${r.done}${r.auto ? ` (${r.auto})` : ''}`));
    out.push('', '답할 것', `1. ${R.decide.join(' / ')} 가운데 하나`, '2. 전환할 수 있는 동안 종가가 전환가를 한 번이라도 넘을 확률 (%)', '3. 원금이나 이자를 돌려받지 못할 확률 (%)', '4. 까닭 (다섯 줄 안)');
    return out.join('\n');
  }

  /* ---------------------------------------------------------------- 기록 하나 */
  function head() {
    const c = S.c, d = c.deal, s = c.seal, seal = (k, t) => `<span>${t} ${s[k] ? `<b>${esc(at(s[k].at))}에 봉해 둠</b> <small>지문 ${esc(s[k].hash)}</small>` : '<b>아직 없음</b>'}</span>`;
    const keys = Object.entries(c.facts).flatMap(([no, f]) => (/^\d+$/.test(no) ? f.rows.map((r) => `${no}|${r.k}`) : no === 'market' ? f.rows.map((r) => `시장|${r.k}`) : [])), seen = keys.filter((k) => c.checked[k]).length;
    return `<div class="card ivhead"><div class="cardhead"><span class="kicker">${esc(c.id)}</span><span>${esc(c.corp.name)} 제${esc(d.tm)}회 ${esc(KIND[d.kind] || d.kind)}</span><span class="bkpill ${c.locked ? 'good' : 'warn'}">${c.locked ? '고정' : '적는 중'}</span><span class="muted" id="ivSaved"></span></div>
      <p class="kfsay">발행일 ${esc(d.issue)} · 발행액 ${won(d.face)} · 전환가 ${num(d.price)}원 · 만기 ${esc(d.maturity || '—')}${d.method ? ` · ${esc(d.method)}` : ''}</p>
      <p class="note">${evA(S.evs, { rc: d.rc, t: d.title })}${d.first && d.first.rc !== d.rc ? ` · 처음 공시 ${evA(S.evs, { rc: d.first.rc, t: d.first.date })} 발행액 ${won(d.first.amount)}` : ''}${(c.reports || []).map((r) => ` · ${evA(S.evs, { rc: r.rc, t: r.t })}`).join('')}</p>
      <div class="ivseal">${seal('ai', 'AI 판단')}${seal('result', '실제 결과')}<span>원문과 맞춰 본 칸 <b>${fmt(seen)} / ${fmt(keys.length)}</b></span></div>
      ${c.locked ? '' : `<p class="note">원문은 ‘근거’로만 여세요. DART나 네이버에서 회사를 찾으면 발행일 뒤의 일이 보입니다.</p>`}${miss(c.errs)}
      <div class="chips ivnav">${[['ivS1', '회사 12개'], ['ivS2', '조건의 값'], ['ivS3', '시장 환경'], ['ivS4', '약속'], ['ivS5', '내 판단'], ...(c.locked ? [['ivS6', 'AI 판단'], ['ivS7', '결과']] : [])].map(([id, t]) => `<button class="chip" data-nav="${id}">${t}</button>`).join('')}</div>
      ${c.locked ? '' : `<div class="scbar"><button id="ivAgain" title="적은 글과 원문 확인 표시는 그대로 두고 사실 칸만 다시 채웁니다">사실 다시 모으기</button><button id="ivDrop">이 기록 빼기</button><span id="ivAgainProg" class="muted"></span></div>
        ${S.arm === 'drop' ? '<div class="ivdrop"><input id="ivDropWhy" placeholder="빼는 까닭 (예: 평가를 맡았던 회사)" maxlength="200"><button id="ivDropGo">빼기</button><button data-disarm="1">닫기</button></div>' : ''}`}</div>`;
  }
  function draw() {
    if (!S.c || !S.rules) return;
    S.evs = [];
    const all = S.rules.items.every((i) => S.open.has(i.no)), A = S.c.auto, N = S.c.auto_now;
    const say = A.frozen ? `고정할 때 매긴 점수 — 기준표 ${fmt(A.ver)}판` : locked() ? `점수가 없던 때 고정한 기록 — 지금 기준표 ${fmt(A.ver)}판으로 매긴 점수` : `기준표 ${fmt(A.ver)}판으로 매긴 0~10점`;
    const note = `${A.why ? `<div class="alert warn">${esc(A.why)}</div>` : ''}${N ? `<div class="alert info">기준표가 ${fmt(N.ver)}판으로 바뀌었습니다. 막대는 고정할 때의 ${fmt(A.ver)}판 점수이고, ${fmt(N.ver)}판으로 매긴 점수는 옆에 작게 적었습니다.</div>` : ''}`;
    $('#ivCase').innerHTML = `${head()}
      <div class="card" id="ivS1"><div class="cardhead"><span class="kicker">1</span>회사 12개 항목 <span class="muted">${say}. 총점은 내지 않습니다</span><button class="mini" data-rule="">기준표</button><button class="mini" id="ivAll">${all ? '모두 접기' : '모두 펼치기'}</button></div><div id="ivAuto">${note}</div>${items()}</div>
      <div class="card" id="ivS2"><div class="cardhead"><span class="kicker">2</span>조건의 값</div>${value()}</div>
      <div class="card" id="ivS3"><div class="cardhead"><span class="kicker">3</span>사업별 시장 환경</div>${market()}</div>
      <div class="card" id="ivS4"><div class="cardhead"><span class="kicker">4</span>약속을 지킨 비율 <span class="muted">자금 사용 · 납입 일정 · 실적 전망 · 시설투자</span></div>${promise()}</div>
      <div class="card" id="ivS5"><div class="cardhead"><span class="kicker">5</span>내 판단</div>${judge()}</div>${locked() ? afterDraw() : ''}`;
    S.ak = JSON.stringify([A, N]);
    side();
  }

  /* ---------------------------------------------------------------- 누르고 적는 것 */
  box.addEventListener('toggle', (e) => {
    const no = e.target.dataset && e.target.dataset.no;
    if (no) { if (e.target.open) S.open.add(no); else S.open.delete(no); }
  }, true);
  box.addEventListener('input', (e) => {
    const t = e.target, d = t.dataset;
    if (!S.c || locked()) return;
    if (d.text) put({ [d.text]: t.value });
    else if (d.p) {
      const v = t.value.trim().replace('%', ''), bad = v !== '' && !(+v >= 0 && +v <= 100);
      t.classList.toggle('bad', bad);
      if (!bad) put({ [d.p]: v === '' ? null : +v });
    } else if (d.prom) put({ promise: { [d.prom]: t.value } });
    else if (d.b) {
      if (d.b === 'code') { const c = t.closest('.ivbiz').querySelector('.chg'); c.dataset.chg = ''; c.dataset.label = ''; c.innerHTML = ''; }
      const biz = bizRead(); put({ biz }); $('#ivMix').innerHTML = mixSay(biz);
    } else if (t.id === 'ivAb') { $('#ivAbChg').innerHTML = ''; put({ abroad: { code: t.value.trim() } }); }
  });
  async function index(n, btn) {
    const ab = n === 'ab', inp = ab ? $('#ivAb') : btn.closest('.ivbiz').querySelector('[data-b="code"]'), out = ab ? $('#ivAbChg') : btn.closest('.ivbiz').querySelector('.chg'), code = inp.value.trim();
    if (!code) { toast('지수나 ETF의 코드를 넣어 주세요.', true); return; }
    const r = await wait(out, '시세를 받는 중…', () => post('index', { code, issue: S.c.deal.issue }));
    if (!r) return;
    out.innerHTML = `${esc(r.label)} <b>${sign(r.chg)}</b> <small>${esc(r.d_old)} → ${esc(r.d_now)}</small>`;
    if (ab) put({ abroad: { code, label: r.label, chg: r.chg } });
    else { out.dataset.chg = r.chg; out.dataset.label = r.label; const biz = bizRead(); put({ biz }); $('#ivMix').innerHTML = mixSay(biz); }
  }
  /* ---------------------------------------------------------------- 옮기기 — 다른 PC · 브라우저와 기록을 주고받는다 */
  /* 파일은 받은 글 그대로 옮긴다 — 브라우저가 읽고 다시 쓰면 5000000000.0이 5000000000이 되어 글자가 바뀐다 */
  async function exportAll() {
    await flush();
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
    $('#ivMoved').innerHTML = `<div class="alert ${r.skipped.length || r.warn.length ? 'warn' : 'info'} ivmoved"><b>가져오기</b> 더함 ${n(r.added)}건 · 바꿈 ${n(r.replaced)}건 · 같음 ${n(r.same)}건 · 들이지 않음 ${n(r.skipped)}건
      ${r.skipped.length ? `<ul>${r.skipped.map((x) => `<li>${esc(x.name || x.id)}${x.tm ? ` 제${esc(x.tm)}회` : ''} — ${esc(x.why)}</li>`).join('')}</ul>` : ''}
      ${r.warn.length ? `<ul>${r.warn.map((w) => `<li>${esc(w)}</li>`).join('')}</ul>` : ''}<button class="mini" data-movedclose="1">닫기</button></div>`;
  }
  async function importFile(file) {
    const text = await file.text();
    try { JSON.parse(text); } catch (err) { toast('JSON 파일이 아닙니다 — [내보내기]로 받은 파일을 고르세요.', true, 7000); return; }
    await flush();
    try {
      const r = await api('/api/invest/import', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{"bundle":' + text + '}' });
      S.list = r.cases; listDraw(); movedDraw(r.report);
      if (S.c && r.report.replaced.includes(S.c.id)) await open(S.c.id);
      toast(`가져왔습니다 — 더함 ${fmt(r.report.added.length)}건 · 바꿈 ${fmt(r.report.replaced.length)}건.`);
    } catch (err) { toast(err.message, true, 7000); }
  }
  async function copy(text) {
    try { await navigator.clipboard.writeText(text); } catch (err) {
      const t = document.createElement('textarea'); t.value = text; document.body.appendChild(t); t.select(); document.execCommand('copy'); t.remove();
    }
    toast('복사했습니다. AI의 답을 아래 칸에 적으면 됩니다.');
  }
  box.addEventListener('click', async (e) => {
    if (evClick(S.evs, e)) return;
    const b = e.target.closest('button');
    if (!b) return;
    const d = b.dataset, c = S.c;
    if (b.id === 'ivExport') { exportAll().catch((err) => toast(err.message, true, 7000)); return; }
    if (b.id === 'ivImport') { $('#ivFile').value = ''; $('#ivFile').click(); return; }
    if (d.movedclose) { $('#ivMoved').innerHTML = ''; return; }
    if (d.way) {
      S.way = d.way; S.found = null; foundDraw();
      box.querySelectorAll('[data-way]').forEach((x) => x.classList.toggle('on', x === b));
      box.querySelectorAll('.ivway').forEach((x) => x.classList.toggle('hidden', x.dataset.for !== S.way));
    } else if (b.id === 'ivFind') find(0);
    else if (d.skip) find(S.found.skip + +d.skip);
    else if (d.new) {
      const r = await wait($('#ivProg'), '발행일까지의 공시와 시세를 모으는 중…', () => post('new', { rc: d.new }));
      if (r) { await listLoad(); await open(r.id, true); }
    } else if (d.open) { await flush(); open(d.open, true).catch((err) => toast(err.message, true)); }
    else if (d.nav) $(`#${d.nav}`).scrollIntoView({ block: 'start', behavior: 'smooth' });
    else if (d.goto) { S.open.add(d.goto); const el = $(`#ivI${d.goto}`); el.open = true; el.scrollIntoView({ block: 'center' }); }
    else if (b.id === 'ivAll') { const all = S.rules.items.every((i) => S.open.has(i.no)); S.open = new Set(all ? [] : S.rules.items.map((i) => i.no)); box.querySelectorAll('.ivitem').forEach((x) => { x.open = !all; }); b.textContent = all ? '모두 펼치기' : '모두 접기'; }
    else if (d.rule != null) {
      const r = $('#ivRules'), t = $(d.rule ? `#ivR${d.rule}` : '#ivRuleT');
      r.open = true; (t || r).scrollIntoView({ block: 'start', behavior: 'smooth' });
    } else if (d.decide) {
      const now = S.pend && 'decide' in S.pend ? S.pend.decide : c.mine.decide, v = now === d.decide ? '' : d.decide;
      b.parentNode.querySelectorAll('.chip').forEach((x) => x.classList.toggle('on', x.dataset.decide === v));
      put({ decide: v }); $('#ivTerms').classList.toggle('hidden', v !== S.rules.decide[2]);
    } else if (d.ck != null) {
      if (d.ck === 'edit') { await flush(); S.edit = d.key; draw(); const i = $('#ivBadV'); if (i) i.focus(); } else { S.edit = ''; act('check', { key: d.key, state: d.ck }); }
    } else if (d.ckbad) { const v = $('#ivBadV').value.trim(); if (!v) { toast('원문에 적힌 값을 적어 주세요.', true); return; } const memo = $('#ivBadM').value; S.edit = ''; act('check', { key: d.ckbad, state: 'bad', value: v, memo }); }
    else if (d.ckno) { await flush(); S.edit = ''; draw(); }
    else if (b.id === 'ivFix') {
      const fixed = { ...(c.facts.value.fixed || {}) };
      box.querySelectorAll('[data-fix]').forEach((x) => { const v = x.value.trim().replace('%', ''); if (v !== '') fixed[x.dataset.fix] = (FIX[x.dataset.fix] || [])[1] === '%' && !isNaN(+v) ? +v / 100 : v; });
      act('fix', { fixed });
    } else if (d.unfix) act('fix', { fixed: { [d.unfix]: '' } });
    else if (d.index) index(d.index, b);
    else if (b.id === 'ivLock') {
      if (S.arm !== 'lock') { await flush(); S.arm = 'lock'; side(); setTimeout(() => { if (S.arm === 'lock') { S.arm = ''; if (!locked()) side(); } }, 8000); return; }
      S.arm = '';
      if (await act('lock')) { toast('판단을 고정했습니다.'); const x = $('#ivS6'); if (x) x.scrollIntoView({ block: 'start' }); }
    } else if (b.id === 'ivAgain') act('again', {}, $('#ivAgainProg'), '발행일까지의 공시와 시세를 다시 모으는 중…');
    else if (b.id === 'ivDrop') { await flush(); S.arm = 'drop'; draw(); $('#ivDropWhy').focus(); }
    else if (d.disarm) { await flush(); S.arm = ''; draw(); }
    else if (b.id === 'ivDropGo') {
      try { S.list = await post('drop', { id: c.id, why: $('#ivDropWhy').value }); S.c = null; S.pend = null; S.arm = ''; $('#ivCase').innerHTML = ''; listDraw(); toast('기록을 뺐습니다.'); } catch (err) { toast(err.message, true); }
    } else if (b.id === 'ivResult') act('result', {}, $('#ivResProg'), '발행일 뒤의 공시와 주가를 모으는 중…');
    else if (d.loss) act('after', { after: { loss: d.loss === 'null' ? null : d.loss === 'true' } });
    else if (b.id === 'ivMissedSave') { if (await act('after', { after: { missed: $('#ivMissed').value } })) toast('적었습니다.'); }
    else if (b.id === 'ivAsk') copy(askText());
    else if (b.id === 'ivAiSave') {
      const v = { decide: $('#ivAiD').value, p_up: $('#ivAiU').value, p_loss: $('#ivAiL').value, why: $('#ivAiW').value };
      if (!v.decide || v.p_up === '' || v.p_loss === '') { toast('AI의 판단과 확률 두 개를 모두 넣어 주세요.', true); return; }
      act('after', { after: { ai: v } });
    }
  });
  $('#ivName').addEventListener('keydown', (e) => { if (e.key === 'Enter') find(0); });
  $('#ivFile').addEventListener('change', (e) => { const f = e.target.files[0]; if (f) importFile(f); });
  if (WEB) {         // 브라우저 안 파이썬에는 sendBeacon이 닿지 않는다 — 창을 가릴 때 보내고, 보내는 중에 닫으려 하면 붙잡는다
    document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') flush(); });
    window.addEventListener('beforeunload', (e) => { if (S.pend || S.sending) { flush(); e.preventDefault(); e.returnValue = ''; } });
  } else window.addEventListener('beforeunload', () => { if (S.pend && S.c) navigator.sendBeacon('/api/invest/save', JSON.stringify({ id: S.c.id, mine: S.pend })); });

  (async () => {
    try {
      S.rules = await get('rules'); rulesDraw();
      await listLoad();
      $('#ivPick').open = !S.list.list.length;
      if (S.list.list.length === 1) await open(S.list.list[0].id).catch((err) => toast(`기록을 열지 못했습니다 — ${err.message}`, true, 7000));      // 한 건이 깨져도 목록은 둔다
    } catch (err) { $('#ivList').innerHTML = WEB ? `<div class="alert warn">기록을 불러오지 못했습니다 — ${esc(err.message)}. 페이지를 새로 고친 뒤에도 같으면 이 사이트의 저장소(쿠키 및 사이트 데이터) 설정을 확인하세요.</div>` : `<div class="alert warn">기록을 불러오지 못했습니다 — ${esc(err.message)}. 대시보드를 다시 띄운 뒤에도 같으면 invest.py를 확인하세요.</div>`; }
  })();
}());

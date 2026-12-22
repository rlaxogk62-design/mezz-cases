/* ㉙ 투자 케이스 사이트의 브라우저 안 파이썬(Pyodide) 작업자 — 대시보드와 같은 파이썬 코드(invest · dart …)를 그대로 돌린다.
 * 기록 폴더(/app/data/invest)는 이 브라우저의 저장소(IndexedDB)에 둔다: 시작할 때 읽어 오고, 기록을 바꾸는 요청(POST /api/invest/… · 달 목록을 저장하는 GET plan)마다 다시 쓴다.
 * PY_FILES는 빌드(build_web.py --site=invest)가 invest.py가 쓰는 모듈로 채운다. */
const PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v0.26.4/full/';
importScripts(PYODIDE + 'pyodide.js');
const PY_FILES = ['balance.py', 'dart.py', 'engine.py', 'focus.py', 'funds.py', 'invest.py', 'kfin.py', 'listing.py', 'market.py', 'notes.py', 'onboard.py', 'pubrate.py', 'repay.py', 'screen.py', 'segment.py', 'api.py', 'boot.py'];
const HOME = '/app/data/invest';

// 파이썬 쪽 requests 대용이 부르는 동기 GET (작업자 안에서는 동기 XHR을 쓸 수 있다)
self.syncGet = (url) => {
  const x = new XMLHttpRequest();
  x.open('GET', url, false);
  x.responseType = 'arraybuffer';
  try { x.send(); } catch (e) { return [0, new Uint8Array(0), '']; }
  return [x.status, new Uint8Array(x.response || new ArrayBuffer(0)), x.getResponseHeader('content-type') || ''];
};

const say = (text) => postMessage({ type: 'status', text });
let py, boot, keep = false, saving = Promise.resolve();
const syncfs = (load) => new Promise((res, rej) => py.FS.syncfs(load, (err) => (err ? rej(err) : res())));
const persist = () => (saving = saving.catch(() => {}).then(() => syncfs(false)));      // 하나씩 차례로 쓴다

async function start(proxy) {
  say('파이썬 엔진 내려받는 중…');
  py = await loadPyodide({ indexURL: PYODIDE });
  say('기록과 코드 불러오는 중…');
  py.FS.mkdirTree('/app/data/cache');
  py.FS.mkdirTree(HOME);
  try {                                      // 사생활 보호 창 등 저장소를 쓸 수 없는 브라우저면 이 창 안에서만 기억한다
    py.FS.mount(py.FS.filesystems.IDBFS, {}, HOME);
    await syncfs(true);
    keep = true;
  } catch (e) { keep = false; }
  const v = self.location.search;            // 캐시 무효화용 버전 꼬리표
  await Promise.all(PY_FILES.map(async (f) => {
    const r = await fetch('../py/' + f + v);
    if (!r.ok) throw new Error(f + ' 불러오기 실패');
    py.FS.writeFile('/app/' + f, await r.text());
  }));
  const corps = await fetch('../data/corps.json' + v);
  py.FS.writeFile('/app/data/corps.json', new Uint8Array(await corps.arrayBuffer()));
  py.runPython("import sys; sys.path.insert(0, '/app'); import boot");
  boot = py.pyimport('boot');
  boot.set_proxy(proxy || '');
  say('');
  postMessage({ type: 'ready' });
  // 비상장사 목록(약 4MB)은 엔진이 준비된 뒤 받아 검색 목록에 더한다
  try {
    const u = await fetch('../data/corps_unlisted.json' + v);
    if (u.ok) boot.add_corps(await u.text());
  } catch (e) { /* 상장사 검색은 그대로 된다 */ }
  if (!keep) say('이 브라우저에는 기록이 남지 않습니다 — 창을 닫기 전에 [내보내기]로 받아 두세요');
}

let ready = null;
onmessage = async (e) => {
  const m = e.data;
  try {
    if (m.type === 'boot') {
      ready = start(m.proxy);
      await ready;
      return;
    }
    if (!ready) throw new Error('엔진이 아직 시작되지 않았습니다.');
    await ready;
    if (m.type === 'proxy') { boot.set_proxy(m.proxy || ''); postMessage({ id: m.id, ok: true }); return; }
    if (m.type === 'route') {
      const out = boot.handle(m.method, m.path, m.query || '', m.body || null);
      const [status, data, ctype, headers] = out.toJs();
      out.destroy();
      const bytes = data.toJs ? data.toJs() : data;
      if (keep && (m.method === 'POST' || m.path === '/api/invest/plan') && m.path.startsWith('/api/invest/')) {      // plan은 처음 부를 때 그 달 목록을 저장한다
        try { await persist(); } catch (err) {
          postMessage({ id: m.id, error: '기록을 이 브라우저의 저장소에 쓰지 못했습니다 — 저장 공간이나 사생활 보호 설정을 확인하세요.' });
          return;
        }
      }
      postMessage({ id: m.id, status, data: bytes, ctype, headers });
    }
  } catch (err) {
    if (m.type === 'boot') postMessage({ type: 'fail', text: String(err.message || err) });
    else postMessage({ id: m.id, error: String(err.message || err) });
  }
};

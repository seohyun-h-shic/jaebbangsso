// 새 사이트(jaebbangso-vercel)의 방문자 화면을 이 맥 안(127.0.0.1)에서만 띄우는 시험용 서버.
//
//   node booth/tests/local_site.mjs <jaebbangso-vercel 폴더> <포트> <JPEG 폴더>
//
// - 화면은 web-dashboard 원본 파일을 그대로 내보낸다(빌드 없음).
// - API 는 저장소의 처리기를 그대로 쓰고, 저장은 메모리에만 한다. 인터넷으로 나가는 요청이 없다.
// - 시간 제한을 짧게 잡아(15초 시청, 8초 쉬기, 하루 40초, 10초 무응답이면 끊김) 흐름을 빨리 볼 수 있다.
// - /__test/... 주소는 시험 전용이다. 실제 사이트에는 없다.
//     /__test/feed?on=0|1     파이가 사진·신호를 보내는 것처럼 흉내 내기를 끄고 켠다
//     /__test/camera?on=0|1   관리자가 카메라를 끄고 켠 것처럼 만든다
//     /__test/reset           시청 기록(쉬는 시간, 하루 사용량)과 오늘 송출 시간을 지운다
//     /__test/sent            파이 흉내가 지금까지 올린 사진 수
//     /__test/quota           오늘 송출 시간을 다 쓴 것처럼 만든다
//     /__test/set?이름=숫자   시간 제한 값을 바꾼다 (watchSeconds, cooldownSeconds, dailySeconds, staleSeconds)
// - 관리 화면은 /admin.html 이다. 로그인 값은 아래 TEST_ADMIN 의 가짜 값이다(이 시험 서버 안에서만 통한다).
// - 파이 흉내는 관리 화면에서 저장한 송출 설정을 4초쯤 뒤에 "적용했다"고 알린다(사진 자체는 바뀌지 않는다).
// - 파이 흉내는 실제 파이처럼, 보는 사람이 있을 때만 1초에 사진 1장을 올리고 없으면 5초마다 신호만 보낸다.
import http from 'node:http';
import { readFile, readdir } from 'node:fs/promises';
import path from 'node:path';

const [root, portText, frameDir] = process.argv.slice(2);
if (!root || !portText || !frameDir) {
  console.error('사용법: node local_site.mjs <jaebbangso-vercel 폴더> <포트> <JPEG 폴더>');
  process.exit(2);
}
const port = Number(portText);
const origin = `http://127.0.0.1:${port}`;
// 이 값들은 이 시험 서버 안에서만 쓰는 가짜 값이다. 실제 사이트의 비밀값과 무관하다.
const TEST_TOKEN = 'local-test-device-token';
const TEST_ADMIN = { username: 'local-admin', password: 'local-test-admin-pass' };
for (const key of ['KV_REST_API_URL', 'KV_REST_API_TOKEN', 'UPSTASH_REDIS_REST_URL', 'UPSTASH_REDIS_REST_TOKEN']) delete process.env[key];
// SITE_ORIGIN 을 비워 두면 요청의 Host 와 Origin 이 같은지로 검사하므로 localhost, 127.0.0.1 어느 쪽으로 열어도 된다.
delete process.env.SITE_ORIGIN;
Object.assign(process.env, { BREAD_DEVICE_TOKEN: TEST_TOKEN, WATCH_TOKEN_SECRET: 'local-test-watch-secret' });

const web = path.join(root, 'web-dashboard');
const load = async (file) => (await import(path.join(root, 'api', file))).default;
const { getStore } = await import(path.join(root, 'api', '_lib', 'store.js'));
const store = getStore(process.env);
const SETTINGS = { mode: 'always_open', cameraEnabled: true, watchSeconds: 15, cooldownSeconds: 8, dailySeconds: 40, staleSeconds: 10, pollIntervalMs: 2000 };
// 관리 화면에서 저장한 값(송출 설정 등)은 남기고, 시험용 시간 제한만 덮어쓴다.
const saveSettings = async () => {
  let stored = {};
  try { stored = JSON.parse((await store.get('jb:settings')) || '{}'); } catch {}
  await store.set('jb:settings', JSON.stringify({ ...stored, ...SETTINGS }));
};
await saveSettings();
const { hashPassword } = await import(path.join(root, 'api', '_lib', 'adminAuth.js'));
Object.assign(process.env, { ADMIN_USERNAME: TEST_ADMIN.username, ADMIN_PASSWORD_HASH: hashPassword(TEST_ADMIN.password) });
const adminHandler = await load('admin/[...slug].js');

const routes = {
  '/api/device/frame': await load('device/frame.js'),
  '/api/frame': await load('frame.js'),
  '/api/status': await load('status.js'),
  '/api/watch': await load('watch.js'),
  '/api/pause': await load('pause.js'),
};

// 파이 흉내: 1초마다 보는 사람이 있는지 묻고, 있으면 사진을 바꿔 가며 1장 올린다. 없으면 5초마다 신호만 보낸다.
const names = (await readdir(frameDir)).filter((name) => /\.jpe?g$/i.test(name)).sort();
if (!names.length) { console.error('JPEG 파일이 없습니다:', frameDir); process.exit(2); }
const frames = await Promise.all(names.map((name) => readFile(path.join(frameDir, name))));
let feeding = true, tick = 0;
let applied = { revision: 0, height: 720, crop: null }, pendingRevision = 0, pendingTicks = 0;
let sent = 0;
async function feed() {
  if (!feeding) return;
  tick += 1;
  try {
    const device = { Authorization: `Bearer ${TEST_TOKEN}` };
    const { want } = await (await fetch(`${origin}/api/device/frame`, { headers: device })).json();
    if (!want && tick % 5 !== 0) return;
    if (tick % 4 === 0 || !applied.revision) {
      // 파이처럼 공개 상태에서 송출 설정을 읽고, 바뀐 것을 본 뒤 두 번째 차례(약 4초 뒤)에 적용했다고 알린다.
      const status = await (await fetch(`${origin}/api/status`)).json();
      const wanted = status.broadcast || {};
      if (wanted.revision && wanted.revision !== applied.revision) {
        if (pendingRevision !== wanted.revision) { pendingRevision = wanted.revision; pendingTicks = 0; }
        if (++pendingTicks >= 2) applied = { revision: wanted.revision, height: wanted.height, crop: wanted.crop };
      }
    }
    const [, , cropWidth, cropHeight] = applied.crop || [0, 0, 100, 100];
    const fullHeight = Math.min(applied.height, 720), fullWidth = Math.round(fullHeight * 16 / 9);
    await fetch(`${origin}/api/device/frame${want ? '' : '?heartbeat=1'}`, {
      method: 'POST',
      headers: {
        ...device, 'Content-Type': 'image/jpeg', 'X-Bread-Sample': 'true', 'X-Captured-At': String(Date.now()),
        'X-Broadcast-Applied': String(applied.revision),
        'X-Frame-Width': String(Math.round(fullWidth * cropWidth / 100)), 'X-Frame-Height': String(Math.round(fullHeight * cropHeight / 100)),
      },
      body: want ? frames[sent++ % frames.length] : '{}',
    });
  } catch (error) { console.error('feed', error.message); }
}

const types = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg' };
const text = (res, status, body) => { res.statusCode = status; res.setHeader('Content-Type', 'text/plain; charset=utf-8'); res.end(body); };

http.createServer(async (req, res) => {
  const url = new URL(req.url, origin);
  const handler = routes[url.pathname];
  if (handler) return Promise.resolve(handler(req, res)).catch((error) => text(res, 500, String(error)));
  if (url.pathname.startsWith('/api/admin/')) return Promise.resolve(adminHandler(req, res)).catch((error) => text(res, 500, String(error)));
  if (url.pathname === '/__test/feed') { feeding = url.searchParams.get('on') !== '0'; return text(res, 200, `feed ${feeding}`); }
  if (url.pathname === '/__test/camera') { SETTINGS.cameraEnabled = url.searchParams.get('on') !== '0'; await saveSettings(); return text(res, 200, `camera ${SETTINGS.cameraEnabled}`); }
  if (url.pathname === '/__test/set') {   // 예: /__test/set?staleSeconds=4&watchSeconds=30
    for (const [key, value] of url.searchParams) if (typeof SETTINGS[key] === 'number' && Number(value) > 0) SETTINGS[key] = Number(value);
    await saveSettings();
    return text(res, 200, JSON.stringify(SETTINGS));
  }
  if (url.pathname === '/__test/sent') return text(res, 200, String(sent));          // 지금까지 올린 사진 수
  if (url.pathname === '/__test/quota') {         // 오늘 송출 시간을 다 쓴 것처럼 만든다(/__test/reset 으로 되돌린다)
    const day = new Date(Date.now() + 9 * 3600 * 1000).toISOString().slice(0, 10);
    await store.set(`jb:sent:${day}`, '99999');
    return text(res, 200, 'quota used up');
  }
  if (url.pathname === '/__test/reset') {
    for (const key of [...store._map.keys()]) if (key.startsWith('jb:viewer:') || key.startsWith('jb:sent:')) store._map.delete(key);
    return text(res, 200, 'reset');
  }
  const page = { '/': 'index.html', '/admin': 'admin.html' }[url.pathname] || url.pathname;
  const file = path.normalize(path.join(web, page));
  if (!file.startsWith(web + path.sep)) return text(res, 403, 'forbidden');
  try {
    const body = await readFile(file);
    res.setHeader('Content-Type', types[path.extname(file)] || 'application/octet-stream');
    res.setHeader('Cache-Control', 'no-store');
    res.end(body);
  } catch { text(res, 404, 'not found'); }
}).listen(port, '127.0.0.1', () => {
  console.log(`listening ${origin}`);
  feed();
  setInterval(feed, 1000);
});

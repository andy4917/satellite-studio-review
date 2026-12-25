// 배경 지도. 켜기 전에는 아무것도 나가지 않고, 켠 뒤에는 보는 곳의 조각만 받아 제자리에 깐다. 조각은 이 검사가 만들어 돌려주므로 지도 서버에 닿지 않는다.
import { chmodSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { check, clean, finish, folder, launch, plan, sleep } from './app.mjs'
import { discard } from './assemble.mjs'
import { hands } from './hands.mjs'
import { inputs } from './inputs.mjs'

const HOST = 'https://tiles.maps.eox.at/', TILE = /^https:\/\/tiles\.maps\.eox\.at\/wmts\/1\.0\.0\/(terrain-light_3857|overlay_3857)\/default\/g\/(\d+)\/(\d+)\/(\d+)\.(jpg|png)$/
/** 5행 13열의 한가운데. 앱의 식이 아니라 proj4 2.x로 따로 구한 경도와 위도다. */
const SPOT = [5, 13], HOME = { file: '작은 시계열.h5', lon: 129.0030363, lat: 37.0452309 }, AWAY = { file: '나라 밖 시계열.h5', lon: 13.4698632, lat: 45.4122812 }
const saveGuard = '배경 지도 설정을 저장하지 못하면 켜지지 않고 요청하지 않음'
plan([saveGuard,
  '켜기 전: 무엇을 보내는지 알리고 묻음', '켜기 전: 지도 서버에 아무것도 요청하지 않음', '켜기 전: 화면이 직접 요청해도 앱이 막음', '켜기 전: 칸을 고르면 묻는 카드가 비켜남', '켜기 전: 한글 땅 이름과 위도, 경도가 보임',
  '켜면 출처가 보이고 설정에 남음', '보는 곳의 조각 번호만 보내고 화면 주소와 쿠키는 보내지 않음', '켠 뒤에도 다른 서버와 쓰는 요청은 막음', '흰 땅 위에서는 칸의 색이 범례의 색과 같음', '땅의 검은 점이 따로 구한 경도와 위도의 칸에 놓임', '켜고 끌 때 서서히 바뀜',
  '국내: 서버의 이름 대신 앱의 한글 이름을 씀', '나라 밖: 서버의 이름을 받고 점이 제자리에 놓임', '고른 칸의 위치가 따로 구한 경도와 위도와 같음',
  '받지 못하면 알리고, 다시 받으면 깔림', '끄면 더 요청하지 않고 처음 그림으로 돌아옴', '다시 켜도 묻지 않음', '가상 예제에서는 까닭을 알리고 묻지 않음', '화면 오류 없음'
])
const { work, folder: files } = inputs(), data = folder(), errors = []
const saved = () => JSON.parse(readFileSync(join(data, 'SatSonar.settings.json'), 'utf8').replace(/^\uFEFF/, '')).ground
/** 256×256 BMP. dark가 참인 화소만 검다. */
function tile(dark) {
  const side = 256, image = Buffer.alloc(54 + side * side * 3, 255); image.fill(0, 0, 54)
  image.write('BM'); image.writeUInt32LE(image.length, 2); image.writeUInt32LE(54, 10); image.writeUInt32LE(40, 14); image.writeInt32LE(side, 18); image.writeInt32LE(-side, 22); image.writeUInt16LE(1, 26); image.writeUInt16LE(24, 28)
  for (let y = 0; y < side; y++) for (let x = 0; x < side; x++) if (dark(x, y)) image.fill(0, 54 + (y * side + x) * 3, 57 + (y * side + x) * 3)
  return image
}
const at = ({ lon, lat }, z) => { const n = 2 ** z * 256, s = Math.sin(lat * Math.PI / 180); return [(lon + 180) / 360 * n, (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * n] }
let app, h, page, sent, mode = 'dot', target = HOME
async function open() {
  app = await launch({ data }); h = hands(app); page = app.page; sent = []
  page.on('request', (request) => { if (request.url().startsWith(HOST)) sent.push(request) })
  await h.ready(); await page.waitForFunction(() => !document.querySelector('.item[aria-disabled]'), null, { timeout: 30_000 }); await app.view(1440, 900, 1)
}
const serve = () => page.route(`${HOST}**`, (route) => {
  const [, kind, z, y, x] = TILE.exec(route.request().url()) ?? []
  if (mode === 'lost') return route.abort()
  if (kind !== 'terrain-light_3857') return route.fulfill({ status: 404, headers: { 'access-control-allow-origin': '*' } })
  const [px, py] = at(target, Number(z)), [left, top] = [x * 256, y * 256]
  return route.fulfill({ contentType: 'image/bmp', headers: { 'access-control-allow-origin': '*' }, body: tile((i, j) => mode === 'dot' && Math.hypot(left + i + 0.5 - px, top + j + 0.5 - py) < 5) })
})
const canvas = () => page.locator('.map-canvas'), credit = () => page.locator('.credit'), toggle = (name) => h.button(name)
/** 칸 한가운데의 지도 그림. 표식과 글은 뺀다. */
const ink = async (row, column) => { const [x, y] = await h.spot(row, column, 20, 20); return page.evaluate(([x, y]) => { const [map] = window.__layers(), box = document.querySelector('.map-canvas').getBoundingClientRect(), k = map.width / box.width; return [...map.getContext('2d').getImageData(Math.round((x - box.left) * k), Math.round((y - box.top) * k), 1, 1).data].slice(0, 3) }, [x, y]) }
const CELLS = [[2, 3], [6, 16], [10, 10], [14, 5], [18, 18], [9, 1]], inks = async () => { const all = []; for (const cell of CELLS) all.push(await ink(...cell)); return all }
const apart = (a, b) => Math.max(...a.flat().map((part, i) => Math.abs(part - b.flat()[i]))), light = ([r, g, b]) => r * 0.3 + g * 0.59 + b * 0.11
const laid = async () => { await page.waitForFunction(() => /EOX/.test(document.querySelector('.credit')?.textContent ?? ''), null, { timeout: 15_000 }); await sleep(900) }
const gone = async () => { await page.waitForFunction(() => !document.querySelector('.credit')?.textContent, null, { timeout: 5000 }); await sleep(900) }
const listen = () => page.evaluate(() => { window.__said = new Set(); if (window.__heard) return; window.__heard = true; const real = CanvasRenderingContext2D.prototype.fillText; CanvasRenderingContext2D.prototype.fillText = function (text, ...rest) { window.__said?.add(String(text)); return real.call(this, text, ...rest) } })
const said = () => page.evaluate(() => [...window.__said])
/** 점이 놓인 칸과 그 둘레의 밝기. */
const dot = async () => { const near = []; for (const [r, c] of [[0, 0], [0, 1], [0, -1], [1, 0], [-1, 0]]) near.push(Math.round(light(await ink(SPOT[0] + r, SPOT[1] + c)))); return near }
const placed = ([middle, ...around]) => middle < 25 && around.every((value) => value > 80)

try {
  await open(); let before
  await h.step('켜기 전', async () => {
    await h.openSeries(join(files, '넓은 시계열.h5')); await listen(); await h.button('확대').click(); await sleep(900); await h.button('화면에 맞추기').click(); await sleep(900)
    const names = await said(), card = page.locator('.ask-ground section'), text = await h.flat(card)
    check('켜기 전: 한글 땅 이름과 위도, 경도가 보임', ['울진군', '석포면', '소천면'].every((name) => names.includes(name)) && names.some((name) => /^129\.\d+°$/.test(name)) && names.some((name) => /^3[67]\.\d+°$/.test(name)), names.filter((name) => /[가-힣]/.test(name)).join())
    check('켜기 전: 무엇을 보내는지 알리고 묻음', /위치만 .*보냅니다/.test(text), text)
    const tried = await page.evaluate((url) => fetch(url).then((answer) => answer.status, (error) => String(error)), `${HOST}wmts/1.0.0/terrain-light_3857/default/g/0/0/0.jpg`)
    check('켜기 전: 화면이 직접 요청해도 앱이 막음', !(tried >= 200 && tried < 300), tried); check('켜기 전: 지도 서버에 아무것도 요청하지 않음', sent.length === 1 && sent[0].url().endsWith('/0/0/0.jpg'), `검사가 보낸 것 말고 ${sent.length - 1}번`)
    await h.cell(400, 500); await card.waitFor({ state: 'detached', timeout: 3000 }).catch(() => {}); const hidden = await card.count(); await h.button('고른 칸 닫기').click(); await card.waitFor({ timeout: 3000 }); check('켜기 전: 칸을 고르면 묻는 카드가 비켜남', hidden === 0)
  })
  await h.step('켜기', async () => {
    await h.openSeries(join(files, HOME.file)); await sleep(800); before = await inks(); await serve(); sent.length = 0; mode = 'white'
    await h.button('배경 지도 켜기').first().click(); await laid(); const white = await inks()
    check('켜면 출처가 보이고 설정에 남음', /OpenStreetMap/.test(await credit().innerText()) && saved() === true, `${await credit().innerText()} / ${saved()}`)
    check('흰 땅 위에서는 칸의 색이 범례의 색과 같음', apart(before, white) <= 2, `가장 큰 차이 ${apart(before, white)}`)
    const heads = await Promise.all(sent.map((request) => request.allHeaders()))
    check('보는 곳의 조각 번호만 보내고 화면 주소와 쿠키는 보내지 않음', sent.length > 0 && sent.every((request) => TILE.test(request.url()) && request.method() === 'GET' && !request.postData()) && heads.every((head) => !head.referer && !head.cookie && !head.authorization), `${sent.length}번`)
    check('국내: 서버의 이름 대신 앱의 한글 이름을 씀', sent.every((request) => !request.url().includes('overlay')), `${sent.filter((request) => request.url().includes('overlay')).length}번`)
    await page.unroute(`${HOST}**`); const others = await page.evaluate(async (host) => Promise.all([[`${host}wmts/1.0.0/terrain-light_3857/default/g/0/0/0.jpg`, { method: 'POST', body: 'x' }], ['https://example.com/', {}], ['https://tiles.maps.eox.at.example.com/', {}]].map(([url, how]) => fetch(url, how).then(({ status }) => status, () => '막힘'))), HOST)
    check('켠 뒤에도 다른 서버와 쓰는 요청은 막음', others.every((one) => one === '막힘' || one === 404), others.join()); await serve()
    await toggle('배경 지도 끄기').click(); await gone(); mode = 'dot'; const clear = Math.round(light(await ink(...SPOT)))
    const watch = (async () => { const seen = []; for (let i = 0; i < 40; i++) { seen.push(Math.round(light(await ink(...SPOT)))); await sleep(25) } return seen })(); await toggle('배경 지도 켜기').click(); const rising = await watch; await laid(); const found = await dot()
    check('땅의 검은 점이 따로 구한 경도와 위도의 칸에 놓임', placed(found), `가운데와 둘레의 밝기 ${found.join()}`); await app.shot('배경 지도-점')
    const falling = (async () => { const seen = []; for (let i = 0; i < 40; i++) { seen.push(Math.round(light(await ink(...SPOT)))); await sleep(25) } return seen })(); await toggle('배경 지도 끄기').click(); const down = await falling, between = (all) => new Set(all.filter((value) => value > found[0] + 8 && value < clear - 8)).size
    check('켜고 끌 때 서서히 바뀜', between(rising) >= 2 && between(down) >= 2, `켤 때 사이의 밝기 ${between(rising)}가지, 끌 때 ${between(down)}가지`)
    await gone(); const after = await inks(), count = sent.length; await h.button('확대').click(); await sleep(900); await h.button('화면에 맞추기').click(); await sleep(900)
    check('끄면 더 요청하지 않고 처음 그림으로 돌아옴', sent.length === count && apart(before, after) <= 2 && saved() === false, `요청 ${sent.length - count}번, 가장 큰 차이 ${apart(before, after)}`)
  })
  await h.step(saveGuard, async () => {
    const path = join(data, 'SatSonar.settings.json'), original = statSync(path).mode, count = sent.length
    try {
      chmodSync(path, 0o444)
      await toggle('배경 지도 켜기').click()
      await page.locator('.toast[role=alert]').waitFor({ timeout: 5000 })
      await h.button('확대').click()
      await sleep(900)
      await h.button('화면에 맞추기').click()
      await sleep(900)
      check(saveGuard, await toggle('배경 지도 켜기').isVisible() && sent.length === count && saved() === false, String(sent.length - count))
    } finally { chmodSync(path, original) }
  })
  await h.step('위치', async () => {
    await h.cell(...SPOT); const text = await h.flat(h.summary.locator('h2 small').first()), [, lat, lon] = /([\d.]+)°N ([\d.]+)°E/.exec(text) ?? []
    check('고른 칸의 위치가 따로 구한 경도와 위도와 같음', Math.abs(lat - HOME.lat) < 1.1e-5 && Math.abs(lon - HOME.lon) < 1.1e-5, `${text} / ${HOME.lat}, ${HOME.lon}`)
  })
  await h.step('받지 못함', async () => {
    mode = 'lost'; await toggle('배경 지도 켜기').click(); await page.getByText('배경 지도를 받지 못했습니다.').waitFor({ timeout: 15_000 }); await sleep(500); const kept = apart(before, await inks()); await app.shot('배경 지도-받지 못함')
    mode = 'dot'; await h.button('다시 받기').click(); await laid(); check('받지 못하면 알리고, 다시 받으면 깔림', kept <= 2 && placed(await dot()), `그동안 그림의 차이 ${kept}`)
  })
  await h.step('나라 밖', async () => {
    target = AWAY; sent.length = 0; await h.openSeries(join(files, AWAY.file)); await listen(); await laid(); const found = await dot(), names = await said()
    check('나라 밖: 서버의 이름을 받고 점이 제자리에 놓임', placed(found) && sent.some((request) => request.url().includes('overlay')) && !names.some((name) => /[가-힣]{2,}[시군구읍면동리]$/.test(name)), `${found.join()} / 이름 ${sent.filter((request) => request.url().includes('overlay')).length}번`)
  })
  errors.push(...app.errors); await app.close(); await open()
  await h.step('다시 켜기', async () => {
    await serve(); await h.nav('모든 지도'); await page.locator('.tile:not(.add)').first().click(); await h.settled(); await laid(); check('다시 켜도 묻지 않음', await page.locator('.ask-ground section').count() === 0 && saved() === true)
    await h.nav('모든 지도'); sent.length = 0; const example = page.getByRole('button', { name: /예제 열기|가상 예제/ }).first(); await example.click(); await h.settled(); await sleep(900); const why = await toggle('배경 지도 끄기').or(toggle('배경 지도 켜기')).first(), tip = await why.evaluate((e) => [e.getAttribute('aria-disabled'), e.dataset.tip ?? '', document.getElementById(e.getAttribute('aria-describedby') ?? '')?.textContent ?? ''].join(' '))
    check('가상 예제에서는 까닭을 알리고 묻지 않음', /true/.test(tip) && /가상 예제라 실제 위치가 없습니다/.test(tip) && !sent.length && await page.locator('.ask-ground section').count() === 0, `${tip}, 요청 ${sent.length}번`)
  })
  errors.push(...app.errors)
} finally { await app?.close(); await clean(data); discard(work) }
const real = errors.filter((error) => !/Failed to load resource|Content Security Policy|blocked by CORS|Refused to connect/.test(error)); check('화면 오류 없음', !real.length, real.join(' / '))
finish()

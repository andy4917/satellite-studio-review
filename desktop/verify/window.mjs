// 화면 지표를 흉내 내지 않고 실제 창의 크기를 바꾼다. 이 PC의 실제 배율 그대로이며, 우리가 띄운 앱의 창에만 신호를 보낸다.
import { spawn } from 'node:child_process'
import { join } from 'node:path'
import { audit } from './audit.mjs'
import { check, clean, dist, finish, folder, launch, plan, sleep } from './app.mjs'
import { hands } from './hands.mjs'
import { MAXIMIZE, MINIMIZE, picture, real, RESTORE, size } from './native.mjs'

plan([
  '창 제목이 연 지도의 이름', '760×560보다 작아지지 않음', '가장 작은 실제 창: 잘리거나 겹치거나 창 밖으로 나간 것 없음', '가장 작은 실제 창: 조절 카드가 스크롤 없이 보임', '실제 창 1343×795: 화면이 그 크기로 바뀜', '실제 창 1343×795: 잘리거나 겹치거나 창 밖으로 나간 것 없음',
  '최대화하면 지도가 넓어짐', '최대화: 잘리거나 겹치거나 창 밖으로 나간 것 없음', '되돌리면 앞의 크기', '최소화했다 되돌려도 지도와 값이 그대로', '다시 켜면 앞의 자리와 크기',
  '전체 화면은 작업 표시줄까지 덮고 화면도 그 크기', '전체 화면을 끝내면 최대화로 돌아옴', '최대화한 채 최소화했다 다시 실행하면 최대화로 돌아옴', '전체 화면인 채 최소화했다 다시 실행하면 전체 화면으로 돌아옴', '최대화한 채 최소화하고 닫으면 다음에도 최대화로 열림', '화면 오류 없음'
])
const data = folder(); let app = await launch({ data }), h = hands(app)
const inner = () => app.page.evaluate(() => ({ w: innerWidth, h: innerHeight, k: devicePixelRatio })), map = () => app.page.locator('.map-canvas').boundingBox(), errors = []
try {
  await h.ready(); await app.page.waitForFunction(() => !document.querySelector('.item[aria-disabled]'), null, { timeout: 30_000 })
  await h.step('실제 창', async () => {
    const { page } = app; await h.button('가상 자료로 해 보기').click(); await h.settled(); const value = await h.cell(0, 3); await page.mouse.move(400, 60)
    let now = real(app.pid, size(100, 100)); check('창 제목이 연 지도의 이름', now.title === '가상 예제 - SatSonar', now.title); await sleep(500); const small = await inner(); check('760×560보다 작아지지 않음', Math.abs(now.w - 760) <= 1 && Math.abs(now.h - 560) <= 1, `창 ${now.w}×${now.h}, 화면 ${small.w}×${small.h}, 배율 ${now.k}`)
    let found = await audit(page); check('가장 작은 실제 창: 잘리거나 겹치거나 창 밖으로 나간 것 없음', found.length === 0, found.slice(0, 5).join(' / ')); await h.button('고른 칸 닫기').click(); await sleep(400); const card = await h.controls.boundingBox(); check('가장 작은 실제 창: 조절 카드가 스크롤 없이 보임', card.y >= 0 && card.y + card.height <= small.h, `${card.y} + ${card.height} / ${small.h}`); await h.cell(0, 3); await page.mouse.move(400, 60); real(app.pid, picture('실제-창-가장-작을-때'))
    now = real(app.pid, size(1343, 795)); await sleep(500); const wide = await inner(), before = await map(); check('실제 창 1343×795: 화면이 그 크기로 바뀜', Math.abs(now.w - 1343) <= 1 && Math.abs(now.h - 795) <= 1 && wide.w > small.w + 500 && wide.k === now.k, `창 ${now.w}×${now.h}, 화면 ${wide.w}×${wide.h}, 배율 ${wide.k}`); found = await audit(page); check('실제 창 1343×795: 잘리거나 겹치거나 창 밖으로 나간 것 없음', found.length === 0, found.slice(0, 5).join(' / ')); real(app.pid, picture('실제-창'))
    const max = real(app.pid, MAXIMIZE); await sleep(500); const after = await map(); check('최대화하면 지도가 넓어짐', max.w > now.w && after.width > before.width && after.height > before.height, `${before.width}×${before.height} → ${after.width}×${after.height}`); found = await audit(page); check('최대화: 잘리거나 겹치거나 창 밖으로 나간 것 없음', found.length === 0, found.slice(0, 5).join(' / '))
    const back = real(app.pid, RESTORE); check('되돌리면 앞의 크기', back.w === now.w && back.h === now.h && back.x === now.x && back.y === now.y, `${back.w}×${back.h}`)
    const minimized = real(app.pid, MINIMIZE)
    await sleep(400)
    const restored = real(app.pid, RESTORE)
    await h.settled()
    const reading = await h.flat(h.summary.locator('.reading'))
    check('최소화했다 되돌려도 지도와 값이 그대로', minimized.minimized && restored.minimized === false &&
      restored.w === back.w && restored.h === back.h && reading === value, JSON.stringify({ minimized: minimized.minimized, restored: !restored.minimized, reading }))
    errors.push(...app.errors); await app.close(); app = await launch({ data }); h = hands(app); await h.ready(); const again = real(app.pid); check('다시 켜면 앞의 자리와 크기', again.x === now.x && again.y === now.y && again.w === now.w && again.h === now.h, JSON.stringify(again))
  })
  await h.step('최대화와 전체 화면', async () => {
    const say = ({ w, h, max, whole }, page) => `창 ${w}×${h} 최대화 ${max} 전체 ${whole}, 화면 ${page.w}×${page.h}`, state = async (act) => { const at = real(app.pid, act); await sleep(400); return [at, await inner()] }
    const recall = async () => { spawn(join(dist, 'SatSonar.exe'), ['--data-dir', data], { stdio: 'ignore' }); await sleep(2500); return state() }, whole = async () => { await app.page.keyboard.press('F11'); await sleep(700); return state() }
    const [max, page] = await state(MAXIMIZE), [full, filled] = await whole(); check('전체 화면은 작업 표시줄까지 덮고 화면도 그 크기', full.whole && Math.abs(filled.w - full.w) <= 1 && Math.abs(filled.h - full.h) <= 1 && filled.h > page.h, say(full, filled))
    const [left, back] = await whole(); check('전체 화면을 끝내면 최대화로 돌아옴', left.max && !left.whole && back.w === page.w && back.h === page.h, say(left, back))
    real(app.pid, MINIMIZE); const [one, first] = await recall(); check('최대화한 채 최소화했다 다시 실행하면 최대화로 돌아옴', one.max && one.w === max.w && first.w === page.w && first.h === page.h, say(one, first))
    await whole(); real(app.pid, MINIMIZE); const [two, second] = await recall(); check('전체 화면인 채 최소화했다 다시 실행하면 전체 화면으로 돌아옴', two.whole && second.w === filled.w && second.h === filled.h, say(two, second)); await whole()
    real(app.pid, MAXIMIZE); real(app.pid, MINIMIZE); errors.push(...app.errors); await app.close(); app = await launch({ data }); h = hands(app); await h.ready(); const [three, third] = await state(); check('최대화한 채 최소화하고 닫으면 다음에도 최대화로 열림', three.max && third.w === page.w && third.h === page.h, say(three, third))
  })
  errors.push(...app.errors); check('화면 오류 없음', errors.length === 0, errors.join(' | ').slice(0, 300))
} finally { await app.close() }
await clean(data); finish()

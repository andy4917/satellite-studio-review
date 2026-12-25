import { closeSync, openSync, readFileSync, readdirSync } from 'node:fs'
import { basename, join } from 'node:path'
import { check, clean, finish, folder, launch, plan, sleep } from './app.mjs'
import { discard } from './assemble.mjs'
import { hands } from './hands.mjs'
import { inputs } from './inputs.mjs'

const rules = [
  '기준 높이와 적용 파일의 경로가 저장됨',
  '단위 확인 중에는 후보와 적용 파일이 구분됨',
  '닫으면 적용 경로와 높이, 움직임, 저장값을 보존함',
  '범위가 다른 파일도 적용 경로와 측정값을 바꾸지 않음',
  '단위 확인을 마치면 새 경로와 환산한 높이를 함께 적용함',
  '다시 시작해도 적용된 경로와 단위, 환산한 높이가 복원됨',
  '높이 교체 중 화면 오류 없음'
]
plan(rules)
const { work, folder: dir } = inputs(), data = folder(), first = join(dir, '높이.h5'), next = join(dir, '단위 없는 높이.h5')
const file = join(data, 'SatSonar.settings.json')
const saved = (source = file) => JSON.parse(readFileSync(source, 'utf8').replace(/^\uFEFF/, '')).terrain
const matches = (settings, source, unit) => settings?.files[0]?.path === source && settings.files[0].unit === unit &&
  Object.values(settings.raised).length === 1 && Object.values(settings.raised)[0] === source
async function written(source, unit) {
  const start = performance.now()
  for (;;) {
    const settings = saved()
    if (matches(settings, source, unit) || performance.now() - start > 5000) return settings
    await sleep(100)
  }
}
const errors = []
let app = await launch({ data }), h = hands(app)
const height = async () => {
  const text = await h.summary.locator('h2 small').filter({ hasText: /[\d,.]\s*m$/ }).innerText()
  return Number(text.match(/[\d,.]+(?=\s*m$)/)?.[0].replaceAll(',', ''))
}
const value = () => h.flat(h.summary.locator('.reading'))
const pop = () => h.button('다른 높이 파일 고르기')
async function show() {
  if (!await pop().isVisible()) await h.button('높낮이').click()
  await pop().waitFor()
  return app.page.locator('.facts dd[data-tip]:visible').getAttribute('data-tip')
}
async function hide() {
  if (await pop().isVisible()) {
    await app.page.keyboard.press('Escape')
    await pop().waitFor({ state: 'hidden' })
  }
}
async function replace(source) {
  await show()
  await h.dialog(() => pop().click(), source)
}
try {
  await h.ready()
  await app.view(1440, 900, 1)
  await h.openSeries(join(dir, '넓은 시계열.h5'))
  await h.cell(420, 560)
  await h.button('입체로 보기').click()
  const ask = app.page.getByRole('region', { name: '높이 파일' })
  await h.dialog(() => h.button('높이 파일 고르기', ask).click(), first)
  await h.button('북쪽을 위로').waitFor()
  await h.settled()
  const before = await height(), motion = await value(), original = await written(first, 'auto')
  check(rules[0], before > 5 && await show() === first && matches(original, first, 'auto'), String(before))
  await replace(next)
  const unit = ask.getByRole('combobox')
  await unit.waitFor()
  const candidate = await h.flat(ask.locator('h2')), active = await show(), pendingHeight = await height()
  check(rules[1], candidate === basename(next) && active === first && pendingHeight === before,
    JSON.stringify({ candidate, active: basename(active), pendingHeight }))
  const dismiss = async () => {
    await hide()
    await h.button('닫기', ask).click()
    await ask.waitFor({ state: 'hidden' })
    await h.settled()
  }
  const unchanged = async rule => {
    const path = await show(), sameHeight = await height() === before, sameMotion = await value() === motion
    const sameSettings = JSON.stringify(saved()) === JSON.stringify(original)
    check(rule, path === first && sameHeight && sameMotion && sameSettings,
      JSON.stringify({ active: basename(path), sameHeight, sameMotion, sameSettings }))
  }
  await dismiss()
  await unchanged(rules[2])
  await replace(join(dir, '다른 곳 높이.h5'))
  await ask.getByRole('alert').waitFor()
  await dismiss()
  await unchanged(rules[3])
  await replace(next)
  await unit.waitFor()
  await hide()
  await unit.selectOption('feet')
  const reader = openSync(file, 'r')
  let updated, previous
  try {
    await h.button('이 단위로 보기', ask).click()
    updated = await written(next, 'feet')
    previous = saved(reader)
  } finally { closeSync(reader) }
  await h.settled()
  const after = await height()
  const applied = {
    path: await show() === next, converted: Math.abs(before * 0.3048 - after) < 1,
    stored: matches(updated, next, 'feet'), sameMotion: await value() === motion,
    oldReader: JSON.stringify(previous) === JSON.stringify(original),
    clean: !readdirSync(data).some(name => name.startsWith('SatSonar.settings.json.') && name.endsWith('.partial'))
  }
  check(rules[4], Object.values(applied).every(Boolean), JSON.stringify({ before, after, ...applied }))
  errors.push(...app.errors)
  await app.close()
  app = await launch({ data })
  h = hands(app)
  await h.ready()
  await app.page.locator('.tile:not(.add)').first().click()
  await h.button('북쪽을 위로').waitFor()
  await h.cell(420, 560)
  const restored = {
    path: await show() === next, metres: await height(), stored: matches(saved(), next, 'feet'),
    sameMotion: await value() === motion
  }
  check(rules[5], restored.path && restored.metres === after && restored.stored && restored.sameMotion, JSON.stringify(restored))
  errors.push(...app.errors)
  check(rules[6], !errors.length, errors.join(' | ').slice(0, 300))
} finally {
  await app.close()
  await clean(data)
  discard(work)
}
finish()

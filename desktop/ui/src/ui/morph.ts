import { flushSync } from 'react-dom'

const KINDS: Array<[kind: string, selector: string]> = [
  ['live', '.map-canvas'],
  ['ground floor-1', '.nav, .side'],
  ['ground floor-1', '.period'],
  ['ground floor-2', '.days .rail'],
  ['piece floor-3', '.dock-plot, .period [data-part], .reach > strong, .reach > .opener, .stamp, .days .thumb, .day'],
  ['ground floor-4', '.readout-slot, .side .card, .tile .picture, .settings .keyboard'],
  ['ground floor-5', '.scale .track, .bins'],
  ['live floor-7', '.fold'],
  ['piece floor-6', `.brand, .fold-nav, .nav .item, .name, .merge, .zoom, .foot, .picking-bar, .on-map, .cells, [data-part], .toasts, .cut, .tip:popover-open,
    .side .card > div > :not(.lines, .scale, .save, .swap, .form, .turn, [data-part]), .turn > :not(.lines, .save, .swap, .form, [data-part]), .form > :not(.lines, .save, .swap, .pickers, [data-part]), .pickers > *, .lines > *, .save > *,
    .scale-head, .ways, .scale .thumb, .ends, .keys,
    .gallery header, .tile img, .tile strong, .tile small, .tile.add .picture > span, .page > h1, .page > div, .keyboard > *, .welcome, .ask, .start .middle, .found > *`]
]
const ANSWERS = '.readout-slot, .card.summary'
/** 순서대로 조금씩 늦게 떠나는 정도. styles.css의 .late-0부터 .late-7까지와 짝이다. */
const STEPS = 8
const names = new WeakMap<Element, string>(), hidden = new CSSStyleSheet()
document.adoptedStyleSheets.push(hidden)
let serial = 0, latest = 0, inside = false, marked: HTMLElement[] = [], current: ViewTransition | null = null

function clear() { for (const element of marked) { element.style.viewTransitionName = ''; element.style.removeProperty('view-transition-class') } marked = [] }
const carried = (element: Element) => { for (let up = element.parentElement; up; up = up.parentElement) if (up.style.viewTransitionName && up !== document.documentElement) return true; return false }
function mark(before?: Map<string, { says: string; at: string }>) {
  clear()
  const now = new Map<string, { says: string; at: string }>(), still: string[] = [], seen = new Set<Element>(), answer = [...document.querySelectorAll(ANSWERS)].find((element) => element.checkVisibility())
  const loading = before && document.querySelector('.study[aria-busy=true]')
  for (const [kind, selector] of KINDS) for (const element of document.querySelectorAll<HTMLElement>(selector)) {
    const tree = before && element.closest('.tree'), known = names.get(element)
    if (tree && (tree.matches('.leaving') || !known || !before.has(known))) { if (known) still.push(known); continue }
    const { width, height, top, bottom, left, right } = element.getBoundingClientRect()
    if (!width || !height || !element.checkVisibility({ visibilityProperty: true }) || element.role === 'status' || bottom < 0 || top > innerHeight || right < 0 || left > innerWidth || seen.has(element) || element.closest('.leaving')) continue
    seen.add(element)
    if (loading && element.parentElement!.closest('.card')) continue
    let name = element === answer ? 'answer' : element.dataset.part ?? names.get(element)
    if (!name || now.has(name)) names.set(element, name = `part-${++serial}`)
    const says = kind.startsWith('ground') ? getComputedStyle(element).backgroundColor : element.textContent!, at = [left, top, width, height].map(Math.round).join(), was = before?.get(name), same = was?.says === says
    now.set(name, { says, at })
    if (same && was!.at === at && !kind.endsWith('floor-7') && !carried(element)) { still.push(name); continue }
    element.style.viewTransitionName = name
    element.style.setProperty('view-transition-class', `${kind} late-${Math.min(STEPS - 1, Math.floor(top / innerHeight * STEPS))}${same ? ' same' : ''}${'taken' in element.dataset ? ' taken' : ''}`)
    marked.push(element)
  }
  if (before) hidden.replaceSync(still.map((name) => `::view-transition-group(${name}){display:none}`).join(''))
  return now
}
function run(change: () => void) {
  const root = document.documentElement, turn = ++latest
  root.dataset.morph = ''
  const mine = current = document.startViewTransition(() => { inside = true; try { change() } finally { inside = false } })
  mine.ready.catch(() => {})
  const end = () => { if (turn === latest) { clear(); current = null; delete root.dataset.morph; delete root.dataset.begin } }
  mine.finished.then(end, end)
}
const quiet = () => document.documentElement.dataset.motion === 'reduced' || document.hidden

export function morph(change: () => void) {
  if (inside) return change()
  if (quiet()) return flushSync(change)
  document.documentElement.style.viewTransitionName = 'none'
  const before = mark()
  run(() => { flushSync(change); mark(before) })
}
export function fade(change: () => void) {
  if (quiet()) return flushSync(change)
  clear()
  document.documentElement.style.viewTransitionName = ''
  run(() => flushSync(change))
}
/** 첫 장면에서 앱으로 넘어간다. 표시는 메뉴의 제자리로 가고, 본문이 먼저, 메뉴가 그다음에 나온다. */
export function begin(change: () => void) {
  if (quiet()) return flushSync(change)
  clear()
  Object.assign(document.documentElement.style, { viewTransitionName: 'none' })
  document.documentElement.dataset.begin = ''
  run(() => flushSync(change))
}
export const morphing = () => !!current
export const arriving = () => inside
export const settled = () => current?.finished.catch(() => {}) ?? Promise.resolve()
export async function calm() { while (current) await settled() }

// 움직이는 중인 조각은 눌리지 않고 그 아래 지도가 눌린다. 전환을 바로 끝내고, 그 자리에 놓인 것에 누름을 넘긴다. 끌 수 있는 것은 누른 순간부터 필요하다.
const HELD = '.map-canvas, .chart, [role=slider]'
let caught = false
const over = (element: Element, x: number, y: number) => { const { left, top, right, bottom } = element.getBoundingClientRect(); return !element.matches('.map-canvas') && getComputedStyle(element).pointerEvents !== 'none' && x >= left && x < right && y >= top && y < bottom }
addEventListener('pointerdown', (event) => {
  if (!event.isTrusted) return
  const { target, button, clientX, clientY } = event
  caught = !!current && !button && (target === document.documentElement || marked.some((element) => over(element, clientX, clientY)))
  if (!caught) return
  event.stopImmediatePropagation()
  current!.skipTransition()
  const beneath = document.elementFromPoint(clientX, clientY)
  if (beneath?.closest(HELD)) { caught = false; beneath.dispatchEvent(new PointerEvent('pointerdown', event)) }
}, true)
addEventListener('click', (event) => {
  if (!caught) return
  const { clientX, clientY } = event
  caught = false
  event.stopImmediatePropagation()
  requestAnimationFrame(() => requestAnimationFrame(() => {
    const target = document.elementFromPoint(clientX, clientY)?.closest<HTMLElement>('button, input, select, label')
    target?.focus({ preventScroll: true })
    target?.click()
  }))
}, true)

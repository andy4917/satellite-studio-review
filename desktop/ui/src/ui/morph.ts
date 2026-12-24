import { flushSync } from 'react-dom'

/** 저마다 움직이는 조각. ground는 바탕이라 크기까지 늘어나며 이어지고, piece는 제 크기를 지킨 채 자리만 옮긴다. live는 스스로 움직이는 그림이라 맡겨 둔다.
 *  floor-n은 쌓이는 차례다. 결과가 기간과 그래프 위를 지나 옮겨 다니므로 기간은 결과보다 아래에 있다. 모양은 styles.css의 ::view-transition 규칙이 정한다. */
const KINDS: Array<[kind: string, selector: string]> = [
  ['live', '.map-canvas'],
  ['ground floor-1', '.nav, .side'],
  ['ground floor-1', '.period'],
  ['ground floor-2', '.days .rail'],
  ['piece floor-3', '.dock-plot, .period [data-part], .reach > strong, .reach > .opener, .stamp, .days .thumb, .day'],
  ['ground floor-4', '.readout-slot, .side .card, .tile .picture, .settings .keyboard'],
  ['ground floor-5', '.scale .track, .bins'],
  ['live floor-7', '.fold'],
  ['piece floor-6', `.brand, .fold-nav, .nav .item, .name, .merge, .zoom, .ruler, .picking-bar, .on-map, .cells, [data-part], .toasts, .cut, .tip:popover-open,
    .side .card > div > :not(.lines, .scale, .save, .swap, .form, .turn, [data-part]), .turn > :not(.lines, .save, .swap, .form, [data-part]), .form > :not(.lines, .save, .swap, .pickers, [data-part]), .pickers > *, .lines > *, .save > *,
    .scale-head, .ways, .scale .thumb, .ends, .keys,
    .gallery header, .tile img, .tile strong, .tile small, .tile.add .picture > span, .page > h1, .page > div, .keyboard > *, .welcome, .ask, .start .middle, .found > *`]
]
/** 결과가 담긴 카드. 나뉜 화면에서는 오른쪽 요약, 넓게 볼 때는 그래프 옆 조각이고, 둘은 같은 카드로 이어진다. */
const ANSWERS = '.readout-slot, .card.summary'
/** 순서대로 조금씩 늦게 떠나는 정도. styles.css의 .late-0부터 .late-7까지와 짝이다. */
const STEPS = 8
const names = new WeakMap<Element, string>(), hidden = new CSSStyleSheet()
document.adoptedStyleSheets.push(hidden)
let serial = 0, latest = 0, inside = false, marked: HTMLElement[] = [], current: ViewTransition | null = null

function clear() { for (const element of marked) { element.style.viewTransitionName = ''; element.style.removeProperty('view-transition-class') } marked = [] }
const carried = (element: Element) => { for (let up = element.parentElement; up; up = up.parentElement) if (up.style.viewTransitionName && up !== document.documentElement) return true; return false }
/** 보이는 조각에 이름을 붙이고 저마다의 자리와 글을 돌려준다. 앞 화면과 글이 같은 조각은 겹쳐 흐리지 않고 그대로 옮긴다.
 *  자리까지 같은 조각은 전환에서 빼 둔다. 전환에 든 것은 그동안 눌리지 않기 때문이다. 바탕이 움직이면 그 위의 것은 함께 늘어나지 않게 남긴다. */
function mark(before?: Map<string, { says: string; at: string }>) {
  clear()
  const now = new Map<string, { says: string; at: string }>(), still: string[] = [], seen = new Set<Element>(), answer = [...document.querySelectorAll(ANSWERS)].find((element) => element.checkVisibility())
  // 이름이 붙은 조각이 도중에 사라지면 전환이 끊긴다. 값을 읽는 중인 지도에서는 곧 바뀔 속을 두고 카드째로 옮긴다.
  const loading = before && document.querySelector('.study[aria-busy=true]')
  for (const [kind, selector] of KINDS) for (const element of document.querySelectorAll<HTMLElement>(selector)) {
    // 메뉴의 가지는 뻗고 거두는 움직임을 스스로 갖는다. 새로 났거나 떠나는 것은 전환에서 뺀다.
    const tree = before && element.closest('.tree'), known = names.get(element)
    if (tree && (tree.matches('.leaving') || !known || !before.has(known))) { if (known) still.push(known); continue }
    const { width, height, top, bottom, left, right } = element.getBoundingClientRect()
    if (!width || !height || element.role === 'status' || bottom < 0 || top > innerHeight || right < 0 || left > innerWidth || seen.has(element) || element.closest('.leaving')) continue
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
  const end = () => { if (turn === latest) { clear(); current = null; delete root.dataset.morph } }
  mine.finished.then(end, end)
}
const quiet = () => document.documentElement.dataset.motion === 'reduced' || document.hidden

/** 배치를 바꾸고, 조각마다 앞의 자리에서 새 자리로 잇는다. 움직임을 줄인 설정과 보이지 않는 창에서는 바로 바뀐다. */
export function morph(change: () => void) {
  if (inside) return change()
  if (quiet()) return flushSync(change)
  document.documentElement.style.viewTransitionName = 'none'
  const before = mark()
  run(() => { flushSync(change); mark(before) })
}
/** 자리는 그대로이고 화면 전체의 색만 바뀔 때. */
export function fade(change: () => void) {
  if (quiet()) return flushSync(change)
  clear()
  document.documentElement.style.viewTransitionName = ''
  run(() => flushSync(change))
}
export const morphing = () => !!current
/** 지금 그리는 화면이 전환의 뒷모습인가. */
export const arriving = () => inside
/** 이어지던 전환이 끝나는 때. */
export const settled = () => current?.finished.catch(() => {}) ?? Promise.resolve()
/** 이어지는 전환이 하나도 없을 때. 계산이 끝나 바뀌는 것은 사람이 눌러 시작한 전환을 끊지 않게 이때까지 기다린다. */
export async function calm() { while (current) await settled() }

// 움직이는 중인 조각은 눌리지 않고 그 아래 지도가 눌린다. 전환을 바로 끝내고, 그 자리에 놓인 것에 누름을 넘긴다.
let caught = false
const over = (element: Element, x: number, y: number) => { const { left, top, right, bottom } = element.getBoundingClientRect(); return !element.matches('.map-canvas') && getComputedStyle(element).pointerEvents !== 'none' && x >= left && x < right && y >= top && y < bottom }
addEventListener('pointerdown', (event) => {
  if (!event.isTrusted) return
  const { target, button, clientX, clientY } = event
  caught = !!current && !button && (target === document.documentElement || marked.some((element) => over(element, clientX, clientY)))
  if (!caught) return
  event.stopImmediatePropagation()
  current!.skipTransition()
  // 새 화면의 첫 장면이 나오기 전에는 지도도 눌리지 않는다. 지도는 누른 자리부터 끄는 것까지 스스로 다루므로 누름을 그대로 돌려준다.
  const beneath = document.elementFromPoint(clientX, clientY)
  if (beneath?.closest('.map-canvas')) { caught = false; beneath.dispatchEvent(new PointerEvent('pointerdown', event)) }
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

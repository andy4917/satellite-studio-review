// 화면의 배치를 글자와 조작의 실제 자리로 살핀다.
import { lines } from './lines.mjs'

/** 보이는 조작이 창 밖으로 나갔거나, 스크롤로도 닿을 수 없게 잘렸거나, 글자가 말줄임 없이 넘친 곳을 찾는다. */
export const audit = async (page) => [...await placed(page), ...await lines(page)]
const placed = (page) => page.evaluate(() => {
  const found = [], controls = [], texts = [], top = [...document.querySelectorAll('dialog[open], .popover:popover-open')].at(-1) ?? document.body
  const label = (e) => `${e.tagName.toLowerCase()} ${(e.getAttribute('aria-label') || e.innerText || e.className || '').toString().replace(/\s+/g, ' ').slice(0, 28)}`
  if (document.documentElement.scrollWidth > innerWidth + 1) found.push('화면 전체가 가로로 넘침')
  for (const e of top.querySelectorAll('button, a, input, select, [role=radio], h1, h2, h3, p, dd, dt, label, small, strong, span')) {
    if (e.closest('[inert], .sr-only, [aria-hidden=true]') || !e.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue
    const r = e.getBoundingClientRect(); if (r.width < 2 || r.height < 2) continue
    let scrollX = false, scrollY = false, clip = { left: 0, top: 0, right: innerWidth, bottom: innerHeight }
    for (let p = e.parentElement; p; p = p.parentElement) { const style = getComputedStyle(p), slack = style.overflowX === 'clip' && parseFloat(style.overflowClipMargin) || 0, r = p.getBoundingClientRect(), b = { left: r.left - slack, top: r.top - slack, right: r.right + slack, bottom: r.bottom + slack }; if (/auto|scroll/.test(style.overflowX)) scrollX = true; if (/auto|scroll/.test(style.overflowY)) scrollY = true; if (/hidden|clip/.test(style.overflowX) && !scrollX) { clip.left = Math.max(clip.left, b.left); clip.right = Math.min(clip.right, b.right) } if (/hidden|clip/.test(style.overflowY) && !scrollY) { clip.top = Math.max(clip.top, b.top); clip.bottom = Math.min(clip.bottom, b.bottom) } }
    const own = getComputedStyle(e), control = e.matches('button, a, input, select, [role=radio]')
    if (control) controls.push([e, r])
    for (const node of e.childNodes) if (node.nodeType === 3 && node.data.trim()) { const range = document.createRange(); range.selectNodeContents(node); const box = range.getBoundingClientRect(); texts.push([e, box]); if (own.textOverflow !== 'ellipsis' && !scrollX && (box.right > clip.right + 1.5 || box.left < clip.left - 1.5)) found.push(`글자가 가려짐: ${label(e)}`) }
    if (control && ((!scrollX && (r.left < clip.left - 1.5 || r.right > clip.right + 1.5)) || (!scrollY && (r.top < clip.top - 1.5 || r.bottom > clip.bottom + 1.5)))) found.push(`밖으로 나감: ${label(e)}`)
    if (!control && own.display !== 'inline' && own.textOverflow !== 'ellipsis' && e.scrollWidth > e.clientWidth + 2 && e.clientWidth > 0 && own.overflowX !== 'visible') found.push(`글자가 잘림: ${label(e)}`)
  }
  // 하고 있는 일은 "~고 있습니다"로 말한다.
  for (const [e] of texts) if (/ 중(입니다)?[.…]?$|추세(?!선)/.test(e.innerText?.trim() ?? '')) found.push(`상태를 문장으로 말하지 않음: ${label(e)}`)
  for (const [e] of texts) if (/품질 조건|세부 조건|시선방향|합성 자료/.test(e.innerText ?? '')) found.push(`군말이나 어려운 말: ${label(e)}`)
  // 나란하거나 쌓인 단추는 길이가 같고, 고르는 막대와 단추의 끝은 완전히 둥글다. 그림만 있는 단추는 정사각형이다.
  for (const group of top.querySelectorAll('.save:not(.busy), .row, .stack, .pickers')) {
    const widths = [...group.querySelectorAll('button')].filter((e) => !e.matches('.only') && !e.closest('.popover:not(:popover-open), [inert]') && e.checkVisibility() && e.closest('.save, .row, .stack, .pickers') === group).map((e) => e.getBoundingClientRect().width)
    if (widths.length > 1 && Math.max(...widths) - Math.min(...widths) > 1.5) found.push(`단추 길이가 다름: ${widths.map(Math.round).join()} ${label(group)}`)
  }
  for (const e of top.querySelectorAll('.segmented, .segmented button, .button, .item, .counts button, select, .field input')) { const { height } = e.getBoundingClientRect(); if (height > 2 && !e.closest('[inert]') && e.checkVisibility() && parseFloat(getComputedStyle(e).borderTopLeftRadius) < height / 2 - 0.5) found.push(`끝이 둥글지 않음: ${label(e)}`) }
  // 그림만 있는 단추는 이름과 설명을 함께 갖고, 글자로 남은 단추는 그림으로 뜻이 전해지지 않는 것뿐이다.
  for (const e of top.querySelectorAll('.button, .opener')) {
    if (e.closest('[inert]') || !e.checkVisibility()) continue
    if (e.matches('.only') && !(e.getAttribute('aria-label') && e.dataset.tip)) found.push(`이름이나 설명이 없는 그림: ${label(e)}`)
    if (e.matches('.button:not(.only)') && !e.closest('.pick') && !/^(자료 열기|예제 열기|온라인.*|예제 현장 기록 사용하기|기간 이동거리로 바꾸기|침하판 위치 찾기|동서|수직|계속하기|작업을 취소하고 닫기|SatSonar 닫기|\d+)$/.test(e.innerText.trim())) found.push(`그림으로 바꿀 단추: ${label(e)}`)
  }
  // 같은 구획 안에서 글자가 다른 단추 위로 넘친 곳
  const region = (e) => e.closest('.popover, dialog, .card, .name, .nav, .zoom, .cells, .pane')
  for (const [e, a] of texts) for (const [c, b] of controls) if (!c.contains(e) && !e.contains(c) && region(e) && region(e) === region(c) && !e.closest('label')?.contains(c) && Math.min(a.right, b.right) - Math.max(a.left, b.left) > 3 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 3) found.push(`겹침: ${label(e)} / ${label(c)}`)
  // 지도 위에 떠 있는 조각끼리 덮은 곳
  const pieces = ['.name', '.side', '.period', '.zoom', '.foot', '.picking-bar'].map((name) => [name, [document.querySelector(name)].find((e) => e?.checkVisibility({ visibilityProperty: true }))?.getBoundingClientRect()]).filter(([, r]) => r && r.width > 0)
  if (top === document.body) pieces.forEach(([one, p], i) => pieces.slice(i + 1).forEach(([two, q]) => { if (Math.min(p.right, q.right) - Math.max(p.left, q.left) > 1 && Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) > 1) found.push(`조각이 겹침: ${one} / ${two}`) }))
  // 뜬 창은 통째로 창 안에 있어야 한다.
  if (top !== document.body) { const r = top.getBoundingClientRect(); if (r.left < 0 || r.top < 0 || r.right > innerWidth + 0.5 || r.bottom > innerHeight + 0.5) found.push(`뜬 창이 밖으로 나감: ${top.getAttribute('aria-label') ?? ''}`) }
  return [...new Set(found)]
})

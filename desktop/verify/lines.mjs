// 글이 놓인 줄을 화면에서 그대로 읽는다. 한 낱말만 남은 줄, 갈라진 낱말과 수, 쓰지 않는 말을 찾는다.
import { FILLED, wrong } from '../ui/scripts/words.mjs'

/** 둘 이상의 줄로 나뉜 글과 그 줄. 떠 있을 때만 보이는 설명도 같은 너비로 펴서 잰다. */
export const rowsOf = (page) => page.evaluate(() => {
  const holder = document.createElement('div'), flows = (e) => /^(inline|contents)/.test(getComputedStyle(e).display), skip = 'svg, script, style, option, .sr-only, [inert], [aria-hidden=true]'
  for (const tip of new Set([...document.querySelectorAll('[data-tip]')].filter((e) => e.checkVisibility()).map((e) => e.dataset.tip).filter(Boolean))) holder.append(Object.assign(document.createElement('div'), { className: 'tip', textContent: tip, style: 'opacity:1;display:block;left:0;top:0' }))
  document.body.append(holder)
  const texts = (root) => { const all = [], walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT); while (walk.nextNode()) if (!walk.currentNode.parentElement.closest(skip)) all.push(walk.currentNode); return all }
  const block = (node) => { let e = node.parentElement; while (flows(e)) e = e.parentElement; return e }
  const groups = new Map(), range = document.createRange()
  for (const node of texts(document.body)) { const e = block(node); if (!groups.has(e)) groups.set(e, []); groups.get(e).push(node) }
  const found = []
  for (const [e, nodes] of groups) {
    if (!e.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue
    const rows = []
    for (const node of nodes) for (let i = 0; i < node.data.length; i++) {
      range.setStart(node, i); range.setEnd(node, i + 1); const r = range.getClientRects()[0], last = rows.at(-1)
      if (last && (!i && node.previousSibling?.nodeName === 'BR' || !r && /\s/.test(node.data[i]))) last.text += ' '
      if (!r) continue
      let row = rows.at(-1); if (!row || (r.width && (r.top + r.bottom) / 2 > row.bottom)) rows.push(row = { text: '', left: r.left, right: r.right, bottom: r.bottom })
      row.text += node.data[i]; row.left = Math.min(row.left, r.left); row.right = Math.max(row.right, r.right)
    }
    found.push({ kind: e.closest('.tip') ? '설명' : e.className ? `${e.tagName.toLowerCase()}.${String(e.className).split(' ')[0]}` : e.tagName.toLowerCase(), given: !!e.closest('.path, .which') || /^SHA-256/.test(e.textContent), rows: rows.map(({ text }) => text), widths: rows.map(({ left, right }) => right - left) })
  }
  holder.remove(); return found
})

export function misread({ rows, widths, given, kind }) {
  const found = [], text = rows.join('').replace(/\s+/g, ' ').trim(), shown = `${kind} ${rows.map((row) => row.trim()).join(' ⏎ ')}`
  if (!given) for (const why of wrong(text)) found.push(`쓰지 않는 말: ${kind} ${text} (${why})`)
  if (!given && [...text].length > FILLED) found.push(`긴 설명: ${kind} ${text}`)
  if (given || rows.length < 2) return found
  if (!/\s/.test(rows.at(-1).trim()) && widths.at(-1) < Math.max(...widths) * 0.4) found.push(`한 낱말만 남은 줄: ${shown}`)
  rows.slice(1).forEach((next, i) => {
    const row = rows[i], token = `${/\S*$/.exec(row)[0]}${/^\S*/.exec(next)[0]}`
    if (/[\w가-힣.\-–(]$/.test(row) && /^[\w가-힣)]/.test(next) && token.length < 28) found.push(`갈라진 낱말: ${shown}`)
    if (/\d\s*$/.test(row) && /^\s*(mm|cm|m|%|°|칸|일|개|건|곳|배|초|행|열)/.test(next) || /행\s*$/.test(row) && /^\s*\d+열/.test(next) || /(^|\s)수\s*$/.test(row) && /^\s*[있없]/.test(next)) found.push(`갈라진 말: ${shown}`)
  })
  return found
}
export const lines = async (page) => [...new Set((await rowsOf(page)).flatMap(misread))]

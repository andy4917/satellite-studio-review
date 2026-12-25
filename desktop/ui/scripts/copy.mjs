// 화면이 보여 줄 수 있는 모든 글을 소스에서 뽑는다. 이어 붙인 글은 한 문장으로 모으고, 값이 들어갈 자리는 {}로 적는다.
import { globSync, readFileSync } from 'node:fs'
import { parseAst } from 'rolldown/parseAst'
import { lengthy, wrong } from './words.mjs'

const source = new URL('../src/', import.meta.url), KOREAN = /[가-힣]/
export function copyOf(code, lang) {
  const found = [], add = (node, use, text) => { const flat = text.replace(/\s+/g, ' ').trim(); if (KOREAN.test(flat)) found.push({ line: code.slice(0, node.start).split('\n').length, use, text: flat }) }
  const inline = (node) => node.type === 'JSXText' ? node.value : node.type === 'JSXExpressionContainer' ? '{}' : node.type === 'JSXElement' && /^(strong|b|em|small|span|br|Whole|a)$/.test(node.openingElement.name.name ?? '') ? node.children.map(inline).join('') : ' '
  const walk = (node, use) => {
    if (!node || typeof node !== 'object') return
    if (Array.isArray(node)) return node.forEach((one) => walk(one, use))
    if (node.type === 'JSXElement' || node.type === 'JSXFragment') {
      if (node.children.some((child) => child.type === 'JSXText' && KOREAN.test(child.value))) add(node, node.openingElement?.name.name ?? '', node.children.map(inline).join(''))
      walk(node.openingElement?.attributes, use); node.children.forEach((child) => { if (child.type !== 'JSXText') walk(child, node.openingElement?.name.name ?? use) }); return
    }
    if (node.type === 'JSXAttribute') return walk(node.value, `${node.name.name}=`)
    if (node.type === 'Property') { walk(node.key, use); return walk(node.value, `${node.key.name ?? node.key.value ?? ''}:`) }
    if (node.type === 'Literal') { if (typeof node.value === 'string') add(node, use, node.value); return }
    if (node.type === 'TemplateLiteral') { add(node, use, node.quasis.map((part, i) => part.value.cooked + (i < node.expressions.length ? '{}' : '')).join('')); return walk(node.expressions, use) }
    for (const [key, value] of Object.entries(node)) if (key !== 'type' && value && typeof value === 'object') walk(value, use)
  }
  walk(parseAst(code, { lang }).body, '')
  return found
}
export const everyCopy = () => globSync('**/*.{ts,tsx}', { cwd: source }).map((file) => file.replaceAll('\\', '/')).filter((file) => file !== 'engine/contract.ts').sort().flatMap((file) => copyOf(readFileSync(new URL(file, source), 'utf8'), file.endsWith('x') ? 'tsx' : 'ts').map((one) => ({ file, ...one })))
/** 소리로만 읽히는 조작 안내는 글로 말할 수밖에 없다. */
const heard = () => everyCopy().filter(({ use }) => use !== 'describe='), told = (judge) => heard().flatMap(({ file, line, text }) => judge(text).map((why) => `${file}:${line} ${text} (${why})`))
export const badCopy = () => told(wrong)
export const longCopy = () => told(lengthy)
if (process.argv[1]?.endsWith('copy.mjs')) {
  if (process.argv[2] === '--check') { const bad = [...badCopy().map((one) => `COPY_WORD ${one}`), ...longCopy().map((one) => `COPY_LONG ${one}`)]; for (const one of bad) console.error(one); if (bad.length) process.exit(1); console.log(`문구 ${everyCopy().length}곳, 쓰지 않는 말과 긴 설명 없음`) }
  else for (const { file, line, use, text } of everyCopy()) console.log(`${file}:${line}\t${use}\t${text}`)
}

// contracts/studio-v1.schema.json 을 읽어 화면이 쓰는 자료형을 만든다. --check 는 파일이 최신인지 확인만 한다.
import { createHash } from 'node:crypto'
import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const source = fileURLToPath(new URL('../../../contracts/studio-v1.schema.json', import.meta.url))
const target = fileURLToPath(new URL('../src/engine/contract.ts', import.meta.url))
const bytes = readFileSync(source)
const digest = createHash('sha256').update(bytes).digest('hex')
const schema = JSON.parse(bytes.toString('utf8'))

const nullable = (type, node) => (Array.isArray(node.type) && node.type.includes('null') ? `${type} | null` : type)

function render(node, depth) {
  if (node === true || node === undefined || Object.keys(node).length === 0) return 'unknown'
  if (node.$ref) {
    const path = node.$ref.split('/').slice(1)
    // 이름 있는 정의는 이름으로, 정의 안쪽을 가리키면 그 자리의 형태를 그대로 쓴다.
    return path.length === 2 && path[0] === '$defs' ? path[1] : render(path.reduce((at, key) => at[key], schema), depth)
  }
  if (node.const !== undefined) return JSON.stringify(node.const)
  if (node.enum) return node.enum.map((value) => JSON.stringify(value)).join(' | ')
  const options = node.oneOf ?? node.anyOf
  if (options) return options.map((option) => render(option, depth)).join(' | ')
  const types = [node.type].flat().filter((type) => type !== 'null')
  if (types.includes('array')) return nullable(`Array<${render(node.items, depth)}>`, node)
  if (types.includes('object') || node.properties) {
    if (!node.properties) {
      const value = node.additionalProperties && node.additionalProperties !== true ? render(node.additionalProperties, depth) : 'unknown'
      return nullable(node.additionalProperties === false ? 'Record<string, never>' : `Record<string, ${value}>`, node)
    }
    const pad = '  '.repeat(depth + 1)
    const fields = Object.entries(node.properties).map(([key, value]) =>
      `${pad}${key}${node.required?.includes(key) ? '' : '?'}: ${render(value, depth + 1)}`)
    if (!fields.length) return 'Record<string, never>'
    return nullable(`{\n${fields.join('\n')}\n${'  '.repeat(depth)}}`, node)
  }
  return nullable(types.map((type) => ({ integer: 'number', number: 'number', string: 'string', boolean: 'boolean' })[type] ?? 'unknown').join(' | '), node)
}

const methods = new Map()
for (const { properties: p } of schema.oneOf) {
  if (!p.method?.const) continue
  const entry = methods.get(p.method.const) ?? {}
  if (p.params) entry.params = render(p.params, 1)
  if (p.result) entry.result = render(p.result, 1)
  methods.set(p.method.const, entry)
}

const output = [
  '// scripts/contract.mjs 로 생성한다. 직접 고치지 않는다.',
  `export const CONTRACT_SHA256 = '${digest}'`,
  '',
  ...Object.entries(schema.$defs).map(([name, node]) => `export type ${name} = ${render(node, 0)}\n`),
  'export interface Methods {',
  ...[...methods].map(([name, { params, result }]) => `  '${name}': { params: ${params}; result: ${result} }`),
  '}',
  '',
  `export const METHODS = ${JSON.stringify([...methods.keys()], null, 2)} as const`,
  ''
].join('\n')

if (process.argv.includes('--check')) {
  if (!existsSync(target) || readFileSync(target, 'utf8') !== output) {
    console.error('계약 자료형이 contracts/studio-v1.schema.json 과 다릅니다. npm run contract 를 실행하고 변경 내용을 검토하세요.')
    process.exit(1)
  }
  console.log(`계약 ${digest} · 메서드 ${methods.size}개`)
} else {
  writeFileSync(target, output)
  console.log(`${methods.size} methods, ${digest}`)
}

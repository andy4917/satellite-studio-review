import { execFile } from 'node:child_process'
import { strict as assert } from 'node:assert'
import { fileURLToPath } from 'node:url'

function samples() {
  const lists = []
  let seed = 4917
  const next = () => seed = seed * 48271 % 2147483647
  for (const Type of [Float32Array, Float64Array]) {
    const Bits = Type === Float32Array ? Uint32Array : BigUint64Array
    const atoms = Type.of(0, -0, 1, -1, 10.0049999, -10.0050001, Infinity, -Infinity, NaN)
    const words = [...new Bits(atoms.buffer), Type === Float32Array ? 0xffc12345 : 0xfff8000000000123n]
    function include(raw) {
      const bits = new Bits(raw.length + 2)
      bits.set(raw, 1)
      const input = new Type(bits.buffer, Type.BYTES_PER_ELEMENT, raw.length)
      lists.push({ input, line: (Type.BYTES_PER_ELEMENT * 8) + ' ' + raw.join(' ') })
    }
    function all(row) {
      include(row)
      if (row.length < 3) for (const word of words) all([...row, word])
    }
    all([])
    for (let n = 0; n < 8; n++) {
      const raw = Array.from({ length: 512 }, () => {
        if (next() % 4 === 0) return words[next() % words.length]
        const hi = next() * 2 + (next() & 1)
        return Type === Float32Array ? hi : (BigInt(hi) << 32n) | BigInt(next() * 2 + (next() & 1))
      })
      include(raw)
    }
  }
  return lists
}

export async function compareRanks(bySize) {
  const cases = samples()
  const { stdout, stderr } = await new Promise((resolve, reject) => {
    const file = fileURLToPath(new URL('./proof/Rank.lean', import.meta.url))
    const run = execFile(process.env.LEAN || 'lean', ['--run', file], { windowsHide: true, maxBuffer: 1 << 24 },
      (err, stdout, stderr) => err ? reject(err) : resolve({ stdout, stderr }))
    run.stdin.on('error', reject)
    run.stdin.end(cases.map(({ line }) => line + '\n').join(''))
  })
  const proofs = stderr.trim().split(/\r?\n/).map(line => line.split(' ')[0])
  assert.deepEqual(proofs, ['Rank.encoded', 'Rank.exactOrder', 'Rank.significantFirst', 'Rank.permutation', 'Rank.sorted'])
  const results = stdout.replace(/\r/g, '').split('\n')
  assert.equal(results.pop(), '')
  assert.equal(results.length, cases.length)
  for (const [i, { input, line }] of cases.entries()) {
    const original = new Uint8Array(input.buffer).slice()
    const order = bySize(input)
    assert.ok(order instanceof Uint32Array, 'RANK_INDEX_TYPE')
    assert.equal('rank ' + order.join(), results[i], 'RANK_ORDER ' + i + ' ' + line.slice(0, 140))
    assert.deepEqual(new Uint8Array(input.buffer), original, 'RANK_MUTATION ' + i)
  }
  return cases.length
}

import { strict as assert } from 'node:assert'
import { execFile } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { TILE, TileSlots, atlasOf, sheetSize, slotOrigin } from '../ui/src/map/atlas.ts'

const inputs = [], expected = []
const add = (args, reply) => { inputs.push(args.join(',')); expected.push(reply) }
let seed = 4917
const next = () => seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
const atoms = [undefined, NaN, 0, -0, -10.0050001, 10.0049999, 255, 256, 65535, 65536, Number.MIN_VALUE]

function geometry(TilePlane, tileAt) {
  const indices = Float64Array.from({ length: TILE * TILE }, (_, i) => i)
  const sizes = [1, 2, TILE - 1, TILE, TILE + 1, 2 * TILE - 1, 2 * TILE, 2 * TILE + 1, 4000, 5000]
  const points = bound => [...new Set([0, 1, TILE - 1, TILE, bound - 2, bound - 1, next() % bound].filter(i => i >= 0 && i < bound))]
  for (const h of sizes) for (const w of sizes) {
    const plane = new TilePlane(h, w)
    for (const y of points(h)) for (const x of points(w)) {
      const i = Math.floor(y / TILE) * Math.ceil(w / TILE) + Math.floor(x / TILE)
      const tile = tileAt(i, h, w)
      if (!plane.blocks[i]) plane.store(tile, indices.subarray(0, tile.width * tile.height))
      const offset = plane.get(y, x)
      assert.equal(offset, (y - tile.row) * tile.width + x - tile.column)
      add([0, TILE, h, w, y, x], 'g ' + [tile.height, tile.width, offset].join(' '))
    }
    assert(Number.isNaN(plane.get(h, 0)) && Number.isNaN(plane.get(0, w)))
  }
}

function trace(TilePlane, tileAt, events) {
  const w = TILE + 2, plane = new TilePlane(1, w)
  const line = [], oracle = new Array(w).fill(0)
  const token = (block, x) => !plane.blocks[block] ? 0 : atoms.findIndex(v => Object.is(v, plane.get(0, block * TILE + x)))
  for (const [t, i, ...values] of events) {
    line.push([2, TILE, t, i, ...values].join(','))
    const tile = tileAt(t, 1, w)
    if (values.length) {
      plane.store(tile, values.map(v => atoms[v]))
      for (let j = 0; j < tile.width; j++) oracle[tile.column + j] = values.length === 1 ? values[0] : values[j]
    }
    const got = token(t, i), other = token(1 - t, 0)
    assert.equal(got, oracle[tile.column + i])
    assert.equal(other, oracle[(1 - t) * TILE])
    assert.equal(plane.complete, !!(oracle[0] && oracle[TILE]))
    const hits = plane.histogram(2, 2, true)[0]
    expected.push('s ' + [hits, plane.count, plane.blocks[t]?.length ?? 0, got, other].join(' '))
  }
  let peak = -1
  for (const index of oracle) if (index && !Number.isNaN(atoms[index])) peak = Math.max(peak, Math.abs(atoms[index]))
  assert.equal(plane.peak, peak)
  const dense = plane.dense()
  for (let i = 0; i < w; i++) assert(Object.is(dense[i], atoms[oracle[i]] ?? NaN), 'TILE_DENSE')
  inputs.push(line.join(' '))
}

function sequences(TilePlane, tileAt) {
  const events = [[0, 0], [1, 1], [0, TILE - 1, 1], [0, 0, 2], [0, 5, 9], [1, 1, 3, 2], [1, 0, 1, 1], [1, 1, 4, 5]]
  function enumerate(prefix) {
    if (prefix.length) trace(TilePlane, tileAt, prefix)
    if (prefix.length < 3) for (const event of events) enumerate([...prefix, event])
  }
  enumerate([])
  const atom = () => 1 + next() % (atoms.length - 1)
  for (let run = 0; run < 4; run++) {
    const list = Array.from({ length: 4096 }, () => {
      const t = next() >>> 31, i = next() % (t ? 2 : TILE)
      return next() % 3 === 0 ? [t, i] : t ? [t, i, atom(), atom()] : [t, i, atom()]
    })
    trace(TilePlane, tileAt, list)
  }
}

function shapes(unpack) {
  const fields = { samplesI32: 4, valuesF64: 8, networkU8: 1 }
  const bytes = n => Buffer.alloc(n).toString('base64')
  for (const n of [1, 2, 3, 256, 65536]) {
    const tile = { index: 0, row: 0, column: 0, width: n <= TILE ? n : TILE, height: n <= TILE ? 1 : TILE }
    const answer = { window: tile, isExample: false, supportU8: bytes(1), networkU8: bytes(1), valuesF64: bytes(8), samplesI32: bytes(4), fitRmseMmF64: null }
    for (const [name, width] of Object.entries(fields)) {
      for (const length of new Set([0, width - 1, width, width + 1, n * width - 1, n * width, n * width + 1])) {
        let valid = true
        try { unpack([{ ...answer, [name]: bytes(length) }], [tile], false) }
        catch (e) { assert.equal(e.code, 'engine_invalid_tile'); valid = false }
        add([1, n, width, length], 'v ' + Number(valid))
      }
    }
    const broken = [{ valuesF64: '???' }, { supportU8: '/w==' }, { networkU8: '/w==' }, { samplesI32: '/////w==' }, { window: { ...tile, column: 1 } }]
    for (const row of broken) assert.throws(() => unpack([{ ...answer, ...row }], [tile], false), { code: 'engine_invalid_tile' })
    assert.throws(() => unpack([], [tile], false), { code: 'engine_invalid_tile' })
  }
}

function ranks(TilePlane, tileAt, byTileSize, jointBins) {
  for (const n of [1, 2, 255, 65536, 1000001, 20000000]) {
    for (const lo of [1, 2, 127, 256, 65536]) for (const hi of [1, 2, 4, 255, 8192, 32768]) {
      if (lo > n || hi > n) continue
      const bins = jointBins(n, lo, hi)
      add([3, n, lo, hi], 'm ' + (bins ? 4 * bins : 6 * n))
    }
  }
  for (const kind of ['wide', 'constant', 'few', 'many', 'mixed']) {
    const w = kind === 'wide' ? 259 : 1003, h = kind === 'wide' ? 257 : 999
    const plane = new TilePlane(h, w)
    const oracle = new (w * h > 1_000_000 ? Float32Array : Float64Array)(w * h)
    for (let t = Math.ceil(w / TILE) * Math.ceil(h / TILE) - 1; t >= 0; t--) {
      const tile = tileAt(t, h, w)
      const a = Array.from({ length: tile.height * tile.width }, (_, i) => {
        const at = (tile.row + Math.floor(i / tile.width)) * w + tile.column + i % tile.width
        const sample = kind === 'constant' ? 3 : kind === 'mixed' && t % 2 ? t :
          kind === 'many' && next() % 8 ? (next() - 2 ** 31) / (1 + next()) : atoms[1 + next() % (atoms.length - 1)]
        oracle[at] = sample
        return sample
      })
      plane.store(tile, a)
    }
    for (const [n, far, centred] of [[48, 400, true], [16, 2, false], [48, 1, true]]) {
      const bins = new Array(n).fill(0)
      for (let i = 0; i < oracle.length; i++) {
        const v = oracle[i]
        if (Number.isNaN(v)) continue
        const ratio = centred ? (v / far + 1) * 0.5 : v / far
        bins[ratio <= 0 ? 0 : ratio >= 1 ? n - 1 : Math.floor(ratio * n)]++
      }
      const snapshot = plane.histogram(n, far, centred)
      assert.deepEqual(snapshot, bins)
      snapshot.fill(-1)
      assert.deepEqual(plane.histogram(n, far, centred), bins)
    }
    assert.deepEqual(plane.dense(), oracle)
    const order = byTileSize(plane), seen = new Uint8Array(oracle.length)
    let prev = Infinity, at = -1, low = -1, high = -1, empty = 0, total = 0
    for (let i = 0; i < oracle.length; i++) {
      const j = order ? order[i] : i
      const mag = Number.isNaN(oracle[j]) ? -1 : Math.abs(oracle[j])
      if (!(j < seen.length) || seen[j] || mag > prev || mag === prev && j <= at) throw Error('TILE_SORT ' + kind + ' ' + i)
      seen[j] = 1
      prev = mag; at = j
      if (oracle[i] < 0 && (low < 0 || oracle[i] < oracle[low])) low = i
      if (oracle[i] > 0 && (high < 0 || oracle[i] > oracle[high])) high = i
      if (Number.isNaN(oracle[i])) empty++
    }
    if (order) assert.equal(order.length, seen.length)
    assert.deepEqual(plane.extremes(), [low, high])
    plane.visit((value, count) => { total += count; if (Number.isNaN(value)) empty -= count })
    assert.equal(total, oracle.length)
    assert.equal(empty, 0)
  }
}

function slots() {
  const replay = (keys, n) => {
    const placed = new Map(), slots = new TileSlots(n)
    assert(slots.address.every(x => x === -1))
    inputs.push(keys.map(k => {
      if (!placed.has(k)) placed.set(k, placed.size)
      slots.fixed[k] = 1
      const index = slots.assign(k)
      assert.equal(index, placed.get(k))
      assert(Number.isNaN(slots.fixed[k]))
      expected.push('a ' + index + ' ' + placed.size)
      return '4,' + k
    }).join(' '))
    for (let j = 0; j < n; j++) assert.equal(slots.address[j], placed.get(j) ?? -1)
  }
  function enumerate(prefix) {
    if (prefix.length) replay(prefix, 3)
    if (prefix.length < 4) for (let k = 0; k < 3; k++) enumerate([...prefix, k])
  }
  enumerate([])
  for (let i = 0; i < 4; i++) replay(Array.from({ length: 1024 }, () => (next() >>> 8) % 320), 320)
  for (const [h, w] of [[1, 1], [TILE - 1, 9 * TILE], [TILE + 1, 1], [7 * TILE, TILE + 1], [4000, 5000]]) {
    const count = Math.ceil(h / TILE) * Math.ceil(w / TILE)
    for (const limit of [TILE, 4 * TILE, 32 * TILE, 64 * TILE]) {
      const atlas = atlasOf(h, w, limit)
      if (!atlas) { assert(count > (limit / TILE) ** 2); continue }
      const { across, width, height } = atlas
      for (const n of new Set([1, count, Math.min(count, across), Math.min(count, across + 1), 1 + next() % count])) {
        const bounds = sheetSize(across, width, height, n)
        assert(bounds.width <= limit && bounds.height <= limit)
        for (let i = 0; i < n; i++) {
          const { x, y } = slotOrigin(i, across)
          assert(x + Math.min(w, TILE) <= bounds.width && y + Math.min(h, TILE) <= bounds.height)
          add([5, TILE, across, n, i, width, height], 'p ' + [x, y, bounds.width, bounds.height].join(' '))
        }
      }
    }
  }
}

function orderChanges(TilePlane, tileAt, tableOrder) {
  const tile = tileAt(0, 1, 1)
  function replay(steps) {
    const plane = new TilePlane(1, 1)
    plane.store(tile, [0])
    const query = tableOrder(plane)
    let last = null, cached = 0
    inputs.push(steps.map(action => {
      const write = action >>> 1, size = action & 1
      if (write) plane.store(tile, [plane.version])
      const found = query(!!size)
      assert.equal(!!found, !!size)
      const changed = Number(!!size && last !== found)
      if (changed) { last = found; cached = plane.version }
      expected.push('r ' + [plane.version, cached, changed].join(' '))
      return '6,' + write + ',' + size
    }).join(' '))
  }
  function enumerate(prefix) {
    if (prefix.length) replay(prefix)
    if (prefix.length < 4) for (let i = 0; i < 4; i++) enumerate([...prefix, i])
  }
  enumerate([])
  for (let i = 0; i < 4; i++) replay(Array.from({ length: 2048 }, () => next() >>> 30))
  const plane = new TilePlane(1, 2), pair = tileAt(0, 1, 2), query = tableOrder(plane)
  plane.store(pair, [10.0049999, -10.0050001])
  assert.deepEqual(query(true), Uint32Array.of(1, 0))
  assert.equal(query(false), null)
  plane.store(pair, [10.0050001, -10.0049999])
  assert.deepEqual(query(true), Uint32Array.of(0, 1))
}

export async function compareTiles() {
  const { TilePlane, tileAt } = await import('../ui/src/map/plane.ts')
  const { unpack } = await import('../ui/src/map/unpack.ts')
  const { byTileSize, jointBins, tableOrder } = await import('../ui/src/screens/rows.ts')
  geometry(TilePlane, tileAt)
  sequences(TilePlane, tileAt)
  shapes(unpack)
  ranks(TilePlane, tileAt, byTileSize, jointBins)
  slots()
  orderChanges(TilePlane, tileAt, tableOrder)
  const file = fileURLToPath(new URL('./proof/Tiles.lean', import.meta.url))
  const { stdout, stderr } = await new Promise((resolve, reject) => {
    const run = execFile(process.env.LEAN || 'lean', ['--run', file], { windowsHide: true, maxBuffer: 1 << 24 },
      (error, stdout, stderr) => error ? reject(error) : resolve({ stdout, stderr }))
    run.stdin.on('error', reject)
    run.stdin.end(inputs.join('\n') + '\n')
  })
  assert.deepEqual(stderr.trim().split(/\r?\n/).map(line => line.split(' ')[0]),
    ['Tiles.bounded', 'Tiles.unchanged', 'Tiles.counts', 'Tiles.shape', 'Tiles.published', 'Tiles.untouched', 'Tiles.budget',
      'Tiles.stable', 'Tiles.fresh', 'Tiles.contained', 'Tiles.current'])
  const results = stdout.replace(/\r/g, '').split('\n')
  assert.equal(results.pop(), '')
  assert.equal(results.length, expected.length)
  for (const [i, line] of expected.entries()) assert.equal(results[i], line, 'TILE_STEP ' + i)
  return results.length
}

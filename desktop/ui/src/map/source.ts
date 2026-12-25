import { asError, call, EngineError, isAbort } from '../engine/client'
import type { Dataset, GeoRasterInfo, GeoRasterTile, MapPreview, Methods, VelocityReport } from '../engine/contract'
import { NETWORK_ORDER, SUPPORT_ORDER, VELOCITY_ORDER } from '../engine/text'
import { useApp } from '../state/app'
import { periodOf, relativeOf, trueCause, type Conditions, type LayerName } from '../state/study'
import { TILE } from './atlas'

export interface Tile { index: number; row: number; column: number; height: number; width: number }
export type Plane = Float64Array | Float32Array
type Parts = Partial<Record<LayerName, ArrayLike<number | null>>>

interface Reader {
  read(tiles: Tile[], layer: LayerName, signal: AbortSignal): Promise<Parts[]>
  batch(layer: LayerName): number
  next?: Partial<Record<LayerName, LayerName>>
}
interface Batch { layer: LayerName; tiles: Set<number>; abort: AbortController }

export class GridSource {
  readonly planes: Partial<Record<LayerName, Plane>> = {}
  readonly loaded: Partial<Record<LayerName, Uint8Array>> = {}
  private readonly peaks: Partial<Record<LayerName, number>> = {}
  readonly across: number
  readonly down: number
  readonly tiles: number
  error: EngineError | null = null
  private seen: number[] = []
  private near: number[] = []
  private layer: LayerName = 'value'
  private readonly active = new Set<Batch>()
  private readonly refused = new Set<LayerName>()
  private readonly listeners = new Set<(tile: Tile | null, layer: LayerName) => void>()
  private closed = false

  constructor(readonly key: string, readonly height: number, readonly width: number, readonly unit: string,
    readonly layers: LayerName[], private readonly reader: Reader) {
    this.across = Math.ceil(width / TILE)
    this.down = Math.ceil(height / TILE)
    this.tiles = this.across * this.down
  }

  tile(index: number): Tile {
    const row = Math.floor(index / this.across) * TILE, column = (index % this.across) * TILE
    return { index, row, column, height: Math.min(TILE, this.height - row), width: Math.min(TILE, this.width - column) }
  }

  isLoaded(layer: LayerName, index: number) { return this.loaded[layer]?.[index] === 1 }
  progress(layer: LayerName) { return { read: this.seen.filter((index) => this.isLoaded(layer, index)).length, total: this.seen.length } }
  count(layer: LayerName) { let done = 0; for (const flag of this.loaded[layer] ?? []) done += flag; return done }
  has(layer: LayerName, row: number, column: number) {
    return this.isLoaded(layer, Math.floor(row / TILE) * this.across + Math.floor(column / TILE))
  }
  at(layer: LayerName, row: number, column: number): number | null {
    const value = this.planes[layer]?.[row * this.width + column]
    return value === undefined || Number.isNaN(value) ? null : value
  }

  subscribe(listener: (tile: Tile | null, layer: LayerName) => void) {
    this.listeners.add(listener)
    return () => void this.listeners.delete(listener)
  }

  want(layer: LayerName, seen: number[], near: number[] = []) {
    const moved = layer !== this.layer || seen.length !== this.seen.length || seen.some((index, i) => index !== this.seen[i])
    this.layer = layer
    this.seen = seen
    this.near = near
    this.refused.delete(layer)
    const wanted = new Set(seen)
    for (const batch of this.active) {
      const useful = batch.layer === layer || batch.layer === this.reader.next?.[layer]
      if (useful && [...batch.tiles].some((index) => wanted.has(index))) continue
      batch.abort.abort()
      this.active.delete(batch)
    }
    this.pump()
    if (moved) queueMicrotask(() => { if (!this.closed) this.tell(null, layer) })
  }

  retry() { this.error = null; this.tell(null, this.layer); this.pump() }
  private tell(tile: Tile | null, layer: LayerName) { this.listeners.forEach((listener) => listener(tile, layer)) }

  private pump() {
    if (this.closed || this.error) return
    for (const layer of [this.layer, this.reader.next?.[this.layer]]) {
      if (!layer || this.refused.has(layer)) continue
      const busy = new Set([...this.active].filter((batch) => batch.layer === layer).flatMap((batch) => [...batch.tiles]))
      const missing = (list: number[]) => list.filter((index) => !busy.has(index) && !this.isLoaded(layer, index))
      const waiting = missing(this.seen), spare = missing(this.near)
      const size = Math.max(1, this.reader.batch(layer))
      while (waiting.length) {
        if (this.active.size >= 2) return
        // 묶음은 원본을 한 번만 열기 때문에 빈자리를 둘레의 조각으로 채워도 거의 늦어지지 않는다. 옆으로 옮길 때 바로 보인다.
        const chosen = waiting.splice(0, size)
        if (size > 1) chosen.push(...spare.splice(0, size - chosen.length))
        this.fetch(layer, chosen)
      }
    }
  }

  private fetch(layer: LayerName, indices: number[]) {
    const batch: Batch = { layer, tiles: new Set(indices), abort: new AbortController() }
    const tiles = indices.map((index) => this.tile(index))
    this.active.add(batch)
    this.reader.read(tiles, layer, batch.abort.signal).then((answers) => {
      this.active.delete(batch)
      if (this.closed || batch.abort.signal.aborted) return
      answers.forEach((parts, i) => { for (const name of Object.keys(parts) as LayerName[]) this.store(name, tiles[i]!, parts[name]!) })
      answers.forEach((parts, i) => { for (const name of Object.keys(parts) as LayerName[]) this.tell(tiles[i]!, name) })
      this.pump()
    }, (error: unknown) => {
      this.active.delete(batch)
      if (this.closed || isAbort(error) || batch.abort.signal.aborted) return
      if (layer !== this.layer) { this.refused.add(layer); return }
      this.error = asError(error)
      this.tell(null, layer)
    })
  }

  private store(name: LayerName, tile: Tile, values: ArrayLike<number | null>) {
    const cells = this.height * this.width
    const plane = this.planes[name] ??= (cells > 1_000_000 ? new Float32Array(cells) : new Float64Array(cells)).fill(NaN)
    const flags = this.loaded[name] ??= new Uint8Array(this.tiles)
    let peak = this.peaks[name] ?? -1
    for (let r = 0; r < tile.height; r++)
      for (let c = 0; c < tile.width; c++) {
        const value = values[r * tile.width + c]
        plane[(tile.row + r) * this.width + tile.column + c] = value ?? NaN
        if (value != null && Math.abs(value) > peak) peak = Math.abs(value)
      }
    if (peak >= 0) this.peaks[name] = peak
    flags[tile.index] = 1
  }

  magnitude(layer: LayerName): number {
    const plane = this.planes[layer]
    if (!plane) return 0
    const step = Math.max(1, Math.floor(plane.length / 40_000))
    const sizes: number[] = []
    for (let i = 0; i < plane.length; i += step) { const value = plane[i]!; if (!Number.isNaN(value)) sizes.push(Math.abs(value)) }
    if (!sizes.length) return 0
    sizes.sort((a, b) => a - b)
    return sizes.length < 200 ? sizes.at(-1)! : sizes[Math.floor(sizes.length * 0.98)]!
  }

  blank(layer: LayerName) { return this.peaks[layer] === undefined }
  peak(layer: LayerName) { return this.peaks[layer] ?? 0 }

  close() { this.closed = true; for (const { abort } of this.active) abort.abort(); this.active.clear(); this.listeners.clear() }
}

const windowOf = ({ row, column, height, width }: Tile) => ({ row, column, height, width })
const codes = (order: readonly string[], names: string[]) => names.map((name) => order.indexOf(name))
const windows = () => useApp.getState().limits?.previewWindows ?? 1

const previews = (projectId: string, item: Dataset, conditions: Conditions, tiles: Tile[], signal: AbortSignal): Promise<MapPreview[]> =>
  call('analysis.previewBatch', { projectId, datasetId: item.id, period: periodOf(conditions), relativeTo: relativeOf(conditions), windows: tiles.map(windowOf) }, { signal, background: true })
    .catch(async (reason) => { throw await trueCause(reason, { projectId, datasetId: item.id }) })
const reasons = (answer: MapPreview): Parts => ({ network: codes(NETWORK_ORDER, answer.network), support: codes(SUPPORT_ORDER, answer.support) })

export function previewSource(projectId: string, item: Dataset, conditions: Conditions, onExample: (example: boolean) => void = () => {}): GridSource {
  const velocity = conditions.measure === 'velocity'
  return new GridSource(`preview:${JSON.stringify(conditions)}`, item.grid.height, item.grid.width, velocity ? 'mm/year' : 'mm',
    ['value', 'support', 'samples', ...(velocity ? ['rmse' as const] : []), 'network'], {
      batch: windows,
      async read(tiles, _layer, signal) {
        const answers = await previews(projectId, item, conditions, tiles, signal)
        if (answers[0]) onExample(answers[0].isExample)
        return answers.map((answer) => ({ value: answer.values, samples: answer.samples, ...reasons(answer), ...(answer.fitRmseMm ? { rmse: answer.fitRmseMm } : {}) }))
      }
    })
}

const tiffWindow = (path: string, version: string | null, window: ReturnType<typeof windowOf>, signal: AbortSignal) => call('geotiff.window', { path, window, sourceVersion: version }, { signal, background: true })

export async function resultSource(projectId: string, jobId: string, item: Dataset, conditions: Conditions, signal: AbortSignal): Promise<GridSource> {
  const results = await call('job.results', { projectId, jobId }, { signal })
  const path = (name: string) => results.products.find((product) => product.artifact.name === name)?.path
  const files: Partial<Record<LayerName, string>> = { value: path('map.tif'), samples: path('map-samples.tif'), rmse: path('map-fit-rmse.tif') }
  const layers = (['value', 'support', 'samples', 'rmse', 'network'] as const).filter((name) => name === 'network' || name === 'support' || files[name])
  const versions = Object.fromEntries(await Promise.all(Object.entries(files).filter(([, path]) => path).map(async ([name, path]) => [name, (await call('geotiff.inspect', { path: path! }, { signal })).sourceVersion]))) as Partial<Record<LayerName, string>>
  const file = (name: LayerName, tile: Tile, signal: AbortSignal) => tiffWindow(files[name]!, versions[name]!, windowOf(tile), signal).then(({ values }) => values, (reason) => { throw asError(reason).code === 'source_changed' ? new EngineError('output_changed', '') : reason })
  return new GridSource(`result:${jobId}`, item.grid.height, item.grid.width, conditions.measure === 'velocity' ? 'mm/year' : 'mm', layers, {
    batch: (layer) => layer === 'support' || layer === 'network' ? windows() : 1,
    next: { value: 'support', samples: 'support', rmse: 'support' },
    async read(tiles, layer, signal) {
      if (layer === 'support' || layer === 'network') return (await previews(projectId, item, conditions, tiles, signal)).map(reasons)
      return Promise.all(tiles.map(async (tile): Promise<Parts> => {
        if (layer === 'rmse') return { rmse: await file('rmse', tile, signal) }
        const [value, samples] = await Promise.all([file('value', tile, signal), file('samples', tile, signal)])
        return { value, samples }
      }))
    }
  })
}

export const readHistory = (projectId: string, item: Dataset, relativeTo: ReturnType<typeof relativeOf>, signal: AbortSignal) => Promise.all(item.dates.map(async (date) =>
  (await call('analysis.preview', { projectId, datasetId: item.id, period: { measure: 'epoch', end: date }, relativeTo, window: { row: 0, column: 0, height: item.grid.height, width: item.grid.width } }, { signal, background: true })).values))

export type VelocityRequest = Pick<Methods['raster.velocity']['params'], 'path' | 'maskPath' | 'coherencePath' | 'coherenceThreshold'>
export function velocitySource(input: VelocityRequest, report: VelocityReport): GridSource {
  const { height, width } = report.grid
  return new GridSource(`velocity:${JSON.stringify([input, report.sources])}`, height, width, 'mm/year',
    ['value', 'status', ...(report.hasSourceStd ? ['std' as const] : []), ...(input.coherencePath ? ['coherence' as const] : [])], {
      batch: windows,
      async read(tiles, _layer, signal) {
        const answers = await call('raster.velocityWindows', { input, sources: report.sources, windows: tiles.map(windowOf) }, { signal, background: true })
        return answers.map(({ values, support, sourceStd, temporalCoherence }) => ({
          value: values, status: support.map((name, index) => VELOCITY_ORDER.indexOf(name === 'numeric' && values[index] === 0 ? 'zero' : name)),
          ...(sourceStd ? { std: sourceStd } : {}), ...(temporalCoherence ? { coherence: temporalCoherence } : {})
        }))
      }
    })
}

export function tiffSource(path: string, { grid, unit, sourceVersion }: GeoRasterInfo): GridSource {
  return new GridSource(`tiff:${path}:${sourceVersion}`, grid.height, grid.width, unit, ['value'], {
    batch: () => 1,
    read: (tiles, _layer, signal) => Promise.all(tiles.map(async (tile) => ({ value: (await tiffWindow(path, sourceVersion, windowOf(tile), signal)).values })))
  })
}

export async function readPlane(path: string, height: number, width: number, signal: AbortSignal): Promise<Int32Array> {
  const plane = new Int32Array(height * width)
  let version: string | null = null
  for (let row = 0; row < height; row += 512)
    for (let column = 0; column < width; column += 512) {
      const window = { row, column, height: Math.min(512, height - row), width: Math.min(512, width - column) }
      const { values, source }: GeoRasterTile = await tiffWindow(path, version, window, signal)
      version = source.sourceVersion
      for (let r = 0; r < window.height; r++)
        for (let c = 0; c < window.width; c++) plane[(row + r) * width + column + c] = values[r * window.width + c] ?? 0
    }
  return plane
}

import { asError, call, EngineError, isAbort } from '../engine/client'
import type { Dataset, GeoRasterInfo, GeoRasterTile, Methods, VelocityReport } from '../engine/contract'
import { NETWORK_ORDER, SUPPORT_ORDER, VELOCITY_ORDER } from '../engine/text'
import { useApp } from '../state/app'
import { periodOf, relativeOf, trueCause, type Conditions, type LayerName } from '../state/study'
import { TILE, TILE_CELLS, windowsOf } from './atlas'
import { tileAt, TilePlane, type Tile, type Samples } from './plane'
import { unpack } from './unpack'

export type { Tile } from './plane'
type Parts = Partial<Record<LayerName, Samples>>

interface Reader {
  read(tiles: Tile[], layer: LayerName, signal: AbortSignal): Promise<Parts[]>
  batch(layer: LayerName): number
  next?: Partial<Record<LayerName, LayerName>>
}
interface Batch { layer: LayerName; tiles: Set<number>; abort: AbortController }

export class GridSource {
  readonly planes: Partial<Record<LayerName, TilePlane>> = {}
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

  tile(index: number): Tile { return tileAt(index, this.height, this.width) }

  isLoaded(layer: LayerName, index: number) { return this.planes[layer]?.blocks[index] !== undefined }
  progress(layer: LayerName) { return { read: this.seen.filter((index) => this.isLoaded(layer, index)).length, total: this.seen.length } }
  count(layer: LayerName) { return this.planes[layer]?.count ?? 0 }
  has(layer: LayerName, row: number, column: number) {
    return this.isLoaded(layer, Math.floor(row / TILE) * this.across + Math.floor(column / TILE))
  }
  at(layer: LayerName, row: number, column: number): number | null {
    const value = this.planes[layer]?.get(row, column)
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

  private store(name: LayerName, tile: Tile, values: Samples) {
    const plane = this.planes[name] ??= new TilePlane(this.height, this.width)
    plane.store(tile, values)
  }

  magnitude(layer: LayerName) { return this.planes[layer]?.magnitude() ?? 0 }
  blank(layer: LayerName) { return (this.planes[layer]?.peak ?? -1) < 0 }
  peak(layer: LayerName) { return Math.max(0, this.planes[layer]?.peak ?? 0) }

  close() { this.closed = true; for (const { abort } of this.active) abort.abort(); this.active.clear(); this.listeners.clear() }
}

const windowOf = ({ row, column, height, width }: Tile) => ({ row, column, height, width })
const codes = (order: readonly string[], names: string[]) => names.map((name) => order.indexOf(name))
const windows = () => useApp.getState().limits?.previewWindows ?? 1

async function previews(projectId: string, item: Dataset, conditions: Conditions, tiles: Tile[], signal: AbortSignal,
  target: 'reasons' | { onExample: (example: boolean) => void }): Promise<Parts[]> {
  const params = { projectId, datasetId: item.id, period: periodOf(conditions), relativeTo: relativeOf(conditions), windows: tiles.map(windowOf) }
  const options = { signal, background: true }
  try {
    if (item.grid.width * item.grid.height > TILE_CELLS) {
      const answers = await call('analysis.previewTiles', params, options)
      const parts = unpack(answers, tiles, target === 'reasons')
      if (answers[0] && target !== 'reasons') target.onExample(answers[0].isExample)
      return parts
    }
    const answers = await call('analysis.previewBatch', params, options)
    if (answers[0] && target !== 'reasons') target.onExample(answers[0].isExample)
    return answers.map(answer => ({
      network: codes(NETWORK_ORDER, answer.network), support: codes(SUPPORT_ORDER, answer.support),
      ...(target !== 'reasons' ? { value: answer.values, samples: answer.samples, ...(answer.fitRmseMm ? { rmse: answer.fitRmseMm } : {}) } : {})
    }))
  } catch (reason) { throw await trueCause(reason, { projectId, datasetId: item.id }) }
}

export function previewSource(projectId: string, item: Dataset, conditions: Conditions, onExample: (example: boolean) => void = () => {}): GridSource {
  const velocity = conditions.measure === 'velocity'
  return new GridSource(`preview:${JSON.stringify(conditions)}`, item.grid.height, item.grid.width, velocity ? 'mm/year' : 'mm',
    ['value', 'support', 'samples', ...(velocity ? ['rmse' as const] : []), 'network'], {
      batch: windows,
      read: (tiles, _layer, signal) => previews(projectId, item, conditions, tiles, signal, { onExample })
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
      if (layer === 'support' || layer === 'network') return previews(projectId, item, conditions, tiles, signal, 'reasons')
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
  const capacity = useApp.getState().limits?.geoTiffWindowCells ?? TILE_CELLS
  for (const window of windowsOf(height, width, capacity)) {
    const { values, source }: GeoRasterTile = await tiffWindow(path, version, window, signal)
    version = source.sourceVersion
    for (let r = 0; r < window.height; r++)
      for (let c = 0; c < window.width; c++) plane[(window.row + r) * width + window.column + c] = values[r * window.width + c] ?? 0
  }
  return plane
}

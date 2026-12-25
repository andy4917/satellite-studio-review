import { create } from 'zustand'
import { asError, call, EngineError, isAbort } from '../engine/client'
import type { TerrainInput } from '../engine/contract'
import { host } from '../engine/host'
import { aspectOf, metresPerCell, type AnyGrid } from '../map/grid'
import { detailOf, Land, onEarth, planOf, targetOf } from '../map/land'
import { onConnected, updateSettings, useApp } from './app'
import { FILTERS } from './open'

export type ElevationUnit = NonNullable<TerrainInput['unit']>
interface HeightFile { path: string; unit: ElevationUnit }
export interface TerrainSettings { files: HeightFile[]; emphasis: number; raised: Record<string, string> }

interface TerrainStore {
  id: string | null
  land: Land | null
  file: HeightFile | null
  pending: HeightFile | null
  busy: boolean
  ask: 'file' | 'unit' | null
  error: EngineError | null
}
const EMPTY: TerrainStore = { id: null, land: null, file: null, pending: null, busy: false, ask: null, error: null }
const KEPT_FILES = 8
export const useTerrain = create<TerrainStore>(() => EMPTY)
const { getState: get, setState: set } = useTerrain
let reading: AbortController | null = null
let last: { id: string; grid: AnyGrid; files: HeightFile[] } | null = null

export const cannotRaise = (grid: AnyGrid) => !grid.epsg ? '자료에 좌표계가 적혀 있지 않습니다.' : metresPerCell(grid) === null ? '좌표의 단위를 알 수 없습니다.' : null

async function survey({ path, unit }: HeightFile, grid: AnyGrid, signal: AbortSignal): Promise<Land> {
  const { grid: own, unit: written, sourceVersion } = await call('terrain.inspect', { path, unit }, { signal })
  if (written === 'auto') throw new EngineError('terrain_unit_required', '')
  const most = useApp.getState().limits!.previewCells, aspect = aspectOf(grid), plan = planOf(grid, aspect, detailOf(own, grid), most), target = targetOf(grid, plan, aspect), land = new Land(plan, aspect, metresPerCell(grid)!)
  if (!onEarth(grid, target)) throw new EngineError('terrain_no_overlap', '')
  await Promise.all(Land.windows(plan, most).map(async (window) => land.fill(window, (await call('terrain.window', { source: { path, unit, sourceVersion }, target, window }, { signal })).elevationMetres)))
  if (!land.covers(grid.height, grid.width)) throw new EngineError('terrain_no_overlap', '')
  return land
}
async function raiseWith(id: string, grid: AnyGrid, files: HeightFile[]) {
  reading?.abort()
  const { signal } = reading = new AbortController()
  last = { id, grid, files }
  set({ ...(get().id === id ? get() : EMPTY), id, busy: true, ask: null, pending: null, error: null })
  let failure: { file: HeightFile; error: EngineError } | null = null
  for (const file of files) {
    try {
      const land = await survey(file, grid, signal)
      if (signal.aborted) return
      set({ land, file, busy: false })
      const { terrain } = useApp.getState().settings
      updateSettings({ terrain: { ...terrain, files: [file, ...terrain.files.filter(({ path }) => path !== file.path)].slice(0, KEPT_FILES), raised: { ...terrain.raised, [id]: file.path } } })
      return
    } catch (reason) {
      if (signal.aborted || isAbort(reason)) return
      const error = asError(reason)
      if (error.code === 'engine_lost') return
      if (!failure || failure.error.code === 'terrain_no_overlap') failure = { file, error }
    }
  }
  const pending = failure?.error.code === 'terrain_unit_required' ? failure.file : null
  set({ busy: false, ask: pending ? 'unit' : 'file', pending, error: pending ? null : failure?.error ?? null })
}
export function raise(id: string, grid: AnyGrid) {
  const { files, raised } = useApp.getState().settings.terrain
  return raiseWith(id, grid, files.toSorted((a, b) => Number(b.path === raised[id]) - Number(a.path === raised[id])))
}
export async function chooseHeights(id: string, grid: AnyGrid) {
  const before = get()
  const paths = await host('dialog.open', { title: '높이 파일', filter: FILTERS.height })
  if (paths?.[0] && get() === before) await raiseWith(id, grid, [{ path: paths[0], unit: 'auto' }])
}
export async function nameUnit(id: string, grid: AnyGrid, unit: ElevationUnit) {
  const { id: owner, pending } = get()
  if (id === owner && pending) await raiseWith(id, grid, [{ path: pending.path, unit }])
}
export function lower(id: string) {
  leave()
  const { terrain } = useApp.getState().settings, { [id]: _, ...raised } = terrain.raised
  updateSettings({ terrain: { ...terrain, raised } })
}
export const stopAsking = () => set({ ask: null, pending: null, error: null })
export function leave() { reading?.abort(); last = null; set(EMPTY, true) }
onConnected(() => { if (last && get().busy) void raiseWith(last.id, last.grid, last.files) })

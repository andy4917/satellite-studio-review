import { Check as Tick, FolderOpen, Navigation2, RotateCcwSquare, RotateCwSquare, SlidersHorizontal, X } from 'lucide-react'
import { useState, type RefObject } from 'react'
import { count, fileName, num } from '../engine/text'
import type { AnyGrid } from '../map/grid'
import { EMPHASES } from '../map/land'
import type { MapHandle } from '../map/MapCanvas'
import { updateSettings, useApp } from '../state/app'
import type { Cell } from '../state/study'
import { chooseHeights, nameUnit, stopAsking, useTerrain, type ElevationUnit } from '../state/terrain'
import { Button, Fade, Field, Popover, Trouble } from '../ui/kit'

const UNITS: Array<[ElevationUnit, string]> = [['metres', '미터'], ['centimetres', '센티미터'], ['millimetres', '밀리미터'], ['feet', '피트'], ['usSurveyFeet', '미국 측량 피트']]
const TURN = Math.PI / 6

export const useEmphasis = () => { const chosen = useApp((state) => state.settings.terrain.emphasis), land = useTerrain((state) => state.land); return chosen || (land?.suggested ?? 1) }
const useHeight = (cell: Cell | null) => useTerrain(({ land }) => cell && land ? land.at(cell.column + 0.5, cell.row + 0.5) : null)
export const Height = ({ cell }: { cell: Cell }) => { const height = useHeight(cell); return height === null ? null : <small data-tip="높이 파일에서 읽은 값">높이 {num(height, 0)} m</small> }

export function Orbit({ id, grid, map, needle }: { id: string; grid: AnyGrid; map: RefObject<MapHandle | null>; needle: RefObject<HTMLSpanElement | null> }) {
  const { land, file } = useTerrain(), { terrain } = useApp((state) => state.settings)
  return <Fade className="orbit">{land && <>
    <Button kind="quiet" label="왼쪽으로 돌리기 ([)" icon={<RotateCcwSquare size={16} />} onClick={() => map.current!.turn(-TURN)} />
    <Button kind="quiet" label="북쪽을 위로" onClick={() => map.current!.north()} tip="북쪽을 위로"><span ref={needle}><Navigation2 size={16} aria-hidden /></span></Button>
    <Button kind="quiet" label="오른쪽으로 돌리기 (])" icon={<RotateCwSquare size={16} />} onClick={() => map.current!.turn(TURN)} />
    <Popover label="땅의 높이" icon={<SlidersHorizontal size={16} />}>{() => <>
      <Field label="높이 강조"><select value={terrain.emphasis} onChange={(event) => updateSettings({ terrain: { ...terrain, emphasis: Number(event.target.value) } })}><option value={0}>자동 ({land.suggested}배)</option>{EMPHASES.map((times) => <option key={times} value={times}>{times === 1 ? '실제 높이' : `${times}배`}</option>)}</select></Field>
      <dl className="facts"><div><dt>땅의 높이</dt><dd>{num(land.low, 0)} – {num(land.high, 0)} m</dd></div><div><dt>높이 파일</dt><dd data-tip={file!.path}>{fileName(file!.path)}</dd></div>{land.holes > 0 && <div><dt>높이가 없는 칸</dt><dd>{count(land.holes)}</dd></div>}</dl>
      <div className="icons"><Button label="다른 높이 파일 고르기" icon={<FolderOpen size={16} />} onClick={() => void chooseHeights(id, grid)} /></div>
    </>}</Popover></>}</Fade>
}

export function AskHeights({ id, grid }: { id: string; grid: AnyGrid }) {
  const { ask, error, pending: file } = useTerrain(), [unit, setUnit] = useState<ElevationUnit>('metres')
  return <Fade className="ask-heights card">{ask && <section aria-label="높이 파일">
    {ask === 'unit' ? <><h2>{fileName(file!.path)}</h2><p>파일에 높이 단위 정보가 없습니다.</p><Field label="단위"><select value={unit} onChange={(event) => setUnit(event.target.value as ElevationUnit)}>{UNITS.map(([value, name]) => <option key={value} value={value}>{name}</option>)}</select></Field></>
      : <>{error ? <Trouble error={error} /> : <h2>높이 파일</h2>}<p>Copernicus DEM, SRTM 등의 GeoTIFF</p></>}
    <div className="row"><Button label="높이 파일 고르기" kind={ask === 'file' ? 'primary' : 'plain'} icon={<FolderOpen size={16} />} onClick={() => void chooseHeights(id, grid)} />{ask === 'unit' && <Button kind="primary" label="적용하기" icon={<Tick size={16} />} onClick={() => void nameUnit(id, grid, unit)} />}<Button label="닫기" icon={<X size={16} />} onClick={stopAsking} /></div>
  </section>}</Fade>
}

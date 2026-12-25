import { useEffect, useMemo, useRef, useState, type PointerEvent, type ReactNode } from 'react'
import { call } from '../engine/client'
import type { GeoBounds } from '../engine/contract'
import land from '../data/places.json'
import { useApp } from '../state/app'
import { useStudy } from '../state/study'
import { readThumb } from '../state/thumbs'
import { cx, useSize } from '../ui/env'
import { Fade, Field, Reveal } from '../ui/kit'
import { Tide } from '../ui/Tide'
import { ticks } from './plot'

const ASKED = 20
const DRAGGED = 5
const NEARBY = 14
const EDGE = { left: 34, top: 22 }
const write = (...values: number[]) => values.map((value) => value.toFixed(2)).join(', ')
const cities = land.cities.map((city) => ({ ...city, area: write(city.x, city.y) })), prominent = cities.toSorted((a, b) => a.rank - b.rank)
interface Place { name: string; area: string }
interface Extent { west: number; south: number; east: number; north: number }
const home: Extent = land.bounds

const areaOf = (bounds: GeoBounds | null) => bounds && !bounds.crossesAntimeridian ? [bounds.west, bounds.south, bounds.east, bounds.north].map((value) => value.toFixed(5)).join(',') : ''
function spotOf(area: string): Extent | null {
  const values = area.split(',').map((part) => part.trim() === '' ? NaN : Number(part)), [west, south, east = west, north = south] = values
  return (values.length === 2 || values.length === 4) && values.every(Number.isFinite) && west! <= east! && south! <= north! && Math.abs(south!) <= 90 && Math.abs(north!) <= 90 && Math.abs(west!) <= 180 && Math.abs(east!) <= 180 ? { west: west!, south: south!, east: east!, north: north! } : null
}
const known = new Map<string, Place | null>()
export function usePlaces(): { own: string; maps: Place[] } {
  const bounds = useStudy((state) => state.bounds), example = useStudy((state) => state.example), current = useStudy((state) => state.project), projects = useApp((state) => state.projects?.projects), ready = useApp((state) => state.engine.kind === 'ready'), [, setTimes] = useState(0)
  useEffect(() => {
    if (!ready || !projects) return
    let on = true
    void (async () => {
      for (const { id, name, datasetCount } of projects.slice(0, ASKED)) {
        if (!on) return
        if (!datasetCount || known.has(id) || readThumb(id)?.example) continue
        try {
          const { project } = await call('project.open', { projectId: id }), area = areaOf(await call('dataset.bounds', { projectId: id, datasetId: project.datasets[0]!.id }))
          known.set(id, area ? { name, area } : null)
        } catch { known.set(id, null) }
        if (on) setTimes((times) => times + 1)
      }
    })()
    return () => { on = false }
  }, [projects, ready])
  const own = example ? '' : areaOf(bounds), others = (projects ?? []).filter(({ id }) => id !== current?.id).flatMap(({ id }) => known.get(id) ?? [])
  return { own, maps: own ? [{ name: current?.name ?? '현재 지도', area: own }, ...others] : others }
}
const placeName = (area: string, maps: Place[]) => (maps.find((map) => map.area === area) ?? cities.find((city) => city.area === area))?.name

export function PlaceField({ area, maps, typing, onType, onPick, onMap, onEnter }: { area: string; maps: Place[]; typing: boolean; onType: (typing: boolean) => void; onPick: (area: string) => void; onMap: (() => void) | null; onEnter: () => void }) {
  const named = placeName(area, maps)
  return <><Field label="검색 지역"><select aria-label="검색 지역" value={typing ? 'type' : named ? area : area ? 'spot' : ''} onChange={({ target: { value } }) => { onType(value === 'type'); if (value === 'map') onMap!(); else if (value !== 'type' && value !== 'spot') onPick(value) }}>
      {!area && <option value="" disabled>고르세요</option>}{area && !named && !typing && <option value="spot">{area.replace(/\s*,\s*/g, ', ')}</option>}
      {maps.length > 0 && <optgroup label="내 지도">{maps.map((map, index) => <option key={index} value={map.area}>{map.name}</option>)}</optgroup>}
      <optgroup label="도시">{cities.map((city) => <option key={city.name} value={city.area}>{city.name}</option>)}</optgroup>
      <optgroup label="다른 곳">{onMap && <option value="map">지도에서 고르기</option>}<option value="type">직접 입력</option></optgroup></select></Field>
    <Reveal>{typing && <Field label="경도, 위도"><input value={area} placeholder="127.02, 37.51" spellCheck={false} onChange={(event) => onPick(event.target.value)} onKeyDown={(event) => { if (event.key === 'Enter') onEnter() }} /></Field>}</Reveal></>
}

function frameOf(extent: Extent, width: number, height: number, pad = { left: 44, top: 30, right: 24, bottom: 20 }) {
  const x0 = (extent.west + extent.east) / 2, y0 = (extent.south + extent.north) / 2, squeeze = Math.max(0.05, Math.cos(y0 * Math.PI / 180)), w = Math.max(1, width - pad.left - pad.right), h = Math.max(1, height - pad.top - pad.bottom)
  const k = Math.min(w / ((extent.east - extent.west) * squeeze || 1), h / (extent.north - extent.south || 1)), cx = pad.left + w / 2, cy = pad.top + h / 2
  return { k, X: (lon: number) => cx + (lon - x0) * squeeze * k, Y: (lat: number) => cy - (lat - y0) * k, lon: (x: number) => x0 + (x - cx) / squeeze / k, lat: (y: number) => y0 - (y - cy) / k }
}
type Frame = ReturnType<typeof frameOf>
type Box = [left: number, top: number, right: number, bottom: number]
const lengthOf = (name: string) => [...name].reduce((sum, letter) => sum + (letter > '\u1100' ? 12 : 7.5), 2)
function names(list: Array<{ name: string; x: number; y: number }>, width: number, height: number, taken: Box | null) {
  const boxes = [...list.map(({ x, y }): Box => [x - 4, y - 4, x + 4, y + 4]), ...taken ? [taken] : []], free = ([a, b, c, d]: Box) => a >= EDGE.left && b >= EDGE.top && c <= width - 4 && d <= height - 4 && boxes.every(([e, f, g, h]) => c <= e || g <= a || d <= f || h <= b)
  return list.flatMap(({ name, x, y }) => {
    const long = lengthOf(name)
    for (const [left, top] of [[x + 8, y - 8], [x - 8 - long, y - 8], [x - long / 2, y - 22], [x - long / 2, y + 6]] as const) {
      const box: Box = [left, top, left + long, top + 16]
      if (free(box)) { boxes.push(box); return [{ name, x: left + long / 2, y: top + 8 }] }
    }
    return []
  })
}
const drawn = (lines: number[][], { X, Y }: Frame) => lines.map((line) => { let path = ''; for (let i = 0; i < line.length; i += 2) path += `${i ? 'L' : 'M'}${X(line[i]!).toFixed(1)} ${Y(line[i + 1]!).toFixed(1)}`; return path }).join('')
function Ground({ frame, width, height, hidden, taken = null, marks = [], children }: { frame: Frame; width: number; height: number; hidden?: string; taken?: Box | null; marks?: Array<Place & { x: number; y: number }>; children?: ReactNode }) {
  const across = ticks(frame.lon(40), frame.lon(width - 16), width / 110), down = ticks(frame.lat(height - 12), frame.lat(28), height / 90), seen = prominent.map((city) => ({ ...city, x: frame.X(city.x), y: frame.Y(city.y) })).filter(({ x, y }) => x > EDGE.left && x < width && y > EDGE.top && y < height)
  const place = [frame.k, frame.X(0), frame.Y(0)], [coast, border] = useMemo(() => [drawn(land.coast, frame), drawn(land.border, frame)], place)
  const labels = useMemo(() => names([...marks.map(({ name, area, x, y }) => ({ name: name.length > 14 ? `${name.slice(0, 13)}…` : name, area, x: frame.X(x), y: frame.Y(y) })), ...seen].filter(({ area }) => area !== hidden), width, height, taken), [...place, width, height, hidden, marks, taken?.join()])
  return <g className="ground" aria-hidden>{across.map((value) => <g key={value}><line x1={frame.X(value)} x2={frame.X(value)} y1={24} y2={height} /><text x={frame.X(value)} y={12}>{+value.toFixed(4)}°</text></g>)}
    {down.map((value) => <g key={value}><line x1={36} x2={width} y1={frame.Y(value)} y2={frame.Y(value)} /><text x={18} y={frame.Y(value)}>{+value.toFixed(4)}°</text></g>)}
    <path className="coast" d={coast} /><path className="border" d={border} />{children}{seen.map(({ name, x, y }) => <circle key={name} cx={x} cy={y} r={2.5} />)}{marks.map((mark, index) => <rect key={index} className="mine" x={frame.X(mark.x) - 5} y={frame.Y(mark.y) - 5} width={10} height={10} rx={3} />)}{labels.map(({ name, x, y }, index) => <text key={index} className="city" x={x} y={y}>{name}</text>)}</g>
}

export function PlaceMap({ area, maps, waiting, onPick }: { area: string; maps: Place[]; waiting: boolean; onPick: (area: string) => void }) {
  const [box, { width, height }] = useSize<HTMLDivElement>(), spot = useMemo(() => spotOf(area), [area]), [pull, setPull] = useState<{ x0: number; y0: number; x: number; y: number } | null>(null), [near, setNear] = useState<{ name: string; area: string; x: number; y: number } | null>(null), last = useRef<Extent | null>(null)
  const inside = !spot || spot.west >= home.west && spot.east <= home.east && spot.south >= home.south && spot.north <= home.north, reach = spot && Math.max(3, (spot.east - spot.west) * 0.8, (spot.north - spot.south) * 0.8)
  const extent = inside ? home : { west: (spot!.west + spot!.east) / 2 - reach!, east: (spot!.west + spot!.east) / 2 + reach!, south: (spot!.south + spot!.north) / 2 - reach! * 0.8, north: (spot!.south + spot!.north) / 2 + reach! * 0.8 }
  const frame = frameOf(extent, width, height), marks = useMemo(() => maps.flatMap((map) => { const at = spotOf(map.area); return at ? [{ ...map, x: (at.west + at.east) / 2, y: (at.south + at.north) / 2 }] : [] }), [maps])
  if (spot) last.current = spot
  useEffect(() => { if (!pull) return; const stop = (event: KeyboardEvent) => { if (event.key === 'Escape') setPull(null) }; addEventListener('keydown', stop); return () => removeEventListener('keydown', stop) }, [!!pull])
  const at = (event: PointerEvent) => { const { left, top } = event.currentTarget.getBoundingClientRect(); return { x: Math.min(width, Math.max(0, event.clientX - left)), y: Math.min(height, Math.max(0, event.clientY - top)) } }
  const close = (x: number, y: number) => [...marks, ...cities].map((item) => ({ name: item.name, area: item.area, x: frame.X(item.x), y: frame.Y(item.y) })).map((item) => ({ item, far: Math.hypot(item.x - x, item.y - y) })).filter(({ far }) => far < NEARBY).sort((a, b) => a.far - b.far)[0]?.item ?? null
  const lon = (x: number) => Math.min(180, Math.max(-180, frame.lon(x))), lat = (y: number) => Math.min(90, Math.max(-90, frame.lat(y)))
  const drop = () => {
    if (!pull) return
    const { x0, y0, x, y } = pull, [west, south, east, north] = [lon(Math.min(x0, x)), lat(Math.max(y0, y)), lon(Math.max(x0, x)), lat(Math.min(y0, y))].map((value) => value.toFixed(2))
    setPull(null)
    onPick(Math.hypot(x - x0, y - y0) > DRAGGED && west !== east && south !== north ? [west, south, east, north].join(', ') : close(x0, y0)?.area ?? write(lon(x0), lat(y0)))
  }
  const held = spot ?? last.current, centre = held ? { x: frame.X((held.west + held.east) / 2), y: frame.Y((held.south + held.north) / 2) } : { x: width / 2, y: height / 2 }, across = Math.min(width, height), wide = !!spot && (frame.X(spot.east) - frame.X(spot.west) > NEARBY || frame.Y(spot.south) - frame.Y(spot.north) > NEARBY), name = placeName(area, maps) ?? (wide ? null : area), drag = pull && Math.hypot(pull.x - pull.x0, pull.y - pull.y0) > DRAGGED
  const pinned = !!spot && !wide && !drag, flip = centre.x > width - 130, long = lengthOf(name ?? '') * 1.1 + 34, taken: Box | null = pinned ? [centre.x - (flip ? long : 10), centre.y - 13, centre.x + (flip ? 10 : long), centre.y + 13] : null
  return <div ref={box} className="chart" role="img" aria-label={spot ? `검색 지역 지도, ${placeName(area, maps) ?? area}` : '검색 지역 지도, 고른 지역 없음'}
    onPointerDown={(event) => { if (event.button) return; event.currentTarget.setPointerCapture(event.pointerId); const { x, y } = at(event); setNear(null); setPull({ x0: x, y0: y, x, y }) }}
    onPointerMove={(event) => { const { x, y } = at(event); if (pull) setPull({ ...pull, x, y }); else { const next = close(x, y); if (next?.area !== near?.area) setNear(next) } }}
    onPointerUp={drop} onPointerCancel={() => setPull(null)} onPointerLeave={() => setNear(null)}>
    {width > 0 && <><svg width={width} height={height} aria-hidden><Ground frame={frame} width={width} height={height} hidden={wide ? undefined : area} taken={taken} marks={marks}>
      {wide && !drag && <rect className="on" x={frame.X(spot.west)} y={frame.Y(spot.north)} width={frame.X(spot.east) - frame.X(spot.west)} height={frame.Y(spot.south) - frame.Y(spot.north)} rx={6} />}
      {drag && <rect className="on" x={Math.min(pull.x0, pull.x)} y={Math.min(pull.y0, pull.y)} width={Math.abs(pull.x - pull.x0)} height={Math.abs(pull.y - pull.y0)} rx={6} />}</Ground></svg>
      <Pin on={!!near && near.area !== area && !pull} quiet x={near?.x ?? 0} y={near?.y ?? 0}>{near?.name}</Pin>
      {held && <Pin on={pinned} {...centre} flip={flip}>{name}</Pin>}</>}
    <Fade className="tides">{waiting && <Tide plain style={{ left: centre.x - across / 2, top: centre.y - across / 2, width: across, height: across }} />}</Fade></div>
}
function Pin({ on, quiet, flip, x, y, children }: { on: boolean; quiet?: boolean; flip?: boolean; x: number; y: number; children: ReactNode }) {
  const kept = useRef<{ x: number; y: number; children: ReactNode }>({ x, y, children })
  if (on) kept.current = { x, y, children }
  return <span className={cx('pin-here', on && 'shown', quiet && 'quiet', flip && 'flip')} style={{ translate: `${kept.current.x}px ${kept.current.y}px` }} aria-hidden><i /><b>{kept.current.children}</b></span>
}

const rings = (wkt: string) => [...wkt.matchAll(/\(([^()]+)\)/g)].map(([, text]) => text!.split(',').map((pair) => pair.trim().split(/\s+/).slice(0, 2).map(Number) as [number, number]))
export function Footprints({ scenes, chosen, onChoose }: { scenes: Array<{ id: string; footprintWkt: string }>; chosen: string | null; onChoose: (id: string) => void }) {
  const [box, { width, height }] = useSize<HTMLDivElement>(), shapes = useMemo(() => scenes.map((item) => ({ id: item.id, rings: rings(item.footprintWkt) })), [scenes]), points = shapes.flatMap((shape) => shape.rings.flat())
  const xs = points.map(([x]) => x), ys = points.map(([, y]) => y), frame = frameOf({ west: Math.min(...xs), east: Math.max(...xs), south: Math.min(...ys), north: Math.max(...ys) }, width, height)
  const path = (list: Array<Array<[number, number]>>) => list.map((ring) => `M${ring.map(([x, y]) => `${frame.X(x).toFixed(1)} ${frame.Y(y).toFixed(1)}`).join('L')}Z`).join(''), top = shapes.find((shape) => shape.id === chosen)
  return <div ref={box} className="footprints">{width > 0 && points.length > 0 && <svg width={width} height={height} role="img" aria-label={`촬영 범위 ${shapes.length}개`}><Ground frame={frame} width={width} height={height} />{shapes.map((shape) => <path key={shape.id} d={path(shape.rings)} onClick={() => onChoose(shape.id)} />)}{top && <path className="on" d={path(top.rings)} />}</svg>}</div>
}

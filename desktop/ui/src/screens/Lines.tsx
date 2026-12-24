import { useState, type PointerEvent } from 'react'
import { num } from '../engine/text'
import { cx, useSize } from '../ui/env'
import type { Frame } from './DatePlot'
import { line, ms, ticks } from './plot'

const TOP = 8, GUTTER = 40
export interface Track { name: string; /** 선의 색을 정하는 이름. */ tone?: string; points: Array<{ x: number; y: number | null }> }
/** 여러 줄의 값. 가로는 날짜나 거리처럼 숫자로 바꾼 것이고, 관측이 없는 곳에서는 선이 끊긴다. */
export function Lines({ label, tracks, says, axis, digits = 1, height = 152, dates: whole, marked, onPick }: Frame & {
  label: string; tracks: Track[]; /** 가로 위치를 읽는 말. */ says: (x: number) => string; axis: [string, string]; digits?: number
  /** 고른 자리와, 누르면 고르는 일. */ marked?: number | null; onPick?: (x: number) => void
}) {
  const [box, { width }] = useSize<HTMLDivElement>(), [hovered, setHovered] = useState<number | null>(null)
  const FLOOR = height - (whole ? 8 : 26), gutter = whole ? 0 : GUTTER, xs = [...new Set(tracks.flatMap((track) => track.points.map((point) => point.x)))].sort((a, b) => a - b), values = tracks.flatMap((track) => track.points.flatMap((point) => point.y === null ? [] : [point.y]))
  const first = whole ? ms(whole[0]) : xs[0] ?? 0, span = (whole ? ms(whole[1]) : xs.at(-1) ?? 0) - first, left = whole ? 0 : GUTTER + 8, right = Math.max(left + 40, whole ? width : width - 8), low = Math.min(0, ...values), high = Math.max(0, ...values), room = (high - low || 1) * 0.06
  const X = (x: number) => span ? left + (x - first) / span * (right - left) : (left + right) / 2, Y = (y: number) => FLOOR - (y - low + room) / (high - low + room * 2) * (FLOOR - TOP)
  const near = (event: PointerEvent) => { const at = event.clientX - box.current!.getBoundingClientRect().left; return xs.reduce((best, x) => Math.abs(X(x) - at) < Math.abs(X(best) - at) ? x : best, xs[0] ?? first) }
  const size = xs.length > 30 ? 0 : xs.length > 14 ? 2.6 : 3.8, most = Math.max(Math.abs(low), Math.abs(high))
  return <div ref={box} className={cx('series', onPick && 'picks')} style={{ height }} role="img" aria-label={label} onPointerMove={(event) => setHovered(near(event))} onPointerLeave={() => setHovered(null)} onClick={() => { if (hovered !== null) onPick?.(hovered) }}>
    {width > 0 && <svg width={width} height={height}>
      {ticks(low, high, height < 130 ? 2 : height > 190 ? 4 : 3).map((value) => <g key={value} className={cx('grid', value === 0 && 'zero')}><line x1={gutter} x2={width} y1={Y(value)} y2={Y(value)} /><text x={gutter - (whole ? 14 : 7)} y={Y(value)} textAnchor="end" dominantBaseline="central">{num(value, most && most < 5 ? most < 0.5 ? 2 : 1 : 0)}</text></g>)}
      {hovered !== null && <line className="here" x1={X(hovered)} x2={X(hovered)} y1={TOP - 6} y2={FLOOR + 6} />}
      {tracks.map((track) => <g key={track.name} className={cx('track-line', track.tone)}><path d={line(track.points.map((point) => point.y === null ? null : [X(point.x), Y(point.y)]))} />
        {track.points.map((point, index) => point.y !== null && <circle key={index} cx={X(point.x)} cy={Y(point.y)} r={marked === point.x ? 6 : Math.max(size, track.points[index - 1]?.y == null && track.points[index + 1]?.y == null ? 2.6 : size)} className={cx(marked === point.x && 'marked')} />)}</g>)}
      {hovered === null ? !whole && <><text x={GUTTER} y={height - 5}>{axis[0]}</text>{span > 0 && <text x={width} y={height - 5} textAnchor="end">{axis[1]}</text>}</>
        : <text className="says" {...whole ? { x: width, y: -24, textAnchor: 'end', dominantBaseline: 'central' } : { x: X(hovered) < width / 2 ? GUTTER : width, y: height - 5, textAnchor: X(hovered) < width / 2 ? 'start' : 'end' }}>{says(hovered)} <tspan>{tracks.map((track) => { const y = track.points.find((point) => point.x === hovered)?.y; return `${tracks.length > 1 ? `${track.name} ` : ''}${y == null ? '없음' : num(y, digits)}` }).join(', ')}</tspan></text>}
    </svg>}
  </div>
}

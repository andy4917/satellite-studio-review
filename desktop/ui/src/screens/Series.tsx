import { useState, type PointerEvent } from 'react'
import { num, signed } from '../engine/text'
import { cx, useSize } from '../ui/env'
import type { Frame } from './DatePlot'
import { line, ms, ticks } from './plot'

const TOP = 8, GUTTER = 34
/** 현장에서 잰 값의 표시. 무게중심이 0,0이라 위성의 점과 값이 같으면 점이 세모 한가운데에 놓인다. */
export const TRIANGLE = 'M0 -8.2L7.1 4.1H-7.1Z'
export interface Reading { date: string; value: number | null; used: boolean }
export interface Pair { date: string; field: number; satellite: number }

/** 관측한 날의 값을 곧은 선으로 잇는다. 관측이 없는 날에서는 선이 끊기고, 혼자 떨어진 관측도 점으로 남는다. */
export function Series({ label, readings = [], pairs = [], fit, period, down, height: HEIGHT = 168, dates: whole }: Frame & {
  label: string; readings?: Reading[]; pairs?: Pair[]
  /** 엔진이 계산한 직선. 시작과 끝의 값. */
  fit?: { from: [string, number]; to: [string, number]; way: 'less' | 'more' | '' } | null
  /** 전체보다 짧은 기간을 골랐을 때만 그 자리를 옅게 칠한다. */
  period?: [string, string] | null
  /** 내려간 양처럼 클수록 아래로 가는 값. */
  down?: boolean
}) {
  const [box, { width }] = useSize<HTMLDivElement>(), [hovered, setHovered] = useState<number | null>(null)
  const FLOOR = HEIGHT - (whole ? 8 : 26), gutter = whole ? 0 : GUTTER, dates = readings.length ? readings.map((entry) => entry.date) : pairs.map((entry) => entry.date)
  const values = readings.length ? readings.flatMap((entry) => entry.value === null ? [] : [entry.value]) : pairs.flatMap((pair) => [pair.field, pair.satellite])
  const [from, to] = whole ?? [dates[0]!, dates.at(-1)!], first = ms(from), span = ms(to) - first, edge = whole ? 0 : pairs.length ? 10 : 8, left = gutter + edge, right = Math.max(left + 40, width - edge)
  const X = (date: string) => span ? left + (ms(date) - first) / span * (right - left) : (left + right) / 2
  const [low, high] = [Math.min(0, ...values), Math.max(0, ...values)], room = (high - low || 1) * 0.06
  const Y = (value: number) => { const t = (value - low + room) / (high - low + room * 2); return down ? TOP + t * (FLOOR - TOP) : FLOOR - t * (FLOOR - TOP) }
  const point = (event: PointerEvent) => { const x = event.clientX - box.current!.getBoundingClientRect().left; setHovered(dates.reduce((best, date, index) => Math.abs(X(date) - x) < Math.abs(X(dates[best]!) - x) ? index : best, 0)) }
  const size = dates.length > 30 ? 2 : dates.length > 14 ? 2.8 : 4
  const shown = hovered === null ? null : dates[hovered] ?? null, reading = readings[hovered ?? -1], pair = pairs[hovered ?? -1]
  const says = pair ? `현장 ${num(pair.field)}, 위성 ${num(pair.satellite)}` : reading ? reading.value === null ? '관측 없음' : `${signed(reading.value)} mm` : null
  return (
    <div ref={box} className="series" style={{ height: HEIGHT }} role="img" aria-label={label} onPointerMove={point} onPointerLeave={() => setHovered(null)}>
      {width > 0 && <svg width={width} height={HEIGHT}>
        {period && <rect className="chosen-period" x={X(period[0]) - 6} y={TOP - 6} width={Math.max(12, X(period[1]) - X(period[0]) + 12)} height={FLOOR - TOP + 12} rx={8} />}
        {ticks(low, high, HEIGHT > 190 ? 4 : 3).map((value) => <g key={value} className={cx('grid', value === 0 && 'zero')}><line x1={gutter} x2={width} y1={Y(value)} y2={Y(value)} /><text x={gutter - (whole ? 14 : 7)} y={Y(value)} textAnchor="end" dominantBaseline="central">{num(value, Math.max(Math.abs(low), Math.abs(high)) < 5 ? 1 : 0)}</text></g>)}
        {shown && <line className="here" x1={X(shown)} x2={X(shown)} y1={TOP - 6} y2={FLOOR + 6} />}
        <path className="history" d={line(readings.map((entry) => entry.value === null ? null : [X(entry.date), Y(entry.value)]))} />
        {fit && <line className={cx('fit', fit.way)} x1={X(fit.from[0])} y1={Y(fit.from[1])} x2={X(fit.to[0])} y2={Y(fit.to[1])} />}
        {readings.map(({ date, value, used }, index) => value === null ? <path key={date} className="gap" d={`M${X(date) - 2.5} ${FLOOR - 1.5}l5 5m0 -5l-5 5`} /> : <circle key={date} className={cx('sample', !used && 'unused', dates.length > 30 && 'many')} cx={X(date)} cy={Y(value)} r={index === hovered ? size + 1.5 : size} />)}
        {pairs.map((entry) => { const [x, f, s] = [X(entry.date), Y(entry.field), Y(entry.satellite)]; return <g key={entry.date}>
          <path className="residual" d={`M${x} ${f}V${s}`} />
          <path className="field-mark" transform={`translate(${x} ${f})`} d={TRIANGLE} /><circle className="sample" cx={x} cy={s} r={3.4} /></g> })}
        {!shown && !whole && <><text x={GUTTER} y={HEIGHT - 5}>{from}</text>{span > 0 && <text x={width} y={HEIGHT - 5} textAnchor="end">{to}</text>}</>}
        {shown && whole && <text className="says" x={width} y={-24} textAnchor="end" dominantBaseline="central">{shown} <tspan>{says}</tspan></text>}
        {shown && !whole && <text className="says" x={X(shown) < width / 2 ? GUTTER : width} y={HEIGHT - 5} textAnchor={X(shown) < width / 2 ? 'start' : 'end'}>{shown} <tspan>{says}</tspan></text>}
      </svg>}
    </div>
  )
}

import { useRef, type ComponentProps } from 'react'
import type { Dataset } from '../engine/contract'
import { component, place, SUPPORT_ORDER } from '../engine/text'
import type { GridSource } from '../map/source'
import { usePins } from '../state/pins'
import { includedDates, sameCell, sameConditions, useStudy, type Cell, type Conditions, type PointReading } from '../state/study'
import { cx, useLate } from '../ui/env'
import { DatePlot, type Frame } from './DatePlot'
import { Lines, type Track } from './Lines'
import { dayOf, ms } from './plot'
import { useExtremes } from './Scale'
import { Series } from './Series'

interface PointProps { item: Dataset; conditions: Conditions; point: Cell; source: GridSource | null }
export function usePoint({ conditions, point, source }: PointProps) {
  const reading = useStudy((state) => state.reading), last = useRef<PointReading | null>(null)
  if (reading.state === 'ready') last.current = reading.value
  const read = (from: PointReading) => ({ value: from.details.value, support: from.details.support, fitRmseMm: from.details.fitRmseMm, samples: from.details.availableCount, conditions: from.conditions, details: from.details })
  const ready = reading.state === 'ready' && sameCell(reading.value.cell, point) && sameConditions(reading.value.conditions, conditions) ? reading.value : null
  const known = !ready && source?.has('value', point.row, point.column) && source.has('support', point.row, point.column) ? {
    value: source.at('value', point.row, point.column), support: SUPPORT_ORDER[source.at('support', point.row, point.column) ?? 0]!, fitRmseMm: source.at('rmse', point.row, point.column), samples: source.at('samples', point.row, point.column) ?? 0, conditions, details: null
  } : null
  const before = sameCell(last.current?.cell, point) ? last.current : null
  return { ready: ready?.details ?? null, shown: ready ? read(ready) : known ?? (before && read(before)), stale: !ready && !known && !!before, details: ready?.details ?? before?.details ?? null, busy: reading.state !== 'ready' && reading.state !== 'error', error: reading.state === 'error' ? reading.error : null }
}

export function PointPlot(props: PointProps) {
  const { item, conditions, point } = props, { ready, details, busy, error } = usePoint(props), slow = useLate(busy, 400), { measure } = conditions
  if (error || item.dates.length < 2) return null
  const included = new Set(includedDates(conditions, item.dates)), readings = details?.observations.map(({ date, millimetres, used }) => ({ date, value: millimetres, used: ready ? used : included.has(date) })) ?? []
  const used = readings.filter((entry) => entry.used && entry.value !== null), empty = readings.length > 0 && readings.every((entry) => entry.value === null)
  let fit: ComponentProps<typeof Series>['fit'] = null
  if (ready && ready.value !== null && used.length > 1) {
    const way = ready.value < 0 ? 'less' as const : ready.value > 0 ? 'more' as const : '' as const
    if (measure === 'velocity') {
      const year = (date: string) => ms(date) / 864e5 / 365.25, x = used.reduce((sum, entry) => sum + year(entry.date), 0) / used.length, y = used.reduce((sum, entry) => sum + entry.value!, 0) / used.length
      const at = (date: string): [string, number] => [date, y + ready.value! * (year(date) - x)]
      fit = { from: at(used[0]!.date), to: at(used.at(-1)!.date), way }
    } else if (measure === 'change' && used.length === 2) fit = { from: [used[0]!.date, used[0]!.value!], to: [used[1]!.date, used[1]!.value!], way }
  }
  const part = measure !== 'epoch' && (conditions.start !== item.dates[0] || conditions.end !== item.dates.at(-1))
  return <DatePlot title="날짜별 변위 (mm)">{(frame) => empty ? frame.dates ? <p className="note">이 칸에는 관측이 없습니다.</p> : null
    : readings.length ? <Series {...frame} label={`${place(point)}의 날짜별 변위 ${readings.length}개, ${component(item.component).name}, 단위 mm`} readings={readings} fit={fit} period={part ? [conditions.start, conditions.end] : null} />
    : <div className="series" style={{ height: frame.height }} role="status">{slow && <span className="busy">날짜별 값을 읽고 있습니다<progress /></span>}</div>}</DatePlot>
}

export function TopPlot({ item, drawn }: { item: Dataset; drawn: { source: GridSource; conditions: Conditions } | null }) {
  const found = useExtremes(drawn?.source ?? null)
  if (found && !found.length) return null
  return <DatePlot title="가장 크게 움직인 칸의 날짜별 변위 (mm)">{(frame) => found ? <TopLines item={item} conditions={drawn!.conditions} found={found} frame={frame} /> : <Hold frame={frame} />}</DatePlot>
}
const Hold = ({ frame }: { frame: Frame }) => <div className="series" style={{ height: frame.height }} />
function TopLines({ item, conditions, found, frame }: { item: Dataset; conditions: Conditions; found: NonNullable<ReturnType<typeof useExtremes>>; frame: Frame }) {
  const read = usePins(useStudy((state) => state.project!.id), item, conditions, found.map(({ cell }) => cell)), last = useRef<Track[] | null>(null), names = component(item.component)
  if (read.series) last.current = read.series.map((values, index) => ({ name: names[found[index]!.tone], tone: found[index]!.tone, points: item.dates.map((date, at) => ({ x: ms(date), y: values[at] ?? null })) }))
  return last.current ? <div className={cx('reading', !read.series && 'stale')}><Lines {...frame} label={`${found.map(({ cell }) => place(cell)).join(', ')}의 날짜별 변위`} axis={frame.dates ?? [item.dates[0]!, item.dates.at(-1)!]} says={(x) => dayOf(x)} tracks={last.current} /></div> : <Hold frame={frame} />
}

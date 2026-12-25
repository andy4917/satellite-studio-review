import { useMemo, type ComponentProps, type ReactNode } from 'react'
import type { Dataset } from '../engine/contract'
import { component, ends, place } from '../engine/text'
import type { GridSource } from '../map/source'
import { usePins } from '../state/pins'
import { useStudy, type Cell, type Conditions, type PointReading } from '../state/study'
import { DatePlot, type Frame } from './DatePlot'
import { Lines, type Track } from './Lines'
import { dayOf, ms } from './plot'
import { useExtremes } from './Scale'
import { Series } from './Series'

const Hold = ({ frame }: { frame: Frame }) => <div className="series" style={{ height: frame.height }} />
/** 이 안의 값만 다시 읽는 중. 지도와 다른 값은 그대로 보인다. */
export const Waits = ({ on, children }: { on: boolean; children: ReactNode }) => <div className="waits" data-wait={on ? 'part' : undefined} aria-busy={on}>{children}</div>

export function PointPlot({ item, reading, waits }: { item: Dataset; reading: PointReading | null; waits: boolean }) {
  if (item.dates.length < 2) return null
  const readings = reading?.details.observations.map(({ date, millimetres, used }) => ({ date, value: millimetres, used })) ?? [], used = readings.filter((entry) => entry.used && entry.value !== null), empty = readings.length > 0 && readings.every((entry) => entry.value === null)
  let fit: ComponentProps<typeof Series>['fit'] = null, period: [string, string] | null = null
  if (reading) {
    const { measure, start, end } = reading.conditions, { value } = reading.details
    if (value !== null && used.length > 1) {
      const way = value < 0 ? 'less' as const : value > 0 ? 'more' as const : '' as const
      if (measure === 'velocity') {
        const year = (date: string) => ms(date) / 864e5 / 365.25, x = used.reduce((sum, entry) => sum + year(entry.date), 0) / used.length, y = used.reduce((sum, entry) => sum + entry.value!, 0) / used.length
        const at = (date: string): [string, number] => [date, y + value * (year(date) - x)]
        fit = { from: at(used[0]!.date), to: at(used.at(-1)!.date), way }
      } else if (measure === 'change' && used.length === 2) fit = { from: [used[0]!.date, used[0]!.value!], to: [used[1]!.date, used[1]!.value!], way }
    }
    if (measure !== 'epoch' && (start !== item.dates[0] || end !== item.dates.at(-1))) period = [start, end]
  }
  return <DatePlot title="날짜별 이동거리 (mm)">{(frame) => <Waits on={waits}>{!reading ? <Hold frame={frame} /> : empty ? frame.dates ? <p className="note">관측이 없습니다.</p> : null
    : <Series {...frame} label={`${place(reading.cell)}의 날짜별 이동거리 ${readings.length}개, ${component(item.component).name}, 단위 mm`} readings={readings} fit={fit} period={period} />}</Waits>}</DatePlot>
}

export interface Tops { cells: Cell[]; tracks: Track[] | null }
/** 지도와 함께 보일 큰 값 두 칸의 날짜별 값. 볼 칸이 없거나 읽지 못하면 그래프 없이 지도만 보인다. */
export function useTops(item: Dataset, source: GridSource | null, conditions: Conditions): Tops | null {
  const found = useExtremes(source), cells = useMemo(() => item.dates.length < 2 ? [] : found?.map(({ cell }) => cell) ?? [], [found]), { series, error } = usePins(useStudy((state) => state.project!.id), item, conditions, cells)
  return useMemo(() => {
    if (!found || cells.length && !series && !error) return null
    const names = ends(item.component)
    return { cells, tracks: cells.length && series ? series.map((values, index) => ({ name: names[found[index]!.tone], tone: found[index]!.tone, points: item.dates.map((date, at) => ({ x: ms(date), y: values[at] ?? null })) })) : null }
  }, [found, series, error])
}
export function TopPlot({ item, tops }: { item: Dataset; tops: Tops | null }) {
  if (tops && !tops.tracks) return null
  return <DatePlot title="많이 움직인 칸의 날짜별 이동거리 (mm)">{(frame) => tops ? <Lines {...frame} label={`${tops.cells.map(place).join(', ')}의 날짜별 이동거리`} axis={frame.dates ?? [item.dates[0]!, item.dates.at(-1)!]} says={(x) => dayOf(x)} tracks={tops.tracks!} /> : <Hold frame={frame} />}</DatePlot>
}

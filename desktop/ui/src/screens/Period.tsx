import { CalendarRange } from 'lucide-react'
import { useCallback, useRef, useState } from 'react'
import type { Dataset } from '../engine/contract'
import { edit, includedDates, type Conditions } from '../state/study'
import { cx, useLayout, useSize } from '../ui/env'
import { Check, Field, NumberInput, Popover, Thumb } from '../ui/kit'
import { useDock } from './DatePlot'
import { ms } from './plot'

/** 손잡이 아래의 날짜. 두 손잡이가 가까우면 서로 비키고, 기간 밖에 자리가 남으면 자료의 처음과 마지막 날도 옅게 적는다. */
function Stamps({ low, high, room, start, end, dates }: { low: number; high: number; room: number; start: string | null; end: string; dates: string[] }) {
  const gap = 88, middle = Math.min(room - gap / 2, Math.max(gap / 2, (low + high) / 2)), [from, to] = !start || high - low >= gap ? [low, high] : [middle - gap / 2, middle + gap / 2]
  return <>{from > gap && <span className="stamp faint" style={{ left: 0 }}>{dates[0]}</span>}{start && <span className="stamp" style={{ left: from }}>{start}</span>}<span className="stamp" style={{ left: to }}>{end}</span>{to < room - gap && <span className="stamp faint" style={{ left: room }}>{dates.at(-1)}</span>}</>
}

/** 점은 실제로 관측한 날이고, 두 손잡이가 기간이다. 손잡이는 관측한 날에만 놓인다. */
export function Period({ item, conditions: c }: { item: Dataset; conditions: Conditions }) {
  const { dates } = item, [track, { width: room }] = useSize<HTMLDivElement>(), fresh = useRef(true), single = c.measure === 'epoch', { plot, dock } = useLayout()
  const chart = useCallback((element: HTMLElement | null) => useDock.setState({ chart: element, dates: [dates[0]!, dates.at(-1)!] }), [item.id]), readout = useCallback((element: HTMLElement | null) => useDock.setState({ readout: element }), [])
  const [pull, setPull] = useState<{ side: 'start' | 'end'; at: number } | null>(null)
  const first = ms(dates[0]!), span = ms(dates.at(-1)!) - first, at = (date: string) => span ? (ms(date) - first) / span * 100 : 50
  const included = new Set(includedDates(c, dates)), inside = (date: string) => single ? date === c.end : date >= c.start && date <= c.end
  const move = (side: 'start' | 'end', index: number, merge = false) => {
    const date = dates[index]
    if (!date || c[side] === date || (!single && (side === 'start' ? date >= c.end : date <= c.start))) return false
    edit({ [side]: date }, merge)
    return true
  }
  const drag = (side: 'start' | 'end') => (clientX: number) => {
    const { left, width } = track.current!.getBoundingClientRect(), raw = (clientX - left) / width * 100
    const place = Math.max(side === 'end' && !single ? at(c.start) + 1 : 0, Math.min(side === 'start' ? at(c.end) - 1 : 100, raw))
    // 손잡이는 손을 따라오고, 조건은 가장 가까운 관측일로만 바뀐다.
    setPull({ side, at: place })
    if (move(side, dates.reduce((best, date, index) => Math.abs(at(date) - place) < Math.abs(at(dates[best]!) - place) ? index : best, 0), !fresh.current)) fresh.current = false
  }
  const step = (side: 'start' | 'end') => (way: -1 | 1 | 'first' | 'last') => { move(side, way === 'first' ? (side === 'end' && !single ? dates.indexOf(c.start) + 1 : 0) : way === 'last' ? (side === 'start' ? dates.indexOf(c.end) - 1 : dates.length - 1) : dates.indexOf(c[side]) + way) }
  const tap = (date: string) => {
    if (c.measure === 'velocity' && date > c.start && date < c.end) edit({ exclude: c.exclude.includes(date) ? c.exclude.filter((other) => other !== date) : [...c.exclude, date] })
    else if (!inside(date)) move(single || date > c.end ? 'end' : 'start', dates.indexOf(date))
  }
  const where = (side: 'start' | 'end') => pull?.side === side ? pull.at : at(c[side]), low = single ? where('end') : where('start'), high = where('end')
  if (dates.length < 2) return <section className="period card" aria-label="기간"><div className="reach only-date">{dates[0]}</div></section>
  return <>
    <div ref={readout} className="readout-slot card" />
    <section className={cx('period card', plot > 0 && 'dock')} style={{ height: dock }} aria-label="기간">
      <div ref={chart} className="dock-plot" data-part="chart" />
      <div className="reach">
        {!plot && <strong>{single ? c.end : c.start}</strong>}
        <div ref={track} className={cx('days', room / dates.length < 26 && 'dense', room / dates.length < 8 && 'packed')}>
          <span className="rail" />{!single && <span className={cx('rail used', !pull && 'settled')} style={{ left: `${low}%`, right: `${100 - high}%` }} />}
          {dates.map((date) => <button key={date} type="button" tabIndex={-1} aria-hidden className={cx('day', included.has(date) ? 'on' : inside(date) && 'left-out')} style={{ left: `${at(date)}%` }} onClick={() => tap(date)}
            data-tip={c.measure === 'velocity' && date > c.start && date < c.end ? `${date}, 눌러서 계산${c.exclude.includes(date) ? '에 넣기' : '에서 빼기'}` : date} />)}
          {(single ? ['end'] as const : ['start', 'end'] as const).map((side) => <Thumb key={side} at={where(side)} label={single ? '날짜' : side === 'start' ? '시작일' : '종료일'} now={dates.indexOf(c[side])} min={0} max={dates.length - 1} text={c[side]} bubble={c[side]} held={pull?.side === side}
            onHold={() => { fresh.current = true; setPull({ side, at: at(c[side]) }) }} onMove={drag(side)} onStep={step(side)} onDrop={() => setPull(null)} />)}
          {plot > 0 && room > 0 && <Stamps low={low / 100 * room} high={high / 100 * room} room={room} start={single ? null : c.start} end={c.end} dates={dates} />}
        </div>
        {!plot && !single && <strong>{c.end}</strong>}
        <Dates item={item} conditions={c} />
      </div>
    </section>
  </>
}

function Dates({ item: { dates }, conditions: c }: { item: Dataset; conditions: Conditions }) {
  const options = (allowed: (date: string) => boolean) => dates.filter(allowed).map((date) => <option key={date}>{date}</option>)
  const between = dates.filter((date) => date > c.start && date < c.end)
  return (
    <Popover className="only" label="기간과 날짜" tip="날짜로 정하기" trigger={<CalendarRange size={18} aria-label="기간과 날짜" />}>{() => <>
      <div className="pair">
        {c.measure !== 'epoch' && <Field label="시작"><select value={c.start} onChange={(event) => edit({ start: event.target.value })}>{options((date) => date < dates.at(-1)!)}</select></Field>}
        <Field label={c.measure === 'epoch' ? '날짜' : '끝'}><select value={c.end} onChange={(event) => edit({ end: event.target.value })}>{options((date) => c.measure === 'epoch' || date > dates[0]!)}</select></Field>
      </div>
      {c.measure === 'velocity' && <>
        <Field label="계산에 필요한 최소 관측일 수"><NumberInput value={c.minimumSamples} min={2} max={includedDates(c, dates).length} step={1} unit="개" onChange={(value) => { if (value) edit({ minimumSamples: value }) }} /></Field>
        {between.length > 0 && <fieldset className="dates"><legend>계산에 넣을 날짜</legend>{between.map((date) => <Check key={date} checked={!c.exclude.includes(date)} onChange={(on) => edit({ exclude: on ? c.exclude.filter((other) => other !== date) : [...c.exclude, date] })}>{date}</Check>)}</fieldset>}
      </>}
    </>}</Popover>
  )
}

import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { NETWORKS, num, place, signed, SUPPORTS, unit as unitName, VELOCITY_STATES } from '../engine/text'
import type { AnyGrid } from '../map/grid'
import { CATEGORIES, LAYERS, whyEmpty } from '../map/layers'
import type { GridSource } from '../map/source'
import { clamp } from '../map/spring'
import type { Cell, LayerName } from '../state/study'
import { Segmented } from '../ui/kit'
import { drawnRows, holding, MOST, reach, ROW, tableOrder, type View } from './rows'

const EXTRAS = ['samples', 'rmse', 'std', 'coherence'] as const
const longest = (names: string[]) => names.reduce((most, name) => name.length > most.length ? name : most, '')
const REASON = longest([SUPPORTS, VELOCITY_STATES, NETWORKS].flatMap((list) => Object.values(list).map(({ name }) => name)))
type Order = 'size' | 'place'
interface Props { source: GridSource | null; layer: LayerName; grid: AnyGrid; selected: Cell | null; onSelect: (cell: Cell) => void }

export function Cells(props: Props) {
  const { source, layer } = props, [order, setOrder] = useState<Order>('size'), kinds = CATEGORIES[layer]
  return <div className="cells">
    {!source || source.count(layer) < source.tiles ? <p role="status">지도를 다 읽으면 표로 보여줍니다.</p> : <>
      {!kinds && <Segmented label="순서" value={order} options={[{ value: 'size', label: '크기 순' }, { value: 'place', label: '위치 순' }]} onChange={setOrder} />}
      <Rows {...props} source={source} order={kinds ? 'place' : order} />
    </>}
  </div>
}

function Rows({ source, layer, grid, selected, order, onSelect }: Props & { source: GridSource; order: Order }) {
  const id = useId(), box = useRef<HTMLDivElement>(null), [view, setView] = useState<View>({ base: 0, top: 0, room: 0 }), { base } = view
  const total = grid.height * grid.width, rows = Math.min(total, MOST), index = selected && selected.row * grid.width + selected.column
  const plane = source.planes[layer]!
  const forOrder = useMemo(() => tableOrder(plane), [plane])
  const ranked = forOrder(order === 'size')
  const rank = useMemo(() => index === null ? null : ranked ? ranked.indexOf(index) : index, [ranked, index])
  const put = (base: number, top: number) => {
    const { current } = box, room = current!.clientHeight - ROW
    if (current!.scrollTop !== top) current!.scrollTop = top
    setView((now) => now.base === base && now.top === top && now.room === room ? now : { base, top, room })
  }
  const show = (row: number, from: View) => { const next = holding(from.base, row, total); put(next, reach(next === from.base ? from.top : -Infinity, box.current!.clientHeight - ROW, row - next, rows)) }
  useLayoutEffect(() => { if (rank === null) put(0, 0) }, [order, layer])
  useLayoutEffect(() => { if (rank !== null) show(rank, view) }, [rank, ranked, order])
  const resized = () => { const { base, top, room } = view, at = rank === null ? -1 : (rank - base) * ROW; if (at >= top && at + ROW <= top + room) show(rank!, view); else put(base, box.current!.scrollTop) }, latest = useRef(resized)
  latest.current = resized
  useEffect(() => { const observer = new ResizeObserver(() => latest.current()); observer.observe(box.current!); return () => observer.disconnect() }, [])
  const scrolled = () => {
    const { scrollTop: top, clientHeight } = box.current!, way = base + rows < total && top >= rows * ROW - clientHeight ? 1 : base > 0 && top <= ROW ? -1 : 0
    if (way && Math.abs(top - view.top) > view.room * 4) return way > 0 ? put(total - rows, top) : put(0, 0)
    const next = clamp(base + way * Math.floor(rows / 2), 0, total - rows)
    put(next, top + (base - next) * ROW)
  }
  const pick = (row: number) => { const cell = ranked ? ranked[row]! : row; onSelect({ row: Math.floor(cell / grid.width), column: cell % grid.width }) }
  const key = (event: KeyboardEvent) => {
    const page = Math.max(1, Math.floor(view.room / ROW) - 1), step = ({ ArrowUp: -1, ArrowDown: 1, PageUp: -page, PageDown: page, Home: -Infinity, End: Infinity } as Record<string, number>)[event.key]
    if (step === undefined || event.ctrlKey || event.altKey || event.metaKey) return
    event.preventDefault()
    pick(rank === null && Number.isFinite(step) ? base + Math.ceil(view.top / ROW) : clamp((rank ?? 0) + step, 0, total - 1))
  }
  const kinds = CATEGORIES[layer], unit = kinds || layer === 'samples' || layer === 'coherence' ? '' : layer === 'rmse' ? 'mm' : unitName(source.unit), extras = layer === 'value' ? EXTRAS.filter((name) => source.layers.includes(name) && source.count(name) === source.tiles) : []
  const { from, to } = drawnRows(view.top, view.room, rows), name = `${LAYERS[layer]} 표`
  return <div ref={box} className="scroll" tabIndex={0} role="group" aria-label={name} aria-activedescendant={rank !== null && rank - base >= from && rank - base < to ? `${id}${rank}` : undefined} style={{ '--row': `${ROW}px` } as React.CSSProperties} onScroll={scrolled} onKeyDown={key}>
    <div style={{ paddingTop: from * ROW, paddingBottom: (rows - to) * ROW }}><table aria-label={name} aria-rowcount={total + 1}><thead><tr><th>칸</th><th>{LAYERS[layer]}{unit && ` (${unit})`}</th>{extras.map((name) => <th key={name}>{LAYERS[name]}{name === 'rmse' ? ' (mm)' : name === 'std' && ` (${unit})`}</th>)}</tr></thead>
      <tbody>{Array.from({ length: to - from }, (_, i) => {
        const row = base + from + i, cell = ranked ? ranked[row]! : row, at = { row: Math.floor(cell / grid.width), column: cell % grid.width }, value = source.at(layer, at.row, at.column)
        return <tr key={row} id={`${id}${row}`} aria-rowindex={row + 2} aria-selected={row === rank} onClick={() => pick(row)}><th scope="row">{place(at)}</th>
          <td>{value === null ? <span className="note">{whyEmpty(source, at.row, at.column) ?? '값 없음'}</span> : kinds ? kinds[value]?.name : layer === 'value' ? signed(value, 2) : num(value, layer === 'samples' ? 0 : 2)}</td>
          {extras.map((name) => { const found = source.at(name, at.row, at.column); return <td key={name}>{found === null ? '' : num(found, name === 'samples' ? 0 : 2)}</td> })}</tr>
      })}</tbody>
      <tfoot aria-hidden><tr><th>{place({ row: grid.height - 1, column: grid.width - 1 })}</th><td>{kinds ? longest(kinds.map(({ name }) => name)) : REASON}</td></tr></tfoot></table></div>
  </div>
}

import { ChevronDown } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { count, num, place, signed, unit as unitName } from '../engine/text'
import type { AnyGrid } from '../map/grid'
import { CATEGORIES, LAYERS, whyEmpty } from '../map/layers'
import type { GridSource } from '../map/source'
import type { Cell, LayerName } from '../state/study'
import { Button, Segmented } from '../ui/kit'

const PAGE = 200
/** 값 옆에 함께 적는 근거. 자료에 있는 것만 나온다. */
const EXTRAS = ['samples', 'rmse', 'std', 'coherence'] as const
type Order = 'size' | 'place'
/** 지도를 칸의 목록으로 읽는다. 지도와 같은 값을 다시 읽지 않고 그대로 쓴다. */
export function Cells({ source, layer, grid, selected, onSelect }: { source: GridSource | null; layer: LayerName; grid: AnyGrid; selected: Cell | null; onSelect: (cell: Cell) => void }) {
  const [order, setOrder] = useState<Order>('size'), [shown, setShown] = useState(PAGE), whole = !!source && source.count(layer) === source.tiles, kinds = CATEGORIES[layer], box = useRef<HTMLDivElement>(null)
  useEffect(() => setShown(PAGE), [source, layer, order])
  const rows = useMemo(() => {
    const plane = source?.planes[layer]
    if (!whole || !plane) return null
    if (order === 'place' || kinds) return Array.from({ length: Math.min(shown, plane.length) }, (_, index) => index)
    // 앞에서 필요한 만큼만 고른다. 수백만 칸을 모두 늘어놓지 않는다.
    const sizes = Float64Array.from(plane, (value) => Number.isNaN(value) ? -1 : Math.abs(value)), least = Float64Array.from(sizes).sort()[Math.max(0, sizes.length - shown)]!
    const list: number[] = []
    for (let index = 0; index < sizes.length; index++) if (sizes[index]! >= least) list.push(index)
    return list.sort((a, b) => sizes[b]! - sizes[a]! || a - b).slice(0, shown)
  }, [source, layer, order, shown, whole])
  const unit = kinds || layer === 'samples' || layer === 'coherence' ? '' : layer === 'rmse' ? 'mm' : unitName(source?.unit ?? ''), extras = layer === 'value' && source ? EXTRAS.filter((name) => source.layers.includes(name) && source.count(name) === source.tiles) : []
  const total = grid.height * grid.width
  return <div className="cells">
    {!rows ? <p role="status">지도를 다 읽으면 표로 보여줍니다.</p> : <>
      {!kinds && <Segmented label="순서" value={order} options={[{ value: 'size', label: '크기 순' }, { value: 'place', label: '위치 순' }]} onChange={setOrder} />}
      <div ref={box} className="scroll" tabIndex={-1}><table aria-label={`${LAYERS[layer]} 표`}><thead><tr><th>칸</th><th>{LAYERS[layer]}{unit && ` (${unit})`}</th>{extras.map((name) => <th key={name}>{LAYERS[name]}{name === 'rmse' ? ' (mm)' : name === 'std' && ` (${unit})`}</th>)}</tr></thead>
        <tbody>{rows.map((index) => {
          const cell = { row: Math.floor(index / grid.width), column: index % grid.width }, value = source!.at(layer, cell.row, cell.column), on = selected?.row === cell.row && selected.column === cell.column
          return <tr key={index} aria-selected={on} onClick={() => onSelect(cell)}><th scope="row"><button type="button" aria-pressed={on}>{place(cell)}</button></th>
            <td>{value === null ? <span className="note">{whyEmpty(source!, cell.row, cell.column) ?? '값 없음'}</span> : kinds ? kinds[value]?.name : layer === 'value' ? signed(value, 2) : num(value, layer === 'samples' ? 0 : 2)}</td>
            {extras.map((name) => { const found = source!.at(name, cell.row, cell.column); return <td key={name}>{found === null ? '' : num(found, name === 'samples' ? 0 : 2)}</td> })}</tr>
        })}</tbody></table>
        {shown < total && <Button label={`${count(Math.min(PAGE, total - shown))}칸 더 보기`} icon={<ChevronDown size={16} />} onClick={() => setShown(shown + PAGE)} />}</div>
    </>}
  </div>
}

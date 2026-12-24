import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { call } from '../engine/client'
import { fileName, MEASURES, place, type Measure } from '../engine/text'
import { go, toast, useApp } from '../state/app'
import { browse, useOpen } from '../state/open'
import { dataset, edit, select, show, useStudy, type Cell, type Tool } from '../state/study'
import { cx, useLinger } from '../ui/env'
import { morph } from '../ui/morph'
import { useEntries } from './Nav'
import { TOOLS } from './Study'

interface Act { name: string; note?: string; run: () => void }
/** 이름으로 지도와 화면을 찾고, 칸 번호나 좌표로 자리를 찾는다. */
export function Command({ open, onClose }: { open: boolean; onClose: () => void }) {
  const box = useRef<HTMLDialogElement>(null), [shown] = useLinger(open, 200)
  useEffect(() => { if (open && !box.current!.open) box.current!.showModal(); else if (!open) box.current!.close() }, [open])
  return <dialog ref={box} className="command" aria-label="검색" onCancel={(event) => { event.preventDefault(); onClose() }} onClick={(event) => { if (event.target === box.current) onClose() }}>{shown && <Finder onClose={onClose} />}</dialog>
}
function Finder({ onClose }: { onClose: () => void }) {
  const [text, setText] = useState(''), [at, setAt] = useState(0), page = useApp((state) => state.page), entries = useEntries(), item = useStudy((state) => dataset(state)), project = useStudy((state) => state.project), on = page.name === 'project' && item ? item : null, opened = useOpen(), list = useRef<HTMLUListElement>(null)
  const query = text.trim().toLowerCase()
  // 칸 번호는 프로젝트의 지도와 바로 연 파일에서 모두 쓴다. 좌표는 좌표계를 아는 프로젝트에서만 쓴다.
  const grid = on?.grid ?? (page.name === 'velocity' ? opened.velocity?.report.grid : page.name === 'file' && opened.file?.kind === 'tiff' ? opened.file.info.grid : null)
  const acts = useMemo((): Act[] => {
    const all: Act[] = []
    const cell = grid && /^(\d+)\s*(?:행|,|\s)\s*(\d+)\s*열?$/.exec(query)
    if (cell) { const found = { row: Number(cell[1]), column: Number(cell[2]) }; if (found.row < grid.height && found.column < grid.width) all.push({ name: `${place(found)}로 가기`, note: '칸', run: () => morph(() => { if (on) { show(null); select(found) } else useOpen.setState({ cell: found }) }) }) }
    if (on) {
      const spot = /^(-?\d+(?:\.\d+)?)\s*[,\s]\s*(-?\d+(?:\.\d+)?)$/.exec(query), jump = (found: Cell) => morph(() => { show(null); select(found) })
      // 정수 두 개는 칸 번호이기도 하다. 쉼표로 나눠 적었거나 그런 칸이 없으면 좌표로도 가게 한다.
      if (spot && (/[.,]/.test(query) || !all.length) && Math.abs(Number(spot[1])) <= 180 && Math.abs(Number(spot[2])) <= 90) all.push({ name: `경도 ${spot[1]}, 위도 ${spot[2]}로 가기`, note: '좌표', run: () => void call('dataset.locate', { projectId: project!.id, datasetId: on.id, longitude: Number(spot[1]), latitude: Number(spot[2]) }).then(({ cell }) => cell ? jump({ row: cell.row ?? 0, column: cell.column ?? 0 }) : toast({ tone: 'plain', title: '이 지도 밖의 좌표입니다' }), () => toast({ tone: 'plain', title: '좌표를 읽을 수 없습니다', detail: '경도, 위도 순서로 적으세요. 예) 127.02, 37.51' })) })
      if (on.dates.length > 1) for (const measure of ['velocity', 'change', 'epoch'] as Measure[]) all.push({ name: MEASURES[measure].name, note: '지도에서 볼 것', run: () => edit({ measure }) })
      for (const [tool, name] of Object.entries(TOOLS) as Array<[Tool, string]>) if (tool !== 'decompose' || project!.datasets.filter((entry) => entry.component === 'los').length > 1) all.push({ name, note: project!.name, run: () => morph(() => show(tool)) })
    }
    for (const entry of entries ?? []) all.push({ name: fileName(entry.name), note: '지도', run: entry.open })
    return [...all, { name: '자료 열기', run: () => void browse() }, { name: '모든 지도', run: () => go({ name: 'home' }) }, { name: '위성자료', run: () => go({ name: 'catalog' }) }, { name: '설정', run: () => go({ name: 'settings' }) }]
      .filter((act) => !query || act.note === '칸' || act.note === '좌표' || act.name.toLowerCase().includes(query))
  }, [query, on, grid, entries, project]).slice(0, 9), chosen = Math.min(at, acts.length - 1)
  const keys = (event: KeyboardEvent) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key]
    if (step) { event.preventDefault(); setAt((chosen + step + acts.length) % Math.max(1, acts.length)) }
    else if (event.key === 'Enter' && acts[chosen]) { event.preventDefault(); onClose(); acts[chosen].run() }
  }
  return <><input autoFocus role="combobox" aria-expanded aria-controls="found" aria-activedescendant={acts[chosen] ? `found-${chosen}` : undefined} aria-label="지도, 화면, 칸 찾기" placeholder={on ? '지도, 화면, 칸 번호(12 34), 경도와 위도' : grid ? '지도, 화면, 칸 번호(12 34)' : '지도나 화면'} value={text} onChange={(event) => { setText(event.target.value); setAt(0) }} onKeyDown={keys} />
    {acts.length ? <ul ref={list} id="found" role="listbox" aria-label="찾은 것">{acts.map((act, index) => <li key={`${act.name}-${index}`} id={`found-${index}`} role="option" aria-selected={index === chosen} className={cx(index === chosen && 'on')} onPointerMove={() => setAt(index)} onClick={() => { onClose(); act.run() }}><strong>{act.name}</strong>{act.note && <span>{act.note}</span>}</li>)}</ul> : <p>찾는 것이 없습니다.</p>}</>
}

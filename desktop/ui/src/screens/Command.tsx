import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { call } from '../engine/client'
import type { Methods } from '../engine/contract'
import { component, fileName, MEASURES, place, type Measure } from '../engine/text'
import { LAYERS } from '../map/layers'
import { go, toast, useApp } from '../state/app'
import { browse, useOpen } from '../state/open'
import { ask, dataset, edit, openJob, openProject, platesOf, select, setStudy, show, useStudy, type Cell, type Tool } from '../state/study'
import { cannotRaise, raise, useTerrain } from '../state/terrain'
import { cx, useLinger } from '../ui/env'
import { morph } from '../ui/morph'
import { useEntries } from './Nav'
import { TOOLS } from './Study'

interface Act { name: string; note?: string; topics?: Array<keyof Methods>; asked?: boolean; exact?: boolean; run: () => void }
const TASKS: Record<Tool, { note: string; topics: Array<keyof Methods> }> = {
  compare: { note: '침하판으로 잰 값과 비교', topics: ['survey.compare', 'survey.template'] },
  slope: { note: '두 곳의 높이차 변화', topics: ['analysis.slope', 'slope.frame'] },
  regions: { note: '비슷하게 움직인 칸 묶기', topics: ['analysis.regions', 'result.regionEvidence'] },
  decompose: { note: '동서와 수직으로 나누기', topics: ['analysis.decomposeAligned', 'analysis.decompose'] },
  jobs: { note: '저장한 지도와 계산', topics: ['project.recent', 'study.review', 'job.retry'] }
}

export function Command({ open, onClose }: { open: boolean; onClose: () => void }) {
  const box = useRef<HTMLDialogElement>(null), [shown] = useLinger(open, 200), before = useRef(open), turn = useRef(0)
  if (open && !before.current) turn.current++
  before.current = open
  useEffect(() => { if (open && !box.current!.open) box.current!.showModal(); else if (!open) box.current!.close() }, [open])
  return <dialog ref={box} className="command" aria-label="검색" onCancel={(event) => { event.preventDefault(); onClose() }} onClick={(event) => { if (event.target === box.current) onClose() }}>{shown && <Finder key={turn.current} onClose={onClose} />}</dialog>
}

function useTopics(query: string) {
  const ready = useApp((state) => state.engine.kind === 'ready'), [found, setFound] = useState<{ query: string; methods: string[] }>({ query: '', methods: [] })
  useEffect(() => {
    if (!query || !ready) return
    const abort = new AbortController(), timer = setTimeout(() => void call('help.search', { query, language: 'ko' }, { signal: abort.signal, background: true }).then((list) => list.map(({ method }) => method), () => []).then((methods) => { if (!abort.signal.aborted) setFound({ query, methods }) }), 60)
    return () => { clearTimeout(timer); abort.abort() }
  }, [query, ready])
  return found.query === query ? found.methods : query && ready ? null : []
}

function Finder({ onClose }: { onClose: () => void }) {
  const [text, setText] = useState(''), [at, setAt] = useState(0), page = useApp((state) => state.page), entries = useEntries(), item = useStudy((state) => dataset(state)), project = useStudy((state) => state.project), jobs = useStudy((state) => state.jobs), on = page.name === 'project' && item ? item : null, opened = useOpen(), list = useRef<HTMLUListElement>(null)
  const query = text.trim().toLowerCase(), topics = useTopics(query)
  const grid = on?.grid ?? (page.name === 'velocity' ? opened.velocity?.report.grid : page.name === 'file' && opened.file?.kind === 'tiff' ? opened.file.info.grid : null)
  const acts = useMemo((): Act[] => {
    const all: Act[] = []
    const cell = grid && /^(\d+)\s*(?:행|,|\s)\s*(\d+)\s*열?$/.exec(query)
    if (cell) { const found = { row: Number(cell[1]), column: Number(cell[2]) }; if (found.row < grid.height && found.column < grid.width) all.push({ name: `${place(found)}로 가기`, note: '칸', exact: true, run: () => morph(() => { if (on) { show(null); select(found) } else useOpen.setState({ cell: found }) }) }) }
    if (on) {
      const spot = /^(-?\d+(?:\.\d+)?)\s*[,\s]\s*(-?\d+(?:\.\d+)?)$/.exec(query), jump = (found: Cell) => morph(() => { show(null); select(found) })
      if (spot && (/[.,]/.test(query) || !all.length) && Math.abs(Number(spot[1])) <= 180 && Math.abs(Number(spot[2])) <= 90) all.push({ name: `경도 ${spot[1]}, 위도 ${spot[2]}로 가기`, note: '좌표', exact: true, run: () => void call('dataset.locate', { projectId: project!.id, datasetId: on.id, longitude: Number(spot[1]), latitude: Number(spot[2]) }).then(({ cell }) => cell ? jump({ row: cell.row ?? 0, column: cell.column ?? 0 }) : toast({ tone: 'plain', title: '이 지도 밖의 좌표입니다' }), () => toast({ tone: 'plain', title: '좌표를 읽을 수 없습니다', detail: '경도, 위도 순서로 적으세요. 예) 127.02, 37.51' })) })
      if (on.dates.length > 1) for (const measure of ['velocity', 'change', 'epoch'] as Measure[]) all.push({ name: MEASURES[measure].name, note: '지도에서 볼 것', run: () => edit({ measure }) })
    }
    const last = entries?.find((entry) => !entry.key.startsWith('file:')), near = on ? project!.id : last?.key
    const visit = (panel: Tool | null, then = () => {}) => on ? morph(() => { show(panel); then() }) : void openProject(near!, panel).then((done) => { if (done) morph(then) })
    const add = (name: string, note: string, topics: Array<keyof Methods>, run: () => void, asked = true) => { if (near) all.push({ name, note: on ? note : `${last!.name}, ${note}`, topics, asked: asked || !on, run }) }
    for (const [tool, name] of Object.entries(TOOLS) as Array<[Tool, string]>) if (on ? tool !== 'decompose' || project!.datasets.filter((entry) => entry.component === 'los').length > 1 : tool !== 'decompose') {
      add(name, TASKS[tool].note, TASKS[tool].topics, () => visit(tool), false)
      if (tool === 'regions') add('침하판 자리', '구역마다 침하판을 놓을 곳', ['analysis.plates'], () => { const found = on && platesOf(jobs, on.id); if (found) morph(() => openJob(found)); else visit('regions') })
    }
    add('지도', '칸마다 움직임 보기', ['analysis.reading'], () => visit(null))
    add('기준점', '멈춰 있다고 보는 곳', ['study.plan'], () => visit(null, () => ask('reference')))
    add('측정 방향', on ? on.component === 'los' ? '위성 방향(LOS)' : component(on.component).name : '값이 어느 쪽의 움직임인지', all.some(({ name }) => name === TOOLS.decompose) ? [] : TASKS.decompose.topics, () => visit(null, () => ask('direction')))
    if (on) {
      add(LAYERS.support, '지도에서 볼 것', ['analysis.coverageChange'], () => visit(null, () => setStudy({ layer: 'support' })))
      if (on.dates.length > 2) add(LAYERS.rmse, '속도 직선에서 벗어난 정도(RMSE)', [], () => visit(null, () => { if (useStudy.getState().conditions!.measure !== 'velocity') edit({ measure: 'velocity' }); setStudy({ layer: 'rmse' }) }))
      if (!useTerrain.getState().land && !cannotRaise(on.grid)) add('입체로 보기', '땅의 높이 위에 움직임 얹기', ['terrain.preview', 'terrain.asterSearch'], () => { visit(null); void raise(project!.id, on.grid) })
    }
    for (const entry of entries ?? []) all.push({ name: fileName(entry.name), note: '지도', run: entry.open })
    all.push({ name: '자료 열기', topics: ['project.import', 'raster.velocity', 'raster.band'], run: () => void browse() }, { name: '모든 지도', run: () => go({ name: 'home' }) }, { name: '위성자료', topics: ['catalog.search', 'catalog.plan', 'catalog.areaSave', 'hyp3.review', 'hyp3.download'], run: () => go({ name: 'catalog' }) }, { name: '설정', run: () => go({ name: 'settings' }) })
    if (!query) return all.filter((act) => !act.asked)
    const weigh = (act: Act) => act.exact ? 0 : act.name.toLowerCase().includes(query) ? 1 : act.topics && act.note?.toLowerCase().includes(query) ? 2 : Math.min(...(act.topics ?? []).map((topic) => { const place = topics?.indexOf(topic) ?? -1; return place < 0 ? Infinity : 3 + place }))
    return all.map((act) => ({ act, weight: weigh(act) })).filter(({ weight }) => weight < Infinity).sort((a, b) => a.weight - b.weight).map(({ act }) => act)
  }, [query, topics, on, grid, entries, project, jobs]).slice(0, 9), chosen = Math.min(at, acts.length - 1)
  const keys = (event: KeyboardEvent) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key]
    if (step) { event.preventDefault(); setAt((chosen + step + acts.length) % Math.max(1, acts.length)) }
    else if (event.key === 'Enter' && acts[chosen]) { event.preventDefault(); onClose(); acts[chosen].run() }
  }
  return <><input autoFocus role="combobox" aria-expanded aria-controls="found" aria-activedescendant={acts[chosen] ? `found-${chosen}` : undefined} aria-label="지도, 화면, 칸 찾기" placeholder={on ? '지도, 화면, 칸 번호(12 34), 경도와 위도' : grid ? '지도, 화면, 칸 번호(12 34)' : '지도나 화면'} value={text} onChange={(event) => { setText(event.target.value); setAt(0) }} onKeyDown={keys} />
    {acts.length ? <ul ref={list} id="found" role="listbox" aria-label="찾은 것">{acts.map((act, index) => <li key={`${act.name}-${index}`} id={`found-${index}`} role="option" aria-selected={index === chosen} className={cx(index === chosen && 'on')} onPointerMove={() => setAt(index)} onClick={() => { onClose(); act.run() }}><strong>{act.name}</strong>{act.note && <span>{act.note}</span>}</li>)}</ul> : topics && <p>찾는 것이 없습니다.</p>}</>
}

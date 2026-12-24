import { Axis3d, ChevronRight, Hexagon, History, LayoutGrid, Map as MapIcon, Maximize2, Minimize2, PanelLeft, Plus, Satellite, Search, Settings, Triangle, TriangleRight } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { fileName } from '../engine/text'
import { fill, go, updateSettings, useApp } from '../state/app'
import { browse, openPath, useOpen } from '../state/open'
import { openProject, show, useStudy } from '../state/study'
import { readThumb, useKept } from '../state/thumbs'
import { cx, useLayout, useLinger, useScheme } from '../ui/env'
import { Mark } from '../ui/kit'
import { morph } from '../ui/morph'
import { goHome, TOOLS } from './Study'

export interface Entry { key: string; name: string; open: () => void }
/** 이 저장소의 프로젝트와, 프로젝트 없이 바로 연 속도 지도. 최근에 연 것이 앞이다. */
export function useEntries(): Entry[] | null {
  const projects = useApp((state) => state.projects), opened = useApp((state) => state.settings.opened)
  return projects && [
    ...projects.projects.map((item) => ({ key: item.id, name: item.name, open: () => void openProject(item.id) })),
    ...Object.keys(opened).filter((key) => key.startsWith('file:')).map((key) => ({ key, name: fileName(key), open: () => void openPath(key.slice(5)) }))
  ].sort((a, b) => (opened[b.key] ?? '').localeCompare(opened[a.key] ?? ''))
}

const ICONS = { compare: Triangle, slope: TriangleRight, regions: Hexagon, decompose: Axis3d, jobs: History }

export function Nav({ onFind }: { onFind: () => void }) {
  const { page, engine, settings, full } = useApp(), entries = useEntries(), project = useStudy((state) => state.project), panel = useStudy((state) => state.panel), velocity = useOpen((state) => state.velocity)
  const { narrow } = useLayout(), [peek, setPeek] = useState(false), open = narrow ? peek : !settings.folded, scheme = useScheme()
  const [shut, setShut] = useState(false)
  useKept()
  useEffect(() => setPeek(false), [page, panel, narrow])
  const here = page.name === 'project' ? page.id : page.name === 'velocity' && velocity ? `file:${velocity.path}` : null
  useEffect(() => setShut(false), [here, panel])
  // 연 순서로 목록이 뒤바뀌면 방금 누른 자리를 놓친다. 이미 보이는 것은 그 자리에 두고 새로 연 것만 위에 더한다.
  const order = useRef<string[]>([])
  if (entries) order.current = [...entries.filter((entry) => !order.current.includes(entry.key)).map((entry) => entry.key), ...order.current.filter((key) => entries.some((entry) => entry.key === key))]
  const recent = order.current.slice(0, page.name === 'project' ? 5 : 8).map((key) => entries!.find((entry) => entry.key === key)!)
  if (here && entries && !recent.some((entry) => entry.key === here)) { const missing = entries.find((entry) => entry.key === here); if (missing) recent.splice(-1, 1, missing) }
  const tools = (Object.keys(ICONS) as Array<keyof typeof ICONS>).filter((tool) => tool !== 'decompose' || (project?.datasets.filter((item) => item.component === 'los').length ?? 0) > 1)
  return (
    <nav className={cx('nav', !open && 'folded', narrow && peek && 'over')} aria-label="메뉴">
      <header><span className="brand"><Mark /><b>SatSonar</b></span>
        <button type="button" className="fold-nav" aria-label={open ? '메뉴 접기' : '메뉴 펼치기'} data-tip={open ? '메뉴 접기' : '메뉴 펼치기'} aria-expanded={open} onClick={() => narrow ? setPeek(!peek) : updateSettings({ folded: open })}><PanelLeft size={18} aria-hidden /></button></header>
      <Item icon={<Plus size={18} />} label="자료 열기" folded={!open} hint="Ctrl+O" disabled={engine.kind !== 'ready'} onClick={() => void browse()} />
      <Item icon={<Search size={18} />} label="검색" folded={!open} hint="Ctrl+K" onClick={onFind} />
      <Item icon={<LayoutGrid size={18} />} label="모든 지도" folded={!open} current={page.name === 'home'} onClick={() => here ? goHome(here) : go({ name: 'home' })} />
      {recent.length > 0 && <ul aria-label="최근 지도">{recent.map((entry) => {
        const thumb = readThumb(entry.key), active = entry.key === here, grown = active && page.name === 'project' && !!project && !shut
        return <li key={entry.key}>
          <Item icon={thumb ? <img src={thumb.src[scheme]} alt="" className={thumb.coarse ? 'coarse' : undefined} /> : <i className="hatch" />} label={entry.name} folded={!open} current={active && !grown} branch={entry.key.startsWith('file:') ? undefined : grown}
            onClick={() => { if (!active) entry.open(); else if (panel) morph(() => show(null)); else if (page.name === 'project') setShut(!shut) }} />
          <Branch>{grown && <>
            <li><Item icon={<MapIcon size={17} />} label="지도" folded={!open} current={!panel} onClick={() => morph(() => show(null))} /></li>
            {tools.map((tool) => { const Icon = ICONS[tool]; return <li key={tool}><Item icon={<Icon size={17} />} label={TOOLS[tool]} folded={!open} current={panel === tool} onClick={() => morph(() => show(tool))} /></li> })}
          </>}</Branch>
        </li>
      })}</ul>}
      <span className="grow" />
      <Item icon={<Satellite size={18} />} label="위성자료" folded={!open} current={page.name === 'catalog'} onClick={() => go({ name: 'catalog' })} />
      <Item icon={<Settings size={18} />} label="설정" folded={!open} current={page.name === 'settings'} onClick={() => go({ name: 'settings' })} />
      <Item icon={full ? <Minimize2 size={17} /> : <Maximize2 size={17} />} label={full ? '창으로 돌아가기' : '전체 화면'} folded={!open} hint="F11" onClick={() => void fill(!full)} />
    </nav>
  )
}

/** 연 지도의 화면들. 가지가 위에서부터 뻗어 나오고, 닫히면 끝에서부터 거둬진다. */
function Branch({ children }: { children: React.ReactNode }) {
  const [shown, leaving] = useLinger(children, 300)
  return shown ? <div className={cx('tree', leaving && 'leaving')} inert={leaving}><ul>{shown}</ul></div> : null
}

function Item({ icon, label, folded, current, branch, hint, disabled, onClick }: { icon: React.ReactNode; label: string; folded: boolean; current?: boolean; /** 아래에 가지가 있는 줄. 펼쳐져 있으면 참이다. */ branch?: boolean; hint?: string; disabled?: boolean; onClick: () => void }) {
  return <button type="button" className="item" aria-expanded={branch} aria-current={current ? 'page' : undefined} aria-label={label} aria-disabled={disabled || undefined} data-tip={folded ? label : hint} onClick={() => { if (!disabled) onClick() }}><span className="icon">{icon}</span><b>{label}</b>{branch !== undefined && <ChevronRight size={14} className="twig" aria-hidden />}</button>
}

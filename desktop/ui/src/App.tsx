import { RotateCw } from 'lucide-react'
import { useEffect, useLayoutEffect, useState } from 'react'
import { host, onHost, resolveDrop } from './engine/host'
import { explain } from './engine/text'
import { Catalog } from './screens/Catalog'
import { Command } from './screens/Command'
import { File } from './screens/File'
import { Home } from './screens/Home'
import { Nav } from './screens/Nav'
import { Settings } from './screens/Settings'
import { Study } from './screens/Study'
import { Undrawn } from './screens/Undrawn'
import { Velocity } from './screens/Velocity'
import { surface } from './map/surface'
import { boot, fill, go, startEngine, toast, useApp } from './state/app'
import { browse, openPath, useOpen } from './state/open'
import { useStudy } from './state/study'
import { readThumb } from './state/thumbs'
import { useLayout, useScheme } from './ui/env'
import { FoldLayer } from './ui/flight'
import { Guard } from './ui/Guard'
import { Button, Fade, Tips, Toasts } from './ui/kit'
import { morph } from './ui/morph'
import { reveal, say } from './ui/start'

export function App() {
  const { page: wanted, engine, begun } = useApp(), [page, setPage] = useState(wanted), scheme = useScheme(), { panel } = useLayout()
  const project = useStudy((state) => state.project), velocity = useOpen((state) => state.velocity), file = useOpen((state) => state.file)
  const [dropping, setDropping] = useState(false), [finding, setFinding] = useState(false)
  useEffect(() => {
    void (async () => {
      say('계산 엔진을 연결하고 있습니다')
      const { open } = await boot()
      if (open && useApp.getState().engine.kind === 'ready') { say('파일을 읽고 있습니다'); await openPath(open) }
      const { page, projects, settings: { opened } } = useApp.getState(), scheme = document.documentElement.dataset.theme as 'light' | 'dark'
      await reveal(page.name === 'home' ? [...(projects?.projects ?? []).map(({ id }) => id), ...Object.keys(opened)].flatMap((key) => readThumb(key)?.src[scheme] ?? []) : [], () => useApp.setState({ begun: true }))
    })()
    const idle = requestIdleCallback(() => void surface())
    return () => cancelIdleCallback(idle)
  }, [])
  useLayoutEffect(() => { document.documentElement.style.setProperty('--side', `${panel}px`) }, [panel])
  useLayoutEffect(() => { if (wanted !== page) queueMicrotask(() => { if (begun) morph(() => setPage(wanted)); else setPage(wanted) }) }, [wanted])
  useLayoutEffect(() => {
    const style = getComputedStyle(document.documentElement)
    void host('window.style', { dark: scheme === 'dark', caption: style.getPropertyValue('--frame').trim(), ink: style.getPropertyValue('--ink').trim() }).catch(() => {})
  }, [scheme])
  const name = page.name === 'project' ? project?.name : page.name === 'velocity' ? velocity?.path.split(/[\\/]/).pop() : page.name === 'file' ? file?.path.split(/[\\/]/).pop() : page.name === 'catalog' ? '위성자료' : page.name === 'settings' ? '설정' : null
  useEffect(() => { void host('window.title', { title: name ? `${name} - SatSonar` : 'SatSonar' }).catch(() => {}) }, [name])
  useEffect(() => {
    const stop = onHost('drop', ({ paths }) => { if (paths.length > 1) toast({ tone: 'caution', title: '첫 파일만 열었습니다' }); if (paths[0]) void openPath(paths[0]) })
    const key = (event: KeyboardEvent) => {
      if (event.key === 'F11') { event.preventDefault(); if (!event.repeat) void fill(!useApp.getState().full); return }
      if (!(event.ctrlKey || event.metaKey) || document.querySelector('dialog[open]:not(.command)')) return
      if (!useApp.getState().begun) return
      const letter = event.key.toLowerCase()
      if (letter === 'o') { event.preventDefault(); setFinding(false); void browse() } else if (letter === 'k') { event.preventDefault(); setFinding((now) => !now) }
    }
    let depth = 0
    const files = (event: DragEvent) => event.dataTransfer?.types.includes('Files')
    const enter = (event: DragEvent) => { if (files(event)) { event.preventDefault(); depth++; setDropping(true) } }
    const leave = () => { if (--depth <= 0) { depth = 0; setDropping(false) } }
    const over = (event: DragEvent) => event.preventDefault()
    const drop = (event: DragEvent) => { event.preventDefault(); depth = 0; setDropping(false); if (event.dataTransfer?.files.length) resolveDrop(event.dataTransfer.files) }
    const walk = (event: KeyboardEvent) => { if (event.key === 'Tab' || event.key.startsWith('Arrow')) document.documentElement.dataset.keys = '' }, touch = () => { delete document.documentElement.dataset.keys }
    const events: Array<[string, (event: never) => void]> = [['keydown', key], ['keydown', walk], ['pointerdown', touch], ['dragenter', enter], ['dragleave', leave], ['dragover', over], ['drop', drop]]
    events.forEach(([type, listener]) => addEventListener(type, listener as EventListener))
    return () => { stop(); events.forEach(([type, listener]) => removeEventListener(type, listener as EventListener)) }
  }, [])
  const cut = page.name !== 'home' && (engine.kind === 'stopped' || engine.kind === 'missing')
  return <>
    {begun && <div className="app"><Nav onFind={() => setFinding(true)} />
      <Guard key={page.name === 'project' ? page.id : page.name} instead={() => <Undrawn onLeave={page.name === 'home' ? undefined : () => go({ name: 'home' })} />}>{page.name === 'home' ? <Home /> : page.name === 'project' ? <Study /> : page.name === 'velocity' ? <Velocity /> : page.name === 'file' ? <File /> : page.name === 'catalog' ? <Catalog /> : <Settings />}</Guard></div>}
    <Fade className="cut" role="alert">{cut && <><strong>{engine.kind === 'stopped' ? explain(engine.error).title : '계산 엔진을 찾을 수 없습니다'}</strong><span>마지막으로 읽은 값입니다.</span><Button kind="primary" label="다시 연결" icon={<RotateCw size={16} />} onClick={() => void startEngine()} /></>}</Fade>
    <FoldLayer /><Command open={finding} onClose={() => setFinding(false)} /><Toasts /><Tips />
    <Fade className="drop">{dropping && <p>자료 열기</p>}</Fade>
  </>
}

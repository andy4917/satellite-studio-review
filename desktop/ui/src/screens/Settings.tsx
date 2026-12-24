import { Check as Tick, FolderOpen, FolderPen, RotateCcw, RotateCw } from 'lucide-react'
import { useState } from 'react'
import { asError, call } from '../engine/client'
import type { EngineInfo } from '../engine/contract'
import { host } from '../engine/host'
import { startEngine, updateSettings, useApp } from '../state/app'
import { FILTERS } from '../state/open'
import { setStudy, working } from '../state/study'
import type { EngineError } from '../engine/client'
import { Button, Fade, Field, NumberInput, PathInput, Reveal, Segmented, Trouble } from '../ui/kit'
import { fade } from '../ui/morph'

const SHORTCUTS = [
  ['자료 열기', 'Ctrl', 'O'], ['지도, 화면, 칸 찾기', 'Ctrl', 'K'], ['전체 화면', 'F11'], ['넓게 보기', 'F9'], ['지도 저장', 'Ctrl', 'S'], ['조건 되돌리기', 'Ctrl', 'Z'],
  ['칸 옮기기', '←', '↑', '↓', '→'], ['10칸씩 옮기기', 'Shift', '방향키'], ['지도 확대와 축소', '+', '−'], ['지도를 화면에 맞추기', '0'], ['칸 비교에 더하기', 'Ctrl', '누르기'], ['고른 칸 닫기', 'Esc']
]
const BUSY = '지금 하는 작업이 끝난 뒤에 바꿀 수 있습니다.'
/** 엔진은 시작할 때만 저장 위치와 외부 엔진을 받는다. 바꾸면 다시 시작한다. */
async function restart(patch: Parameters<typeof updateSettings>[0]) { updateSettings(patch); await startEngine() }

export function Settings() {
  const { settings, workspace, info, engine, limits, capabilities } = useApp(), [python, setPython] = useState(settings.python ?? ''), [seconds, setSeconds] = useState(settings.timeoutSeconds), [found, setFound] = useState<{ info?: EngineInfo; error?: EngineError; busy?: boolean }>({})
  const place = settings.workspace ?? info!.defaultWorkspace, moving = engine.kind === 'starting'
  const move = async (next: string | null) => { setStudy({ project: null }); await restart({ workspace: next }) }
  const pick = async () => { const paths = await host('dialog.open', { title: '지도를 저장할 폴더', folder: true }); if (paths?.[0]) await move(paths[0]) }
  const probe = async () => { setFound({ busy: true }); try { setFound({ info: await call('engine.probe', {}) }) } catch (error) { setFound({ error: asError(error) }) } }
  const changed = python !== (settings.python ?? '') || (python !== '' && seconds !== settings.timeoutSeconds)
  return <main className="pane page settings"><h1>설정</h1>
    <div><section><h2>화면</h2>
      <div className="setting"><span>밝기</span><Segmented label="밝기" value={settings.theme} options={[{ value: 'system', label: '자동', tip: 'Windows 설정을 따릅니다' }, { value: 'light', label: '밝게' }, { value: 'dark', label: '어둡게' }]} onChange={(theme) => fade(() => updateSettings({ theme }))} /></div>
      <div className="setting"><span>움직임</span><Segmented label="움직임" value={settings.motion} options={[{ value: 'system', label: '자동', tip: 'Windows 설정을 따릅니다' }, { value: 'reduced', label: '줄이기' }]} onChange={(motion) => updateSettings({ motion })} /></div></section>
    <section><h2>지도를 저장하는 곳</h2><p className="path">{place}</p>
      <Reveal>{engine.kind === 'stopped' && <Trouble error={engine.error} />}</Reveal>
      <div className="row"><Button label="폴더 바꾸기" icon={<FolderPen size={16} />} busy={moving} blocked={moving ? '계산 엔진을 연결하고 있습니다.' : working() ? BUSY : null} onClick={() => void pick()} /><Button label="폴더 열기" icon={<FolderOpen size={16} />} onClick={() => void host('file.reveal', { path: workspace || place }).catch(() => {})} />
        <Fade>{settings.workspace && <Button label="처음 폴더로" icon={<RotateCcw size={16} />} blocked={working() ? BUSY : null} onClick={() => void move(null)} />}</Fade></div>
      <p className="note">폴더를 바꿔도 앞의 폴더에 든 지도는 그대로 남습니다.</p></section>
    <section><h2>위성자료 처리 프로그램</h2><p>HyP3와 NISAR 원자료를 처리할 때만 씁니다. MintPy가 설치된 Python을 고르세요.</p>
      <Field label="Python 실행 파일"><PathInput value={python} title="Python 실행 파일" filter={FILTERS.python} onChange={(next) => { setPython(next); setFound({}) }} /></Field>
      <Reveal>{python && <Field label="한 작업의 제한 시간"><NumberInput value={seconds} min={1} max={limits?.maximumEngineTimeoutSeconds} step={1} unit="초" placeholder={limits ? String(limits.engineTimeoutSeconds) : undefined} onChange={setSeconds} /></Field>}</Reveal>
      <div className="row"><Button kind={changed ? 'primary' : 'plain'} label="적용하기" icon={<Tick size={16} />} blocked={!changed ? '바뀐 것이 없습니다.' : working() ? BUSY : null} onClick={() => void restart({ python: python || null, timeoutSeconds: python ? seconds : null }).then(() => { if (useApp.getState().capabilities?.engineConfigured) void probe() })} />
        <Fade>{capabilities?.engineConfigured && !changed && <Button label="다시 확인" icon={<RotateCw size={16} />} busy={found.busy} blocked={found.busy ? '확인하고 있습니다.' : null} onClick={() => void probe()} />}</Fade></div>
      <Reveal>{found.info && <p>Python {found.info.pythonVersion}, MintPy {found.info.mintPyVersion}, GDAL {found.info.gdalVersion}</p>}</Reveal><Reveal>{found.error && <Trouble error={found.error} />}</Reveal></section>
    <section><h2>버전</h2><p>SatSonar {info!.version}</p></section></div>
    <section className="keyboard"><h2>단축키</h2><dl>{SHORTCUTS.map(([what, ...keys]) => <div key={what}><dt>{what}</dt><dd>{keys.map((key) => <kbd key={key}>{key}</kbd>)}</dd></div>)}</dl></section>
  </main>
}

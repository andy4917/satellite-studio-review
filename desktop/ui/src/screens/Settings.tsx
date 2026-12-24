import { useState } from 'react'
import { asError, call } from '../engine/client'
import type { EngineInfo } from '../engine/contract'
import { host } from '../engine/host'
import { startEngine, updateSettings, useApp } from '../state/app'
import { FILTERS } from '../state/open'
import { setStudy, working } from '../state/study'
import type { EngineError } from '../engine/client'
import { Button, Field, NumberInput, PathInput, Segmented, Trouble } from '../ui/kit'
import { fade } from '../ui/morph'

const SHORTCUTS = [
  ['자료 열기', 'Ctrl', 'O'], ['지도, 화면, 칸 찾기', 'Ctrl', 'K'], ['전체 화면', 'F11'], ['넓게 보기', 'F9'], ['지도 저장', 'Ctrl', 'S'], ['조건 되돌리기', 'Ctrl', 'Z'],
  ['칸 옮기기', '←', '↑', '↓', '→'], ['10칸씩 옮기기', 'Shift', '방향키'], ['지도 확대와 축소', '+', '−'], ['지도를 화면에 맞추기', '0'], ['칸 비교에 더하기', 'Ctrl', '누르기'], ['고른 칸 닫기', 'Esc']
]
const BUSY = '진행 중인 작업이 끝난 뒤에 바꿀 수 있습니다.'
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
      <div className="setting"><span>밝기</span><Segmented label="밝기" value={settings.theme} options={[{ value: 'system', label: 'Windows대로' }, { value: 'light', label: '밝게' }, { value: 'dark', label: '어둡게' }]} onChange={(theme) => fade(() => updateSettings({ theme }))} /></div>
      <div className="setting"><span>움직임</span><Segmented label="움직임" value={settings.motion} options={[{ value: 'system', label: 'Windows대로' }, { value: 'reduced', label: '줄이기' }]} onChange={(motion) => updateSettings({ motion })} /></div></section>
    <section><h2>지도를 저장하는 곳</h2><p className="path">{place}</p>
      {engine.kind === 'stopped' && <Trouble error={engine.error} />}
      <div className="row"><Button blocked={moving ? '계산 엔진을 연결하는 중입니다.' : working() ? BUSY : null} onClick={() => void pick()}>{moving ? '연결하는 중' : '폴더 바꾸기'}</Button>{settings.workspace && <Button blocked={working() ? BUSY : null} onClick={() => void move(null)}>처음 폴더로</Button>}
        <Button onClick={() => void host('file.reveal', { path: workspace || place }).catch(() => {})}>폴더 열기</Button></div>
      <p className="note">폴더를 바꾸면 그 폴더에 저장된 지도가 보입니다. 앞의 폴더는 그대로 남습니다.</p></section>
    <section><h2>위성자료 처리 프로그램</h2><p>HyP3와 NISAR 원자료를 시계열로 만들 때만 필요합니다. MintPy가 설치된 Python 실행 파일을 고르세요.</p>
      <Field label="Python 실행 파일"><PathInput value={python} title="Python 실행 파일" filter={FILTERS.python} onChange={(next) => { setPython(next); setFound({}) }} /></Field>
      {python && <Field label="한 작업의 제한 시간"><NumberInput value={seconds} min={1} max={limits?.maximumEngineTimeoutSeconds} step={1} unit="초" placeholder={limits ? String(limits.engineTimeoutSeconds) : undefined} onChange={setSeconds} /></Field>}
      <div className="row"><Button kind={changed ? 'primary' : 'plain'} blocked={!changed ? '바뀐 것이 없습니다.' : working() ? BUSY : null} onClick={() => void restart({ python: python || null, timeoutSeconds: python ? seconds : null })}>적용하기</Button>
        {capabilities?.engineConfigured && !changed && <Button blocked={found.busy ? '확인하는 중입니다.' : null} onClick={() => void probe()}>{found.busy ? '확인하는 중' : '설치 상태 확인'}</Button>}</div>
      {found.info && <p>Python {found.info.pythonVersion}, MintPy {found.info.mintPyVersion}, GDAL {found.info.gdalVersion}</p>}{found.error && <Trouble error={found.error} />}</section>
    <section><h2>버전</h2><p>SatSonar {info!.version}</p></section></div>
    <section className="keyboard"><h2>단축키</h2><dl>{SHORTCUTS.map(([what, ...keys]) => <div key={what}><dt>{what}</dt><dd>{keys.map((key) => <kbd key={key}>{key}</kbd>)}</dd></div>)}</dl></section>
  </main>
}

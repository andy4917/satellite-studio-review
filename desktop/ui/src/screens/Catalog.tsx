import { Check as Tick, ChevronDown, Copy, Images, MapPinned, RotateCw, Search, X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { asError, call, isAbort, type EngineError, type Params } from '../engine/client'
import type { CatalogQuery, CatalogResult, PairPlan } from '../engine/contract'
import { bytes, count, num } from '../engine/text'
import { startEngine, useApp } from '../state/app'
import { useProcess } from '../state/process'
import { useStudy, working } from '../state/study'
import { cx, useSize } from '../ui/env'
import { morph } from '../ui/morph'
import { Button, Card, Check, Fade, Field, NumberInput, Popover, Reveal, Said, Segmented, Trouble } from '../ui/kit'
import { ms } from './plot'
import { Processing, ProcessState } from './Processing'

type Scene = CatalogResult['scenes'][number]
const PRODUCTS: Record<CatalogQuery['product'], string> = { sentinel1Slc: 'Sentinel-1 SLC', sentinel1Burst: 'Sentinel-1 버스트', nisarGunw: 'NISAR 변위 (GUNW)', nisarSme2: 'NISAR 토양수분 (SME2)' }
const WAYS = { ascending: '상행', descending: '하행' }
const CHANNELS: Record<string, string> = { vv: 'VV', vh: 'VH', hh: 'HH', hv: 'HV', vV_VH: 'VV+VH', hH_HV: 'HH+HV' }
const REASONS: Record<string, string> = {
  duplicate: '중복', outsideDates: '기간 밖', outsideArea: '영역 밖', differentTrack: '다른 궤도', differentDirection: '다른 진행 방향', differentBeamMode: '다른 촬영 방식', differentBurst: '다른 버스트',
  polarizationMismatch: '다른 편파', missingBaseline: '기선 정보 없음', unsupportedProduct: '지원하지 않는 자료'
}
const day = (scene: Scene) => scene.acquired.slice(0, 10)
type Found = { kind: 'idle' } | { kind: 'busy' } | { kind: 'error'; error: EngineError; asked: string } | { kind: 'ready'; result: CatalogResult; query: CatalogQuery; base: Scene | null }

export function Catalog() {
  const [tab, setTab] = useState<'find' | 'process'>('find')
  const tabs = <Segmented label="할 일" value={tab} options={[{ value: 'find', label: '찾기' }, { value: 'process', label: '시계열 만들기' }]} onChange={(next) => morph(() => setTab(next))} />
  const { job, error, starting } = useProcess(), idle = !job && !error && !starting
  return tab === 'find' ? <Find tabs={tabs} /> : <main className={cx('pane catalog', idle && 'start')}><header className="name"><h1>위성자료</h1></header><ProcessState /><div className="side"><Card className="controls" label="조절">{tabs}<Processing /></Card></div></main>
}

function Find({ tabs }: { tabs: React.ReactNode }) {
  const offline = useApp((state) => state.offline), engine = useApp((state) => state.engine.kind), bounds = useStudy((state) => state.bounds), today = new Date().toISOString().slice(0, 10)
  const own = bounds && !bounds.crossesAntimeridian ? [bounds.west, bounds.south, bounds.east, bounds.north].map((value) => value.toFixed(5)).join(',') : ''
  const [query, setQuery] = useState<CatalogQuery>({ product: 'sentinel1Slc', area: own, start: `${Number(today.slice(0, 4)) - 1}${today.slice(4)}`, end: today, limit: 100, direction: null, relativeOrbit: null, polarization: null })
  const [found, setFound] = useState<Found>({ kind: 'idle' }), [chosen, setChosen] = useState<string | null>(null), [copied, setCopied] = useState<string | null>(null), abort = useRef<AbortController | null>(null)
  // 아직 찾은 것이 없을 때는 조건이 화면의 주인이다. 찾기 시작하면 오른쪽으로 비켜나 결과에 자리를 내준다.
  const idle = found.kind === 'idle' || found.kind === 'error' && found.asked !== JSON.stringify(query)
  useEffect(() => () => abort.current?.abort(), [])
  useEffect(() => { if (!copied) return; const timer = setTimeout(() => setCopied(null), 1600); return () => clearTimeout(timer) }, [copied])
  const patch = (next: Partial<CatalogQuery>) => setQuery({ ...query, ...next }), dated = (text: string) => /^\d{4}-\d\d-\d\d$/.test(text) && !Number.isNaN(ms(text))
  const blocked = !query.area.trim() ? '찾을 곳을 적으세요.' : !dated(query.start) || !dated(query.end) ? '날짜를 2024-01-31처럼 적으세요.' : query.start > query.end ? '시작일이 종료일보다 앞서야 합니다.' : engine !== 'ready' ? '계산 엔진을 연결하고 있습니다.' : null
  const search = async (base?: Scene) => {
    abort.current?.abort()
    const { signal } = abort.current = new AbortController(), sent = base && found.kind === 'ready' ? found.query : { ...query, area: query.area.trim() }
    morph(() => setFound({ kind: 'busy' }))
    try {
      const result = base ? await call('catalog.stack', { query: sent, reference: base }, { signal }) : await call('catalog.search', sent, { signal })
      morph(() => { setFound({ kind: 'ready', result, query: sent, base: base ?? null }); setChosen(base?.id ?? null) })
    } catch (error) { if (!isAbort(error)) morph(() => setFound({ kind: 'error', error: asError(error), asked: JSON.stringify(query) })) }
  }
  /** 켜기만 하고 다시 누르게 하지 않는다. 적은 조건이 갖춰졌으면 이어서 찾는다. */
  const online = async () => { await startEngine({ offline: false }); const now = useApp.getState(); if (!blocked && !now.offline && now.engine.kind === 'ready') void search() }
  const scenes = found.kind === 'ready' ? found.result.scenes : [], scene = scenes.find((item) => item.id === chosen) ?? null, excluded = found.kind === 'ready' ? found.result.excluded : []
  const changed = found.kind === 'ready' && JSON.stringify({ ...query, area: query.area.trim() }) !== JSON.stringify(found.query)
  return <main className={cx('pane catalog', idle && 'start')}>
    <header className="name"><h1>위성자료</h1><Fade className="busy" role="status">{found.kind === 'busy' && <>검색 서버에서 찾고 있습니다<progress /></>}</Fade></header>
    <div className="found">
      {found.kind === 'error' && found.asked === JSON.stringify(query) ? <div className="middle"><Trouble error={found.error}><Button label="다시 검색하기" icon={<RotateCw size={16} />} onClick={() => void search()} /></Trouble></div>
        : found.kind !== 'ready' ? <div className="middle" />
        : !scenes.length ? <div className="middle"><p>조건에 맞는 자료가 없습니다. 기간을 늘리거나 조건을 줄여 보세요.</p></div>
        : <><Footprints scenes={scenes} chosen={chosen} onChoose={setChosen} />
          <p>{found.base ? `${day(found.base)} 영상과 짝이 될 수 있는 영상 ${count(scenes.length)}개` : `${PRODUCTS[found.query.product]} ${count(scenes.length)}개`}{found.result.limited && ', 더 있습니다. 조건을 좁히거나 최대 개수를 늘리세요.'}{changed && ' 조건을 바꾸기 전에 찾은 결과입니다.'}{excluded.length > 0 && <Popover label="뺀 자료" trigger={`뺀 자료 ${count(excluded.length)}개`}>{() => <dl className="facts">{[...new Set(excluded.map((item) => item.reason))].map((reason) => <div key={reason}><dt>{REASONS[reason]}</dt><dd>{count(excluded.filter((item) => item.reason === reason).length)}</dd></div>)}</dl>}</Popover>}</p>
          <Scenes scenes={scenes} chosen={chosen} onChoose={setChosen} stack={!!found.base} /></>}
    </div>
    <div className="side">
      <Card className="controls" label="조절">{tabs}
        <Field label="자료"><select value={query.product} onChange={(event) => patch({ product: event.target.value as CatalogQuery['product'] })}>{Object.entries(PRODUCTS).map(([value, name]) => <option key={value} value={value}>{name}</option>)}</select></Field>
        <Field label="찾을 곳 (경도, 위도)"><span className="path-input"><input aria-label="찾을 곳 (경도, 위도)" value={query.area} placeholder="127.02, 37.51" spellCheck={false} onChange={(event) => patch({ area: event.target.value })} onKeyDown={(event) => { if (event.key === 'Enter' && !blocked && !offline) void search() }} />{own && query.area !== own && <button type="button" aria-label="연 지도의 영역 쓰기" data-tip="연 지도의 영역 쓰기" onClick={() => patch({ area: own })}><MapPinned size={16} aria-hidden /></button>}</span></Field>
        <div className="pair"><Field label="시작일"><input value={query.start} maxLength={10} onChange={(event) => patch({ start: event.target.value })} /></Field><Field label="종료일"><input value={query.end} maxLength={10} onChange={(event) => patch({ end: event.target.value })} /></Field></div>
        <div className="lines"><Popover className="line" label="세부 조건" trigger={<><span>세부 조건</span><b>{[query.direction && WAYS[query.direction], query.relativeOrbit && `궤도 ${query.relativeOrbit}`, query.polarization && CHANNELS[query.polarization]].filter(Boolean).join(', ') || '없음'}</b></>}>{() => <>
          <Field label="진행 방향"><select value={query.direction ?? ''} onChange={(event) => patch({ direction: (event.target.value || null) as CatalogQuery['direction'] })}><option value="">모두</option><option value="ascending">상행</option><option value="descending">하행</option></select></Field>
          <Field label="상대 궤도"><NumberInput value={query.relativeOrbit ?? null} min={1} max={175} step={1} placeholder="모두" onChange={(relativeOrbit) => patch({ relativeOrbit })} /></Field>
          <Field label="편파"><select value={query.polarization ?? ''} onChange={(event) => patch({ polarization: (event.target.value || null) as CatalogQuery['polarization'] })}><option value="">모두</option>{Object.entries(CHANNELS).map(([value, name]) => <option key={value} value={value}>{name}</option>)}</select></Field>
          <Field label="최대 개수"><NumberInput value={query.limit ?? 100} min={1} max={2000} step={1} onChange={(limit) => patch({ limit: limit ?? 100 })} /></Field></>}</Popover></div>
        {offline ? <><p className="note">검색하면 위에 적은 조건만 미국 ASF 서버로 보냅니다.</p>
          <Button kind="primary" blocked={engine === 'starting' ? '계산 엔진을 연결하고 있습니다.' : working() ? '지금 하는 작업이 끝난 뒤에 켤 수 있습니다.' : null} onClick={() => void online()}>{blocked ? '온라인 검색 켜기' : '온라인으로 검색하기'}</Button></>
          : <div className="save">{found.kind === 'busy' ? <Button label="검색 취소" icon={<X size={16} />} onClick={() => { abort.current?.abort(); morph(() => setFound({ kind: 'idle' })) }} /> : <Button kind="primary" label="검색하기" icon={<Search size={16} />} blocked={blocked} onClick={() => void search()} />}</div>}
      </Card>
      {scene && <Card className="summary" label="고른 영상" shows={scene.id}><header><h2>{day(scene)}</h2></header><p className="path">{scene.sceneName}</p>
        <dl className="facts">{([['위성', scene.platform], ['진행 방향', scene.direction && WAYS[scene.direction]], ['촬영 방식', scene.beamMode], ['크기', scene.sizeBytes == null ? null : bytes(scene.sizeBytes)]] as const).map(([name, value]) => value && <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
        <div className="save"><Button label={copied === scene.id ? '영상 이름을 복사했습니다' : '영상 이름 복사'} icon={copied === scene.id ? <Tick size={16} /> : <Copy size={16} />} onClick={() => void navigator.clipboard.writeText(scene.sceneName).then(() => setCopied(scene.id))} />
          {found.kind === 'ready' && !found.base && found.query.product === 'sentinel1Slc' && <Button label="짝이 될 영상 찾기" icon={<Images size={16} />} onClick={() => void search(scene)} />}</div><Said>{copied === scene.id && ['영상 이름을 복사했습니다']}</Said></Card>}
      {found.kind === 'ready' && found.base && <Card className="summary" label="간섭쌍"><Pairs scenes={scenes} /></Card>}
    </div>
  </main>
}

function Scenes({ scenes, chosen, onChoose, stack }: { scenes: Scene[]; chosen: string | null; onChoose: (id: string) => void; stack: boolean }) {
  const [shown, setShown] = useState(100)
  return <div className="scroll"><table aria-label="찾은 영상"><thead><tr><th>촬영일</th><th>진행 방향</th><th>궤도</th><th>편파</th>{stack && <><th>날짜 차이</th><th>수직 기선</th></>}</tr></thead>
    <tbody>{scenes.slice(0, shown).map((item) => <tr key={item.id} aria-selected={item.id === chosen} onClick={() => onChoose(item.id)}><th scope="row"><button type="button" aria-pressed={item.id === chosen}>{day(item)}</button></th><td>{item.direction ? WAYS[item.direction] : ''}</td><td>{item.relativeOrbit ?? ''}</td><td>{item.polarization ?? ''}</td>
      {stack && <><td>{item.temporalBaselineDays == null ? '' : `${num(item.temporalBaselineDays, 0)}일`}</td><td>{item.perpendicularBaselineMetres == null ? '' : `${num(item.perpendicularBaselineMetres, 0)} m`}</td></>}</tr>)}</tbody></table>
    {scenes.length > shown && <Button label="더 보기" icon={<ChevronDown size={16} />} onClick={() => setShown(shown + 100)} />}</div>
}

/** 촬영 범위의 바깥 고리. 서로의 자리를 견주는 그림이라 배경 지도는 없다. */
const rings = (wkt: string) => [...wkt.matchAll(/\(([^()]+)\)/g)].map(([, text]) => text!.split(',').map((pair) => pair.trim().split(/\s+/).slice(0, 2).map(Number) as [number, number]))
function Footprints({ scenes, chosen, onChoose }: { scenes: Scene[]; chosen: string | null; onChoose: (id: string) => void }) {
  const [box, { width, height }] = useSize<HTMLDivElement>(), shapes = useMemo(() => scenes.map((item) => ({ id: item.id, rings: rings(item.footprintWkt) })), [scenes]), points = shapes.flatMap((shape) => shape.rings.flat())
  const xs = points.map(([x]) => x), ys = points.map(([, y]) => y), [west, east, south, north] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)], squeeze = Math.cos((south + north) / 2 * Math.PI / 180)
  const k = Math.min((width - 40) / ((east - west) * squeeze || 1), (height - 40) / (north - south || 1)), X = (x: number) => width / 2 + (x - (west + east) / 2) * squeeze * k, Y = (y: number) => height / 2 - (y - (south + north) / 2) * k
  const path = (list: Array<Array<[number, number]>>) => list.map((ring) => `M${ring.map(([x, y]) => `${X(x).toFixed(1)} ${Y(y).toFixed(1)}`).join('L')}Z`).join(''), top = shapes.find((shape) => shape.id === chosen)
  return <div ref={box} className="footprints">{width > 0 && points.length > 0 && <svg width={width} height={height} role="img" aria-label={`촬영 범위 ${shapes.length}개`}>{shapes.map((shape) => <path key={shape.id} d={path(shape.rings)} onClick={() => onChoose(shape.id)} />)}{top && <path className="on" d={path(top.rings)} />}</svg>}</div>
}

/** 짝지은 결과. 짝지을 영상이 없는 것, 조건에 맞는 쌍이 없는 것, 쌍은 있지만 끊긴 것은 고칠 자리가 서로 다르다. */
function linked({ pairs, components, isolated, excluded }: PairPlan): string {
  const usable = components.flat().length, alone = isolated.length, groups = components.length - alone
  if (usable < 2) return usable ? '짝지을 수 있는 영상이 하나뿐입니다.' : '짝지을 수 있는 영상이 없습니다.'
  if (!pairs.length) return '이 조건에 맞는 쌍이 없습니다.'
  if (components.length === 1) return excluded.length ? '나머지 영상은 모두 이어집니다.' : '모든 영상이 이어집니다.'
  return groups > 1 ? `영상이 ${groups}묶음으로 끊겨 하나의 시계열로 만들 수 없습니다.${alone ? ` 짝이 없는 영상도 ${alone}개입니다.` : ''}` : `짝이 없는 영상이 ${alone}개라 하나의 시계열로 만들 수 없습니다.`
}
/** 고른 한계 안에서 짝지을 수 있는 영상과, 모두 이어지는지. */
function Pairs({ scenes }: { scenes: Scene[] }) {
  const [channel, setChannel] = useState<'vv' | 'vh' | 'hh' | 'hv'>('vv'), [days, setDays] = useState<number | null>(24), [metres, setMetres] = useState<number | null>(150), [overlap, setOverlap] = useState(true), [plan, setPlan] = useState<PairPlan | null>(null), [error, setError] = useState<EngineError | null>(null)
  useEffect(() => {
    if (!days || !metres) { setPlan(null); return }
    const abort = new AbortController(), timer = setTimeout(() => call('catalog.plan', { scenes, criteria: { channel, maxDays: days, maxMetres: metres, requireOverlap: overlap } } as Params<'catalog.plan'>, { signal: abort.signal }).then((next) => { setPlan(next); setError(null) }, (reason) => { if (!isAbort(reason)) { setPlan(null); setError(asError(reason)) } }), 160)
    return () => { abort.abort(); clearTimeout(timer) }
  }, [scenes, channel, days, metres, overlap])
  return <><header><h2>간섭쌍</h2></header>
    <div className="pair"><Field label="최대 날짜 차이"><NumberInput value={days} min={1} unit="일" onChange={setDays} /></Field><Field label="최대 수직 기선"><NumberInput value={metres} min={1} unit="m" onChange={setMetres} /></Field></div>
    <Field label="편파"><select value={channel} onChange={(event) => setChannel(event.target.value as 'vv')}>{(['vv', 'vh', 'hh', 'hv'] as const).map((value) => <option key={value} value={value}>{CHANNELS[value]}</option>)}</select></Field>
    <Check checked={overlap} onChange={setOverlap}>같은 곳을 찍은 영상끼리만 짝짓습니다.</Check>
    {plan && <div className="reading">{plan.components.length ? <p className="big"><strong>{plan.pairs.length}</strong><span>쌍</span></p> : <p className="big void"><strong>영상 없음</strong></p>}<p>{linked(plan)}{plan.excluded.length > 0 && ` ${[...new Set(plan.excluded.map((item) => item.reason))].map((reason) => `${REASONS[reason]} ${plan.excluded.filter((item) => item.reason === reason).length}개`).join(', ')}는 짝짓지 않았습니다.`}</p></div>}
    {plan && <PairGraph scenes={scenes} plan={plan} />}<Reveal>{error && <Trouble error={error} />}</Reveal></>
}
function PairGraph({ scenes, plan }: { scenes: Scene[]; plan: PairPlan }) {
  const [box, { width }] = useSize<HTMLDivElement>(), usable = scenes.filter((item) => item.perpendicularBaselineMetres != null), by = new Map(usable.map((item) => [item.id, item])), paired = new Set(plan.pairs.flatMap((pair) => [pair.referenceId, pair.secondaryId]))
  if (usable.length < 2) return null
  const t = usable.map((item) => ms(day(item))), b = usable.map((item) => item.perpendicularBaselineMetres!), [t0, t1, b0, b1] = [Math.min(...t), Math.max(...t), Math.min(...b), Math.max(...b)]
  const X = (item: Scene) => 46 + (ms(day(item)) - t0) / (t1 - t0 || 1) * (width - 56), Y = (item: Scene) => 10 + (1 - (item.perpendicularBaselineMetres! - b0) / (b1 - b0 || 1)) * 108
  return <div ref={box} className="series pairs" style={{ height: 144 }}>{width > 0 && <svg width={width} height={144} role="img" aria-label={`날짜와 수직 기선, 간섭쌍 ${plan.pairs.length}개`}>
    <text x={38} y={14} textAnchor="end">{num(b1, 0)} m</text><text x={38} y={122} textAnchor="end">{num(b0, 0)} m</text>
    {plan.pairs.map((pair) => { const [a, z] = [by.get(pair.referenceId), by.get(pair.secondaryId)]; return a && z && <line key={`${pair.referenceId}:${pair.secondaryId}`} x1={X(a)} y1={Y(a)} x2={X(z)} y2={Y(z)} /> })}
    {usable.map((item) => <circle key={item.id} cx={X(item)} cy={Y(item)} r={4} className={cx('sample', !paired.has(item.id) && 'unused')} />)}
    <text x={46} y={139}>{new Date(t0).toISOString().slice(0, 10)}</text><text x={width} y={139} textAnchor="end">{new Date(t1).toISOString().slice(0, 10)}</text></svg>}</div>
}

import { Check as Tick, ChevronDown, Copy, Images, RotateCw, Search, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { asError, call, isAbort, type EngineError, type Params } from '../engine/client'
import type { CatalogQuery, CatalogResult, PairPlan } from '../engine/contract'
import { bytes, count, num } from '../engine/text'
import { startEngine, useApp } from '../state/app'
import { monthsBack } from '../state/choose'
import { dataset, useStudy, working } from '../state/study'
import { cx, useSize } from '../ui/env'
import { morph } from '../ui/morph'
import { Button, Card, Check, Fade, Field, Popover, Reveal, Said, Segmented, Trouble } from '../ui/kit'
import { Footprints, PlaceField, PlaceMap, usePlaces } from './Places'
import { dayOf, ms } from './plot'
import { Processing, ProcessState, type Kind } from './Processing'

type Scene = CatalogResult['scenes'][number]
const PRODUCTS: Record<CatalogQuery['product'], { name: string; satellite: string; holds: string; repeats: number; orbits: number }> = {
  sentinel1Slc: { name: 'Sentinel-1 SLC', satellite: 'Sentinel-1, C밴드', holds: '넓은 한 장', repeats: 12, orbits: 175 },
  sentinel1Burst: { name: 'Sentinel-1 버스트', satellite: 'Sentinel-1, C밴드', holds: 'SLC를 나눈 작은 조각', repeats: 12, orbits: 175 },
  nisarGunw: { name: 'NISAR 변위 (GUNW)', satellite: 'NISAR, L밴드', holds: '두 날 사이의 변위', repeats: 12, orbits: 173 },
  nisarSme2: { name: 'NISAR 토양수분 (SME2)', satellite: 'NISAR, L밴드', holds: '흙 속 물의 양', repeats: 12, orbits: 173 }
}
const PERIODS = [[3, '최근 3개월'], [6, '최근 6개월'], [12, '최근 1년'], [24, '최근 2년'], [36, '최근 3년'], [60, '최근 5년']] as const
const LIMITS = [50, 100, 250, 500, 1000, 2000], DAYS = [6, 12, 24, 36, 48, 60, 90, 180, 365], METRES = [50, 100, 150, 200, 300, 500, 1000]
const WAYS = { ascending: '상행', descending: '하행' }
const CHANNELS: Record<string, string> = { vv: 'VV', vh: 'VH', hh: 'HH', hv: 'HV', vV_VH: 'VV+VH', hH_HV: 'HH+HV' }
const REASONS: Record<string, string> = {
  duplicate: '중복', outsideDates: '기간 밖', outsideArea: '영역 밖', differentTrack: '다른 궤도', differentDirection: '다른 진행 방향', differentBeamMode: '다른 촬영 방식', differentBurst: '다른 버스트',
  polarizationMismatch: '다른 편파', missingBaseline: '기선 정보 없음', unsupportedProduct: '지원하지 않는 자료'
}
const day = (scene: Scene) => scene.acquired.slice(0, 10)
let kept: { query: CatalogQuery; own: string } | null = null
type Found = { kind: 'idle' } | { kind: 'busy' } | { kind: 'error'; error: EngineError; asked: string } | { kind: 'ready'; result: CatalogResult; query: CatalogQuery; base: Scene | null }

export function Catalog() {
  const [tab, setTab] = useState<'find' | 'process'>('find')
  const tabs = <Segmented label="할 일" value={tab} options={[{ value: 'find', label: '찾기' }, { value: 'process', label: '시계열 만들기' }]} onChange={(next) => morph(() => setTab(next))} />
  const [kind, setKind] = useState<Kind>('hyp3')
  return tab === 'find' ? <Find tabs={tabs} /> : <main className="pane catalog"><header className="name"><h1>위성자료</h1></header><ProcessState kind={kind} onKind={setKind} /><div className="side"><Processing tabs={tabs} kind={kind} onKind={setKind} /></div></main>
}

function Find({ tabs }: { tabs: React.ReactNode }) {
  const offline = useApp((state) => state.offline), engine = useApp((state) => state.engine.kind), { own, maps } = usePlaces(), today = dayOf(Date.now())
  const item = useStudy((state) => state.project && !state.example ? dataset() : null), span = item && item.dates.length > 1 ? `${item.dates[0]}/${item.dates.at(-1)}` : null
  const [query, setQuery] = useState<CatalogQuery>(() => kept ? { ...kept.query, area: kept.query.area === kept.own ? own || kept.own : kept.query.area } : { product: 'sentinel1Slc', area: own, start: monthsBack(today, 12), end: today, limit: 100, direction: null, relativeOrbit: null, polarization: null })
  const [typing, setTyping] = useState(false), [dating, setDating] = useState(false)
  const [found, setFound] = useState<Found>({ kind: 'idle' }), [chosen, setChosen] = useState<string | null>(null), [copied, setCopied] = useState<string | null>(null), abort = useRef<AbortController | null>(null)
  useEffect(() => { kept = { query, own } }, [query, own])
  useEffect(() => () => abort.current?.abort(), [])
  useEffect(() => { if (!copied) return; const timer = setTimeout(() => setCopied(null), 1600); return () => clearTimeout(timer) }, [copied])
  const patch = (next: Partial<CatalogQuery>) => setQuery({ ...query, ...next }), dated = (text: string) => /^\d{4}-\d\d-\d\d$/.test(text) && !Number.isNaN(ms(text))
  const blocked = !query.area.trim() ? '찾을 곳을 고르세요.' : !dated(query.start) || !dated(query.end) ? '날짜를 고르세요.' : query.start > query.end ? '시작일이 종료일보다 앞서야 합니다.' : engine !== 'ready' ? '계산 엔진을 연결하고 있습니다.' : null
  const search = async (base?: Scene) => {
    abort.current?.abort()
    const { signal } = abort.current = new AbortController(), sent = base && found.kind === 'ready' ? found.query : { ...query, area: query.area.trim() }
    morph(() => setFound({ kind: 'busy' }))
    try {
      const result = base ? await call('catalog.stack', { query: sent, reference: base }, { signal }) : await call('catalog.search', sent, { signal })
      morph(() => { setFound({ kind: 'ready', result, query: sent, base: base ?? null }); setChosen(base?.id ?? null) })
    } catch (error) { if (!isAbort(error)) morph(() => setFound({ kind: 'error', error: asError(error), asked: JSON.stringify(query) })) }
  }
  const online = async () => { await startEngine({ offline: false }); const now = useApp.getState(); if (!blocked && !now.offline && now.engine.kind === 'ready') void search() }
  const scenes = found.kind === 'ready' ? found.result.scenes : [], scene = scenes.find((item) => item.id === chosen) ?? null, excluded = found.kind === 'ready' ? found.result.excluded : []
  const changed = found.kind === 'ready' && JSON.stringify({ ...query, area: query.area.trim() }) !== JSON.stringify(found.query)
  const period = `${query.start}/${query.end}`, periods = PERIODS.map(([months, name]) => ({ name, value: `${monthsBack(today, months)}/${today}` })), orbits = [...new Set(scenes.flatMap((item) => item.relativeOrbit ?? []))].sort((a, b) => a - b)
  const about = PRODUCTS[query.product], enter = () => { if (!blocked && !offline) void search() }
  return <main className="pane catalog">
    <header className="name"><h1>위성자료</h1><Fade className="busy" role="status">{found.kind === 'busy' && <>검색 서버에서 찾고 있습니다<progress /></>}</Fade></header>
    <div className="found">
      {found.kind === 'error' && found.asked === JSON.stringify(query) ? <div className="middle"><Trouble error={found.error}><Button label="다시 검색하기" icon={<RotateCw size={16} />} onClick={() => void search()} /></Trouble></div>
        : found.kind !== 'ready' ? <><PlaceMap area={query.area} maps={maps} onPick={(area) => { setTyping(false); patch({ area }) }} /><p className="note">누르면 한 곳을, 끌면 영역을 고릅니다.</p></>
        : !scenes.length ? <div className="middle"><p>조건에 맞는 자료가 없습니다. 기간을 늘리거나 조건을 줄여 보세요.</p></div>
        : <><Footprints scenes={scenes} chosen={chosen} onChoose={setChosen} />
          <p>{found.base ? `${day(found.base)} 영상과 짝이 될 수 있는 영상 ${count(scenes.length)}개` : `${PRODUCTS[found.query.product].name} ${count(scenes.length)}개`}{found.result.limited && ', 더 있습니다. 조건을 좁히거나 최대 개수를 늘리세요.'}{changed && ' 조건을 바꾸기 전에 찾은 결과입니다.'}{excluded.length > 0 && <Popover label="뺀 자료" trigger={`뺀 자료 ${count(excluded.length)}개`}>{() => <dl className="facts">{[...new Set(excluded.map((item) => item.reason))].map((reason) => <div key={reason}><dt>{REASONS[reason]}</dt><dd>{count(excluded.filter((item) => item.reason === reason).length)}</dd></div>)}</dl>}</Popover>}</p>
          <Scenes scenes={scenes} chosen={chosen} onChoose={setChosen} stack={!!found.base} /></>}
    </div>
    <div className="side">
      <Card className="controls" label="조절">{tabs}
        <Field label="자료"><select value={query.product} onChange={(event) => { const product = event.target.value as CatalogQuery['product']; patch({ product, relativeOrbit: query.relativeOrbit && query.relativeOrbit <= PRODUCTS[product].orbits ? query.relativeOrbit : null }) }}>{Object.entries(PRODUCTS).map(([value, { name }]) => <option key={value} value={value}>{name}</option>)}</select></Field>
        <dl className="facts">{([['위성', about.satellite], ['담긴 것', about.holds], ['다시 찍는 간격', `${about.repeats}일`]] as const).map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
      </Card>
      <Card label="찾을 조건">
        <PlaceField area={query.area} maps={maps} typing={typing} onType={setTyping} onPick={(area) => patch({ area })} onMap={found.kind === 'ready' ? () => morph(() => setFound({ kind: 'idle' })) : null} onEnter={enter} />
        <Field label="기간"><select aria-label="기간" value={dating ? 'type' : periods.some(({ value }) => value === period) || period === span ? period : 'type'} onChange={({ target: { value } }) => { setDating(value === 'type'); if (value !== 'type') { const [start, end] = value.split('/') as [string, string]; patch({ start, end }) } }}>{periods.map(({ name, value }) => <option key={name} value={value}>{name}</option>)}{span && <option value={span}>지금 지도의 기간</option>}<option value="type">날짜로 정하기</option></select></Field>
        <Reveal>{(dating || !periods.some(({ value }) => value === period) && period !== span) && <div className="pair"><Field label="시작일"><input type="date" value={query.start} max={query.end || today} onChange={(event) => { setDating(true); patch({ start: event.target.value }) }} /></Field><Field label="종료일"><input type="date" value={query.end} min={query.start} max={today} onChange={(event) => { setDating(true); patch({ end: event.target.value }) }} /></Field></div>}</Reveal>
        <div className="lines"><Popover className="line" label="조건" trigger={<><span>조건</span><b>{[query.direction && WAYS[query.direction], query.relativeOrbit && `궤도 ${query.relativeOrbit}`, query.polarization && CHANNELS[query.polarization]].filter(Boolean).join(', ') || '없음'}</b></>}>{() => <>
          <Field label="진행 방향"><select value={query.direction ?? ''} onChange={(event) => patch({ direction: (event.target.value || null) as CatalogQuery['direction'] })}><option value="">모두</option><option value="ascending">상행</option><option value="descending">하행</option></select></Field>
          <Field label="상대 궤도"><select value={query.relativeOrbit ?? ''} onChange={(event) => patch({ relativeOrbit: Number(event.target.value) || null })}><option value="">모두</option>{orbits.length > 0 && <optgroup label="찾은 영상의 궤도">{orbits.map((orbit) => <option key={orbit}>{orbit}</option>)}</optgroup>}<optgroup label="모든 궤도">{Array.from({ length: about.orbits }, (_, index) => index + 1).filter((orbit) => !orbits.includes(orbit)).map((orbit) => <option key={orbit}>{orbit}</option>)}</optgroup></select></Field>
          <Field label="편파"><select value={query.polarization ?? ''} onChange={(event) => patch({ polarization: (event.target.value || null) as CatalogQuery['polarization'] })}><option value="">모두</option>{Object.entries(CHANNELS).map(([value, name]) => <option key={value} value={value}>{name}</option>)}</select></Field>
          <Field label="최대 개수"><select value={query.limit ?? 100} onChange={(event) => patch({ limit: Number(event.target.value) })}>{LIMITS.map((limit) => <option key={limit} value={limit}>{count(limit)}개</option>)}</select></Field></>}</Popover></div>
        {offline ? <><p className="note">검색하면 고른 조건만 미국 ASF 서버로 보냅니다.</p>
          <Button kind="primary" blocked={engine === 'starting' ? '계산 엔진을 연결하고 있습니다.' : working() ? '지금 하는 작업이 끝난 뒤에 켤 수 있습니다.' : null} onClick={() => void online()}>{blocked ? '온라인 검색 켜기' : '온라인으로 검색하기'}</Button></>
          : <div className="save">{found.kind === 'busy' ? <Button label="검색 취소" icon={<X size={16} />} onClick={() => { abort.current?.abort(); morph(() => setFound({ kind: 'idle' })) }} /> : <Button kind="primary" label="검색하기" icon={<Search size={16} />} blocked={blocked} onClick={() => void search()} />}</div>}
      </Card>
      {scene && <Card className="summary" label="고른 영상" shows={scene.id}><header><h2>{day(scene)}</h2></header><p className="path">{scene.sceneName}</p>
        <dl className="facts">{([['위성', scene.platform], ['진행 방향', scene.direction && WAYS[scene.direction]], ['촬영 방식', scene.beamMode], ['크기', scene.sizeBytes == null ? null : bytes(scene.sizeBytes)]] as const).map(([name, value]) => value && <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
        <div className="save"><Button label={copied === scene.id ? '영상 이름을 복사했습니다' : '영상 이름 복사'} icon={copied === scene.id ? <Tick size={16} /> : <Copy size={16} />} onClick={() => void navigator.clipboard.writeText(scene.sceneName).then(() => setCopied(scene.id))} />
          {found.kind === 'ready' && !found.base && found.query.product === 'sentinel1Slc' && <Button label="짝 찾기" icon={<Images size={16} />} onClick={() => void search(scene)} />}</div><Said>{copied === scene.id && ['영상 이름을 복사했습니다']}</Said></Card>}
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

function linked({ pairs, components, isolated, excluded }: PairPlan): string {
  const usable = components.flat().length, alone = isolated.length, groups = components.length - alone
  if (usable < 2) return usable ? '짝지을 수 있는 영상이 하나뿐입니다.' : '짝지을 수 있는 영상이 없습니다.'
  if (!pairs.length) return '이 조건에 맞는 쌍이 없습니다.'
  if (components.length === 1) return excluded.length ? '나머지 영상은 모두 이어집니다.' : '모든 영상이 이어집니다.'
  return groups > 1 ? `영상이 ${groups}묶음으로 끊겨 하나의 시계열로 만들 수 없습니다.${alone ? ` 짝이 없는 영상도 ${alone}개입니다.` : ''}` : `짝이 없는 영상이 ${alone}개라 하나의 시계열로 만들 수 없습니다.`
}
function Pairs({ scenes }: { scenes: Scene[] }) {
  const [channel, setChannel] = useState<'vv' | 'vh' | 'hh' | 'hv'>(() => scenes.filter((item) => item.polarization?.includes('HH')).length > scenes.length / 2 ? 'hh' : 'vv'), [days, setDays] = useState(24), [metres, setMetres] = useState(150), [overlap, setOverlap] = useState(true), [plan, setPlan] = useState<PairPlan | null>(null), [error, setError] = useState<EngineError | null>(null)
  useEffect(() => {
    const abort = new AbortController(), timer = setTimeout(() => call('catalog.plan', { scenes, criteria: { channel, maxDays: days, maxMetres: metres, requireOverlap: overlap } } as Params<'catalog.plan'>, { signal: abort.signal }).then((next) => { setPlan(next); setError(null) }, (reason) => { if (!isAbort(reason)) { setPlan(null); setError(asError(reason)) } }), 160)
    return () => { abort.abort(); clearTimeout(timer) }
  }, [scenes, channel, days, metres, overlap])
  return <><header><h2>간섭쌍</h2></header>
    <div className="pair"><Field label="최대 날짜 차이"><select value={days} onChange={(event) => setDays(Number(event.target.value))}>{DAYS.map((value) => <option key={value} value={value}>{value}일</option>)}</select></Field><Field label="최대 수직 기선"><select value={metres} onChange={(event) => setMetres(Number(event.target.value))}>{METRES.map((value) => <option key={value} value={value}>{count(value)} m</option>)}</select></Field></div>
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
    <text x={46} y={139}>{dayOf(t0)}</text><text x={width} y={139} textAnchor="end">{dayOf(t1)}</text></svg>}</div>
}

import type { JobRecord, PixelSeries, ReadingDetails, StudyPlan } from './contract'
import type { EngineError } from './client'

type Network = PixelSeries['network']
export type Measure = StudyPlan['period']['measure']
type Note = StudyPlan['notes'][number]

const formats = new Map<number, Intl.NumberFormat>()
export function num(value: number, digits = 1): string {
  if (value !== 0 && Math.abs(value) < 0.5 * 10 ** -digits) return value < 0 ? `> −${(10 ** -digits).toFixed(digits)}` : `<${(10 ** -digits).toFixed(digits)}`
  let format = formats.get(digits)
  if (!format) formats.set(digits, format = new Intl.NumberFormat('ko-KR', { minimumFractionDigits: digits, maximumFractionDigits: digits }))
  return format.format(value).replace('-', '−')
}
export const signed = (value: number, digits = 1) => { const text = num(value, digits); return value > 0 && !text.startsWith('<') ? `+${text}` : text }
export const count = (value: number) => value.toLocaleString('ko-KR')
export const unit = (value: string) => value === 'mm/year' ? 'mm/년' : value
export const place = (cell: { row: number; column: number }) => `${cell.row}행 ${cell.column}열`
export const day = (value: string | null | undefined) => value ?? '정보 없음'
export const fileName = (path: string) => path.split(/[\\/]/).pop() ?? path
export const bytes = (value: number) =>
  value < 1024 ? `${value} B` : value < 1024 ** 2 ? `${num(value / 1024)} KB` : value < 1024 ** 3 ? `${num(value / 1024 ** 2)} MB` : `${num(value / 1024 ** 3, 2)} GB`
const clock = new Intl.DateTimeFormat('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false })
export const time = (value: string) => clock.format(new Date(value))

export const MEASURES: Record<Measure, { name: string; short: string }> = {
  change: { name: '기간 이동거리', short: '기간 이동' },
  velocity: { name: '연평균 속도', short: '연평균 속도' },
  epoch: { name: '누적 이동거리', short: '누적 이동' }
}

type Ends = { less: string; more: string }
const COMPONENTS: Record<string, { name: string; short: string; positive: string; ends: Ends }> = {
  los: { name: '위성 방향', short: '위성 방향', positive: '위성 쪽', ends: { less: '침하 방향', more: '융기 방향' } },
  up: { name: '수직 방향', short: '수직', positive: '위쪽', ends: { less: '침하', more: '융기' } },
  east: { name: '동서 방향', short: '동서', positive: '동쪽', ends: { less: '서쪽', more: '동쪽' } }
}
export const component = (name: string) => COMPONENTS[name] ?? { name, short: name, positive: '+ 방향', ends: { less: '−', more: '+' } }
/** 색 막대의 양 끝과 가장 큰 값에 붙는 이름. 위성 방향의 값은 옆으로 움직여도 변하므로 침하라고 하지 않고 방향만 말한다. */
export const ends = (name: string): Ends => component(name).ends

export function direction(name: string, measure: Measure, value: number): string {
  if (value === 0) return { velocity: '속도가 0입니다', change: '시작일과 종료일의 값이 같습니다', epoch: '이동거리가 0입니다' }[measure]
  const toward = value > 0, side = toward ? '+' : '−', [now, moved] = name === 'los' ? (toward ? ['땅이 위성에 가까워지고', '땅이 위성에 가까워졌'] : ['땅이 위성에서 멀어지고', '땅이 위성에서 멀어졌'])
    : name === 'up' ? (toward ? ['땅이 솟아오르고', '땅이 솟아올랐'] : ['땅이 가라앉고', '땅이 가라앉았'])
    : name === 'east' ? (toward ? ['땅이 동쪽으로 움직이고', '땅이 동쪽으로 움직였'] : ['땅이 서쪽으로 움직이고', '땅이 서쪽으로 움직였'])
    : [`${side} 방향으로 움직이고`, `${side} 방향으로 움직였`]
  return measure === 'velocity' ? `${now} 있습니다` : `${moved}습니다`
}

export const NETWORKS: Record<Network, { name: string; usable: boolean }> = {
  connected: { name: '관측일 연결', usable: true },
  unknown: { name: '확인 불가', usable: true },
  missing: { name: '관측 없음', usable: false },
  disconnected: { name: '관측일 연결 끊김', usable: false },
  notApplicable: { name: '해당 없음', usable: true }
}
export const SUPPORT_ORDER = [
  'observed', 'maskExcluded', 'coherenceExcluded', 'networkMissing', 'networkDisconnected', 'referenceUnavailable', 'noObservation', 'insufficientObservations'
] as const
type Support = (typeof SUPPORT_ORDER)[number]
export const NETWORK_ORDER: Network[] = ['unknown', 'connected', 'missing', 'disconnected', 'notApplicable']

export const SUPPORTS: Record<Support, { name: string; detail: string }> = {
  observed: { name: '값 있음', detail: '고른 조건으로 계산한 값입니다.' },
  maskExcluded: { name: '마스크로 제외', detail: '마스크로 제외한 칸입니다.' },
  coherenceExcluded: { name: '긴밀도 부족', detail: '긴밀도가 기준보다 낮거나 없습니다.' },
  networkMissing: { name: '간섭쌍 없음', detail: '간섭쌍이 없습니다.' },
  networkDisconnected: { name: '관측일 연결 끊김', detail: '관측일이 이어지지 않아 계산할 수 없습니다.' },
  referenceUnavailable: { name: '기준값 없음', detail: '새 기준점이나 기준일에 관측이 없습니다.' },
  noObservation: { name: '관측 없음', detail: '고른 기간에 관측이 없습니다.' },
  insufficientObservations: { name: '관측일 부족', detail: '관측일이 부족합니다.' }
}

type Day = ReadingDetails['observations'][number]
const USES: Record<Day['role'], string> = { selected: '사용 불가', excluded: '제외', betweenEndpoints: '사용 안 함', outsidePeriod: '기간 밖' }
export const dayUse = ({ role, used }: Pick<Day, 'role' | 'used'>) => used ? '사용' : USES[role]
export function absence({ support, period, observations, availableCount }: Pick<ReadingDetails, 'support' | 'period' | 'observations' | 'availableCount'>): string {
  const gaps = observations.filter((day) => day.role === 'selected' && day.millimetres === null)
  if (!gaps.length || !['noObservation', 'insufficientObservations', 'referenceUnavailable'].includes(support)) return SUPPORTS[support].detail
  if (period.measure === 'velocity') return availableCount ? `관측일이 ${period.minimumSamples ?? 3}일 이상 필요합니다(현재 ${availableCount}일).` : SUPPORTS[support].detail
  const none = gaps.every((day) => day.support === 'referenceUnavailable') ? '기준점의 관측이' : '관측이'
  return period.measure === 'epoch' ? `${gaps[0]!.date}에 ${none} 없습니다.` : gaps.length > 1 ? `시작일과 종료일에 모두 ${none} 없습니다.` : `${gaps[0]!.date === observations.find((day) => day.role === 'selected')!.date ? '시작일' : '종료일'} ${gaps[0]!.date}에 ${none} 없습니다.`
}

export function missingReference(plan: Pick<StudyPlan, 'origin' | 'relativeTo'>): { title: string; detail: string } {
  const { sourcePoint, date } = plan.origin, point = !sourcePoint && !plan.relativeTo?.point, day = !date && !plan.relativeTo?.date
  if (point && day) return { title: '기준점과 기준일 정보 없음', detail: '다른 자료와 바로 비교할 수 없습니다.' }
  if (point) return { title: '기준점 정보 없음', detail: '다른 자료와 바로 비교할 수 없습니다.' }
  return { title: '기준일 정보 없음', detail: '누적 이동거리는 다른 자료와 바로 비교할 수 없습니다.' }
}

export const VELOCITY_ORDER = ['numeric', 'zero', 'noData', 'filtered'] as const
export const VELOCITY_STATES: Record<(typeof VELOCITY_ORDER)[number], { name: string; detail: string }> = {
  numeric: { name: '값 있음', detail: '원본 파일의 속도입니다.' },
  zero: { name: '0', detail: '원본의 값이 0입니다.' },
  noData: { name: '원본에 값 없음', detail: '원본 파일에 값이 없습니다.' },
  filtered: { name: '조건으로 제외', detail: '조건에 맞지 않아 제외했습니다.' }
}

export const NOTES: Record<Note, { title: string; detail: string; weight: 'caution' | 'info' }> = {
  noObservations: { title: '사용할 관측 없음', detail: '기간이나 기준점을 바꾸세요.', weight: 'caution' },
  lineOfSight: { title: '침하량과 다른 값', detail: '위성과 땅 사이의 거리 변화입니다.', weight: 'caution' },
  referenceUndeclared: { title: '기준 정보 없음', detail: '다른 자료와 바로 비교할 수 없습니다.', weight: 'caution' },
  relativeToPoint: { title: '기준점 변경', detail: '기준점이 움직였다면 모든 값이 달라집니다.', weight: 'caution' },
  referenceGaps: { title: '기준점에 관측 없는 날', detail: '그날은 계산에서 제외합니다.', weight: 'caution' },
  networkUnknown: { title: '관측일 연결 확인 불가 칸', detail: '이런 칸에도 값이 있을 수 있습니다.', weight: 'caution' },
  partialCoverage: { title: '값 없는 칸', detail: '움직이지 않았다는 뜻은 아닙니다.', weight: 'caution' },
  focusUnavailable: { title: '고른 칸에 값 없음', detail: '관측일이 부족하거나 이어지지 않습니다.', weight: 'caution' },
  twoSampleFit: { title: '관측일이 2일뿐인 칸', detail: '추세선 오차를 계산할 수 없습니다.', weight: 'caution' },
  noExtraFilter: { title: '조건으로 제외한 칸 없음', detail: '마스크와 긴밀도 조건이 없습니다.', weight: 'info' },
  fitResidual: { title: '속도는 추세선의 기울기', detail: '1년은 365.25일로 계산합니다.', weight: 'info' }
}

export const PROCESSES: Record<string, string> = {
  'study.run': '지도', 'study.compare': '현장 대조', 'analysis.map': '지도',
  'analysis.regions': '구역', 'analysis.plates': '침하판 위치', 'analysis.slope': '비탈면',
  'analysis.decompose': '방향별 이동거리', 'analysis.compare': '현장 대조', 'survey.compare': '현장 대조',
  'engine.hyp3.run': 'HyP3 시계열 처리', 'engine.gunw.run': 'NISAR 이동거리 처리', 'engine.sme2.run': 'NISAR 토양수분 처리'
}

const STAGES: Record<string, string> = {
  accepted: '순서를 기다리고 있습니다', running: '계산하고 있습니다', read: '원본을 확인하고 있습니다', fit: '관측값을 계산하고 있습니다', solve: '동서·수직 이동거리를 계산하고 있습니다',
  partition: '구역을 나누고 있습니다', coverage: '침하판 위치를 찾고 있습니다', profile: '날짜별 단면을 계산하고 있습니다', locate: '측점 위치를 맞추고 있습니다', match: '같은 날의 관측을 맞추고 있습니다',
  verify: '결과를 원본과 비교하고 있습니다', export: '결과 파일을 저장하고 있습니다', verifying: '저장한 파일을 확인하고 있습니다', cancelling: '작업을 멈추고 있습니다', interrupted: '지난번 작업이 중단되었습니다'
}
export const stage = (job: JobRecord) => STAGES[job.progress.stage] ?? '처리하고 있습니다'

type JobPhase = 'waiting' | 'running' | 'cancelling' | 'done' | 'caution' | 'cancelled' | 'interrupted' | 'failed'
export function phase(job: JobRecord, caution = false): JobPhase {
  switch (job.status) {
    case 'accepted': return job.cancellationRequested ? 'cancelling' : 'waiting'
    case 'running': return job.cancellationRequested ? 'cancelling' : 'running'
    case 'successful': return caution ? 'caution' : 'done'
    case 'dismissed': return 'cancelled'
    case 'failed': return job.error?.code === 'interrupted' ? 'interrupted' : 'failed'
  }
}
export const PHASES: Record<JobPhase, string> = {
  waiting: '순서를 기다리고 있습니다', running: '계산하고 있습니다', cancelling: '취소하고 있습니다', done: '완료', caution: '완료, 확인 필요',
  cancelled: '취소', interrupted: '중단', failed: '실패'
}
export const isActive = (job: JobRecord) => job.status === 'accepted' || job.status === 'running'

interface Explanation { title: string; action: string }
const ERRORS: Record<string, Explanation> = {
  not_found: { title: '파일이나 기록을 찾을 수 없습니다', action: '파일을 다시 고르세요.' },
  permission_denied: { title: '읽기 권한이 없습니다', action: '파일 권한과 사용 중인 프로그램을 확인하세요.' },
  io_error: { title: '파일을 읽거나 저장하지 못했습니다', action: '사용 중인 프로그램과 디스크 공간을 확인하세요.' },
  not_bundle: { title: 'ZIP 파일이 손상되었거나 바뀌었습니다', action: '이 앱에서 내보낸 ZIP 파일을 고르세요.' },
  map_cell_limit: { title: '한 번에 계산하기에는 너무 큽니다', action: '일부 영역만 다시 여세요.' },
  raster_memory_limit: { title: '한 번에 읽기에는 너무 큽니다', action: '일부 영역만 다시 여세요.' },
  not_drawn: { title: '이 내용을 표시하지 못했습니다', action: '저장한 지도와 계산 결과는 그대로 있습니다.' },
  not_a_map: { title: 'JSON 파일은 열 수 없습니다', action: 'HDF5나 GeoTIFF 파일을 고르세요.' },
  invalid_data: { title: '자료의 형식이나 내용이 맞지 않습니다', action: '다른 자료를 고르세요.' },
  raster_hdf5_decode: { title: 'HDF5 파일이 아니거나 손상됐습니다', action: '다른 파일을 고르세요.' },
  raster_mask_grid: { title: '마스크의 격자가 자료와 다릅니다', action: '격자가 같은 마스크를 고르세요.' },
  raster_coherence_grid: { title: '긴밀도 파일의 격자가 자료와 다릅니다', action: '격자가 같은 파일을 고르세요.' },
  raster_deviation_grid: { title: '속도와 표준편차의 격자가 서로 다릅니다', action: '다른 자료를 고르세요.' },
  raster_network_grid: { title: '간섭쌍 파일의 격자가 시계열과 다릅니다', action: '시계열과 같은 폴더의 간섭쌍 파일을 확인하세요.' },
  invalid_argument: { title: '이 조건으로는 실행할 수 없습니다', action: '조건을 바꾸세요.' },
  invalid_request: { title: '요청을 처리하지 못했습니다', action: '압축 파일을 다시 풀어 사용하세요.' },
  too_large: { title: '요청이 너무 큽니다', action: '고른 범위를 줄이세요.' },
  busy: { title: '순서를 기다리는 작업이 많습니다', action: '작업이 끝난 뒤 다시 시도하세요.' },
  workspace_busy: { title: '저장 폴더를 다른 프로그램이 사용하고 있습니다', action: '다른 SatSonar 창을 닫고 다시 연결하세요.' },
  revision_conflict: { title: '그사이 지도가 바뀌었습니다', action: '새로 불러와 다시 시도하세요.' },
  id_conflict: { title: '이미 사용한 작업 번호입니다', action: '다시 실행하세요.' },
  source_changed: { title: '원본 파일이 바뀌었습니다', action: '원본을 되돌리거나 새 자료로 여세요.' },
  file_changed: { title: '읽는 사이에 파일이 바뀌었습니다', action: '파일을 다시 읽으세요.' },
  source_unavailable: { title: '원본 파일을 읽을 수 없습니다', action: '원본의 위치와 권한을 확인하세요.' },
  engine_input_changed: { title: '입력 파일이 바뀌었습니다', action: '입력 파일을 다시 확인하세요.' },
  output_changed: { title: '저장한 결과 파일이 바뀌었습니다', action: '같은 조건으로 다시 계산하세요.' },
  result_unavailable: { title: '사용할 수 있는 결과가 없습니다', action: '작업이 끝났는지 확인하세요.' },
  plan_changed: { title: '그사이 조건이나 자료가 바뀌었습니다', action: '조건을 확인하고 다시 저장하세요.' },
  no_observations: { title: '계산할 관측이 없습니다', action: '기간이나 기준점을 바꾸세요.' },
  single_epoch: { title: '누적 이동거리는 대조할 수 없습니다', action: '기간 이동거리나 연평균 속도 지도를 고르세요.' },
  reference_unconfirmed: { title: '기준점이 같은지 확인되지 않았습니다', action: '현장 기록의 기준점을 확인하세요.' },
  journal_write_failed: { title: '작업 기록을 저장하지 못했습니다', action: '저장 공간과 권한을 확인하세요.' },
  interrupted: { title: '계산 중에 엔진이 멈췄습니다', action: '원본을 확인하고 다시 실행하세요.' },
  cancelled: { title: '취소했습니다', action: '저장된 결과가 없습니다.' },
  needs_map: { title: '현장 기록만으로는 열 수 없습니다', action: '대조할 지도를 먼저 여세요.' },
  offline: { title: '온라인 검색이 꺼져 있습니다', action: '온라인 검색을 켜세요.' },
  graphics_unavailable: { title: '이 PC에서는 지도를 그릴 수 없습니다', action: '그래픽 드라이버를 새로 설치하세요.' },
  map_too_large: { title: '지도가 커서 한 번에 그릴 수 없습니다', action: '일부 영역만 다시 여세요.' },
  terrain_no_overlap: { title: '이 지역의 높이가 없는 파일입니다', action: '이 지역의 높이 파일을 고르세요.' },
  terrain_unit_invalid: { title: '높이 파일이 아닙니다', action: '단위가 미터나 피트인 파일을 고르세요.' },
  terrain_unit_conflict: { title: '파일의 높이 단위와 다릅니다', action: '높이 파일을 다시 고르세요.' },
  terrain_crs_required: { title: '높이 파일에 좌표계 정보가 없습니다', action: '좌표계 정보가 있는 파일을 고르세요.' },
  aster_dem_invalid: { title: '높이가 아닌 관측 횟수 파일입니다', action: '이름이 _dem으로 끝나는 파일을 고르세요.' },
  engine_not_configured: { title: '처리 프로그램이 없습니다', action: '설정에서 Python을 연결하세요.' },
  engine_start_failed: { title: '처리 프로그램을 시작하지 못했습니다', action: '설정의 Python 경로를 확인하세요.' },
  timeout: { title: '제한 시간을 넘었습니다', action: '범위를 줄이거나 다시 시도하세요.' },
  engine_exit: { title: '계산 엔진이 멈췄습니다', action: '저장한 지도는 그대로 있습니다.' },
  engine_blocked: { title: '계산 엔진을 시작하지 못했습니다', action: '보안 프로그램이 차단했는지 확인하세요.' },
  engine_incompatible: { title: '앱과 계산 엔진의 버전이 다릅니다', action: '압축 파일을 다시 풀어 사용하세요.' },
  engine_lost: { title: '계산 엔진과 연결이 끊겼습니다', action: '저장한 지도는 그대로 있습니다.' },
  survey_coordinate_conflict: { title: '측점 위치가 서로 다릅니다', action: '좌표 파일과 좌표계를 확인하세요.' },
  catalog_network_error: { title: '검색 서버에 연결하지 못했습니다', action: '인터넷 연결을 확인하세요.' },
  catalog_timeout: { title: '검색 서버가 응답하지 않습니다', action: '잠시 뒤 다시 시도하세요.' },
  catalog_http_error: { title: '검색 서버가 요청을 거절했습니다', action: '조건을 줄이거나 잠시 뒤 다시 시도하세요.' },
  catalog_invalid_query: { title: '검색 조건이 올바르지 않습니다', action: '영역 형식, 날짜 순서, 궤도 번호를 확인하세요.' },
  catalog_invalid_response: { title: '검색 서버의 응답을 읽지 못했습니다', action: '잠시 뒤 다시 시도하세요.' },
  catalog_size_limit: { title: '검색 영역이나 결과가 너무 큽니다', action: '영역이나 기간을 줄이세요.' },
  map_csv_format: { title: '지도의 값을 CSV로 저장하지 못했습니다', action: '표시할 값이나 기간을 바꿔 저장하세요.' },
  copy_mismatch: { title: '복사한 파일이 원래 결과와 다릅니다', action: '저장 위치를 바꿔 다시 시도하세요.' }
}

const DETAILS: Array<[RegExp, string]> = [
  [/decompressed \S+ chunk exceeds/, 'HDF5 청크 크기를 줄여 저장한 파일이 필요합니다.'],
  [/limit exceeded for (acquisition dates|dates|interferogram|a single working pixel)/, '기간을 나눠 저장한 파일이 필요합니다.'],
  [/Missing HDF5 dataset: (\S+)\./, '파일에 timeseries나 velocity가 없습니다.'],
  [/Expected a numeric displacement time series/, '날짜별 이동거리 자료가 아닙니다.'],
  [/explicit EPSG code is required/, '좌표계(EPSG) 정보가 없습니다.'],
  [/Dataset .*requires an explicit displacement unit|Explicit displacement unit/, '이동거리 단위(mm, cm, m) 정보가 없습니다.'],
  [/Expected a MintPy velocity product/, '속도 지도(velocity) 파일이 아닙니다.'],
  [/No cell has enough usable observations/, '관측일이 충분한 칸이 없습니다.'],
  [/LOS requires explicit zero horizontal motion/, '입사각(0~90°)과 수평 이동 가정을 확인하세요.'],
  [/LOS geometries are singular/, '두 위성의 관측 방향이 너무 비슷합니다.'],
  [/Two different LOS sources/, '서로 다른 두 위성 방향 자료가 필요합니다.'],
  [/grids must already be aligned/, '두 자료의 격자가 다릅니다.'],
  [/Two or more common acquisitions/, '함께 관측한 날이 2일 이상 필요합니다.'],
  [/reference cell must be valid on every/, '모든 날에 값이 있는 기준점을 고르세요.'],
  [/reference must be inside the retained/, '기준점이 제외한 가장자리에 있습니다.'],
  [/Declare the survey sign|양수가 하강이면|^양수의 방향을/, '현장값의 + 방향을 확인하세요.'],
  [/Plate placement needs a projected CRS/, '미터 단위 좌표계의 자료가 필요합니다.'],
  [/Minimum samples must be/, '최소 관측일 수는 2일부터 전체 관측일까지입니다.'],
  [/Start must precede end/, '시작일이 종료일보다 앞서야 합니다.'],
  [/projection|outside the grid|inside the attached grid/i, '고른 위치가 자료 영역 밖입니다.'],
  [/^Mask values must be 0 or 1/, '마스크에는 0과 1만 있어야 합니다.'],
  [/^Coherence must lie in/, '긴밀도 파일에 0에서 1 사이를 벗어난 값이 있습니다.'],
  [/No complete interval fits/, '기간을 늘리거나 구간 단위를 줄이세요.'],
  [/do not bracket the chosen boundary/, '기간을 관측일 안으로 맞추세요.'],
  [/^시각이 없는 실제 날짜/, '날짜는 2024-01-31처럼 적어야 합니다.'],
  [/^ground_mm은/, 'ground_mm 열의 단위와 값을 확인하세요.'],
  [/^자료에 기록된 궤도/, '두 자료의 궤도 방향을 확인하세요.'],
  [/^일관성 자료의 격자/, '긴밀도 파일의 격자가 다릅니다.'],
  [/^관측망 자료의 격자/, '간섭쌍 파일의 격자가 다릅니다.'],
  [/^기간 변위나 연간 속도/, '기간 이동거리나 연평균 속도를 고르세요.']
]

/** 엔진의 말은 첫 문장만 옮긴다. 뒤에 문장이 아니라 이름이나 값이 오면 어디인지 알 수 있게 남긴다. */
function brief(message: string): string {
  const [first = '', ...rest] = message.split(/(?<=[다요]\.)\s+/), tail = rest.join(' ').trim()
  return tail && !/[다요]\.$/.test(tail) ? `${first} ${tail}` : first
}

interface ErrorText { title: string; action: string; detail: string; code: string }
export function explain(error: Pick<EngineError, 'code' | 'message'>): ErrorText {
  const base = ERRORS[error.code]
    ?? (error.code.startsWith('survey_') ? { title: '현장 기록을 읽지 못했습니다', action: '파일을 고친 뒤 다시 고르세요.' }
      : error.code.startsWith('engine_') ? { title: '처리 프로그램에서 오류가 났습니다', action: '입력과 설치 상태를 확인하세요.' }
      : error.code.startsWith('catalog_') ? { title: '위성자료를 조회하지 못했습니다', action: '조건을 확인하고 다시 시도하세요.' }
      : { title: '처리하지 못했습니다', action: '다시 시도하세요.' })
  const known = DETAILS.find(([pattern]) => pattern.test(error.message))?.[1]
  // 한국어 폴더 이름이 든 경로 때문에 영어 설명을 한국어로 여기지 않는다.
  const message = error.message.replace(/[A-Za-z]:\\(?:[^\\/:*?"<>|\r\n]+\\)*/g, ''), specific = !(error.code in ERRORS) || ['invalid_data', 'invalid_argument', 'too_large', 'catalog_invalid_query', 'plan_changed'].includes(error.code)
  const spoken = message.replace(/필수 열 (\S+?)[이가] 없습니다/, '이름이 $1인 열이 없습니다').replaceAll(' · ', ', ')
  return { ...base, code: error.code, detail: known ?? (specific && /[가-힣].*(다|요)(\. |\.?$)/m.test(message) ? brief(spoken) : '') }
}

const REMARKS: Array<[RegExp, string]> = [
  [/^LOS is positive toward the satellite\. It is not/, '위성에 가까워지면 + (침하량 아님)'],
  [/^LOS is positive toward the satellite\. Up equals/, '입사각으로 수직 환산'],
  [/^Relative displacement/, '기준점 대비 값 (현장 보정 없음)'],
  [/^Relative to the chosen reference/, '기준 대비 값 (보정 없음)'],
  [/^Some (selected )?cells have unverified/, '관측일 연결 확인 불가 칸 있음'],
  [/^No additional quality filter/, '조건으로 제외한 칸 없음'],
  [/^Fit RMSE is/, '추세선 오차 (측정 오차 아님)'],
  [/^Descriptive Moran/, 'Moran’s I: 이웃 칸끼리 비슷한 정도'],
  [/^Zero northward motion/, '남북 이동 없음'],
  [/^Zero east and north motion/, '동서·남북 이동 없음'],
  [/^Paired east and up/, '동서·수직 자료 사용, 남북 이동 없음'],
  [/^Constant look angles/, '모든 칸에 같은 관측각'],
  [/^Common reference cell/, '두 자료에 같은 기준점과 기준일'],
  [/^Orbit assignments are supplied/, '궤도 정보가 없으면 고른 방향 적용'],
  [/^Cumulative displacement minus/, '높이차는 A − B'],
  [/^Local WGS84/, '칸 중심 사이의 평면 거리'],
  [/^Initial height is specified/, '처음 높이는 계산값 (실측 아님)'],
  [/^Acquisition dates only/, '양 끝에 값이 있는 관측일만 계산'],
  [/^No strip has two usable/, '양 끝을 같은 날 관측한 단면 없음'],
  [/^Original grid/, '원본의 격자와 측정 방향'],
  [/^Elapsed days/, '1년은 365.25일'],
  [/^See study\.json/, '사용한 자료와 조건은 study.json에 저장']
]
export const remark = (text: string) => REMARKS.find(([pattern]) => pattern.test(text))?.[1] ?? text

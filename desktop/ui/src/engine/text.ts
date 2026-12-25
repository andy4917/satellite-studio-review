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
export const day = (value: string | null | undefined) => value ?? '적혀 있지 않음'
export const fileName = (path: string) => path.split(/[\\/]/).pop() ?? path
export const bytes = (value: number) =>
  value < 1024 ? `${value} B` : value < 1024 ** 2 ? `${num(value / 1024)} KB` : value < 1024 ** 3 ? `${num(value / 1024 ** 2)} MB` : `${num(value / 1024 ** 3, 2)} GB`
const clock = new Intl.DateTimeFormat('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false })
export const time = (value: string) => clock.format(new Date(value))

export const MEASURES: Record<Measure, { name: string; short: string }> = {
  change: { name: '기간 변화', short: '변화' },
  velocity: { name: '연간 속도', short: '속도' },
  epoch: { name: '관측일 변위', short: '변위' }
}

const COMPONENTS: Record<string, { name: string; short: string; positive: string; negative: string; less: string; more: string }> = {
  los: { name: '위성 방향', short: '위성 방향', positive: '위성 쪽', negative: '위성 반대쪽', less: '멀어짐', more: '가까워짐' },
  up: { name: '수직 방향', short: '수직', positive: '위', negative: '아래', less: '내려감', more: '올라감' },
  east: { name: '동서 방향', short: '동서', positive: '동쪽', negative: '서쪽', less: '서쪽', more: '동쪽' }
}
export const component = (name: string) => COMPONENTS[name] ?? { name, short: name, positive: '+', negative: '−', less: '−', more: '+' }

export function direction(name: string, measure: Measure, value: number): string {
  if (value === 0) return { velocity: '어느 한쪽으로 움직이고 있지 않습니다', change: '시작일과 종료일의 값이 같습니다', epoch: '쌓인 움직임이 0입니다' }[measure]
  const toward = value > 0, side = toward ? '+' : '−', [now, moved, stands] = name === 'los' ? (toward ? ['위성에 가까워지고', '위성에 가까워졌', '위성에 가까워져'] : ['위성에서 멀어지고', '위성에서 멀어졌', '위성에서 멀어져'])
    : name === 'up' ? (toward ? ['올라가고', '올라갔', '올라가'] : ['내려가고', '내려갔', '내려가'])
    : name === 'east' ? (toward ? ['동쪽으로 움직이고', '동쪽으로 움직였', '동쪽으로 움직여'] : ['서쪽으로 움직이고', '서쪽으로 움직였', '서쪽으로 움직여'])
    : [`${side} 쪽으로 움직이고`, `${side} 쪽으로 움직였`, `${side} 쪽으로 움직여`]
  return measure === 'velocity' ? `${now} 있습니다` : measure === 'change' ? `${moved}습니다` : `${stands} 있습니다`
}

export const NETWORKS: Record<Network, { name: string; detail: string; usable: boolean }> = {
  connected: { name: '모두 연결됨', detail: '관측한 날이 모두 서로 이어져 있습니다.', usable: true },
  unknown: { name: '연결 모름', detail: '관측한 날끼리 이어졌는지 알 수 없습니다. 값은 있을 수 있습니다.', usable: true },
  missing: { name: '관측 없음', detail: '이 칸에는 계산에 쓸 영상 짝(간섭쌍)이 없어 분석에서 뺐습니다.', usable: false },
  disconnected: { name: '관측망 끊김', detail: '관측한 날이 서로 이어지지 않아 분석에서 뺐습니다.', usable: false },
  notApplicable: { name: '해당 없음', detail: '두 자료를 나눠 만든 값이라 관측망을 따지지 않습니다.', usable: true }
}
export const SUPPORT_ORDER = [
  'observed', 'maskExcluded', 'coherenceExcluded', 'networkMissing', 'networkDisconnected', 'referenceUnavailable', 'noObservation', 'insufficientObservations'
] as const
type Support = (typeof SUPPORT_ORDER)[number]
export const NETWORK_ORDER: Network[] = ['unknown', 'connected', 'missing', 'disconnected', 'notApplicable']

export const SUPPORTS: Record<Support, { name: string; detail: string }> = {
  observed: { name: '값 있음', detail: '고른 조건으로 계산한 값입니다.' },
  maskExcluded: { name: '마스크로 뺌', detail: '자료를 열 때 고른 마스크 파일이 빼라고 한 칸입니다.' },
  coherenceExcluded: { name: '일관성 부족', detail: '위성 신호가 서로 얼마나 잘 맞는지 나타내는 일관성이 기준보다 낮거나 비어 있어 뺐습니다.' },
  networkMissing: { name: '간섭쌍 없음', detail: '이 칸에는 계산에 쓸 영상 짝(간섭쌍)이 없습니다.' },
  networkDisconnected: { name: '관측망 끊김', detail: '관측한 날이 서로 이어지지 않아 움직임을 비교할 수 없습니다.' },
  referenceUnavailable: { name: '기준값 없음', detail: '새로 고른 기준점이나 기준일에 관측이 없어 계산할 수 없습니다. 원래 기준으로는 값이 있습니다.' },
  noObservation: { name: '관측 없음', detail: '고른 기간에 쓸 수 있는 관측이 하나도 없습니다.' },
  insufficientObservations: { name: '관측 수 부족', detail: '관측은 있지만 계산하기에는 수가 모자랍니다.' }
}

type Day = ReadingDetails['observations'][number]
const USES: Record<Day['role'], string> = { selected: '못 씀', excluded: '뺌', betweenEndpoints: '사이 날', outsidePeriod: '기간 밖' }
export const dayUse = ({ role, used }: Pick<Day, 'role' | 'used'>) => used ? '씀' : USES[role]
export function absence({ support, period, observations, availableCount }: Pick<ReadingDetails, 'support' | 'period' | 'observations' | 'availableCount'>): string {
  const gaps = observations.filter((day) => day.role === 'selected' && day.millimetres === null)
  if (!gaps.length || !['noObservation', 'insufficientObservations', 'referenceUnavailable'].includes(support)) return SUPPORTS[support].detail
  if (period.measure === 'velocity') return availableCount ? `쓸 수 있는 관측이 ${availableCount}일입니다. ${period.minimumSamples ?? 3}일부터 계산할 수 있습니다.` : SUPPORTS[support].detail
  const none = gaps.every((day) => day.support === 'referenceUnavailable') ? '기준점의 관측이' : '관측이'
  return period.measure === 'epoch' ? `${gaps[0]!.date}에 ${none} 없습니다.` : gaps.length > 1 ? `시작일과 종료일에 모두 ${none} 없습니다.` : `${gaps[0]!.date === observations.find((day) => day.role === 'selected')!.date ? '시작일' : '종료일'} ${gaps[0]!.date}에 ${none} 없습니다.`
}

export function missingReference(plan: Pick<StudyPlan, 'origin' | 'relativeTo'>): { title: string; detail: string } {
  const { sourcePoint, date } = plan.origin, point = !sourcePoint && !plan.relativeTo?.point, day = !date && !plan.relativeTo?.date
  if (point && day) return { title: '원본에 기준점과 기준일이 적혀 있지 않습니다', detail: '무엇과 비교한 움직임인지 알 수 없습니다. 다른 자료와 비교하기 전에 확인하세요.' }
  if (point) return { title: '원본에 기준점이 적혀 있지 않습니다', detail: '어느 곳을 멈춰 있다고 보고 잰 값인지 알 수 없습니다. 다른 자료와 비교하기 전에 확인하세요.' }
  return { title: '원본에 기준일이 적혀 있지 않습니다', detail: `${sourcePoint ? '기준점은 적혀 있습니다. ' : ''}기간 변화와 연간 속도에는 영향이 없습니다. 관측일 변위를 다른 자료와 비교할 때만 확인하세요.` }
}

export const VELOCITY_ORDER = ['numeric', 'zero', 'noData', 'filtered'] as const
export const VELOCITY_STATES: Record<(typeof VELOCITY_ORDER)[number], { name: string; detail: string }> = {
  numeric: { name: '값 있음', detail: '원본 파일에 적힌 속도입니다.' },
  zero: { name: '값이 0', detail: '원본에 0으로 적혀 있습니다.' },
  noData: { name: '원본에 없음', detail: '원본 파일에 값이 적혀 있지 않습니다.' },
  filtered: { name: '조건으로 뺌', detail: '원본에는 값이 있지만, 조건에 맞지 않아 뺐습니다.' }
}

export const NOTES: Record<Note, { title: string; detail: string; weight: 'caution' | 'info' }> = {
  noObservations: { title: '쓸 수 있는 관측이 없습니다', detail: '기간이나 기준점을 바꿔 보세요.', weight: 'caution' },
  lineOfSight: { title: '땅이 가라앉은 양과는 다른 값입니다', detail: '위성과 땅 사이의 거리가 얼마나 변했는지 잰 값입니다. 이 값만으로는 땅이 얼마나 가라앉았는지 알 수 없습니다.', weight: 'caution' },
  referenceUndeclared: { title: '원본에 기준 정보가 빠져 있습니다', detail: '빠진 항목은 저장한 지도의 기준에서 확인하세요.', weight: 'caution' },
  relativeToPoint: { title: '기준점을 바꿨습니다', detail: '날마다 기준점이 움직인 만큼을 뺍니다. 기준점이 실제로 움직였다면 다른 칸의 값도 함께 달라집니다.', weight: 'caution' },
  referenceGaps: { title: '기준점에 관측이 없는 날이 있습니다', detail: '그날은 계산에서 뺍니다.', weight: 'caution' },
  networkUnknown: { title: '관측한 날이 서로 이어졌는지 모르는 칸이 있습니다', detail: '지도에서 볼 것을 관측망으로 바꾸면 어느 칸인지 보입니다.', weight: 'caution' },
  partialCoverage: { title: '값이 없는 칸이 있습니다', detail: '관측이 모자라거나 조건에 맞지 않아 뺀 곳입니다. 움직이지 않았다는 뜻은 아닙니다.', weight: 'caution' },
  focusUnavailable: { title: '고른 칸에 값이 없습니다', detail: '관측 수와 관측망을 확인하세요.', weight: 'caution' },
  twoSampleFit: { title: '관측 두 번으로만 계산한 칸이 있습니다', detail: '점 두 개를 이은 직선이라 얼마나 잘 맞는지 확인할 수 없습니다.', weight: 'caution' },
  noExtraFilter: { title: '조건으로 뺀 칸이 없습니다', detail: '마스크나 일관성 기준을 쓰지 않았습니다.', weight: 'info' },
  fitResidual: { title: '속도는 관측값에 맞춘 직선의 기울기입니다', detail: '실제로 지난 날수로 계산하고 1년은 365.25일로 봅니다. 관측값이 직선에서 벗어난 정도는 측정이 정확한 정도와 다릅니다.', weight: 'info' }
}

export const PROCESSES: Record<string, string> = {
  'study.run': '지도', 'study.compare': '현장 대조', 'analysis.map': '지도',
  'analysis.regions': '구역', 'analysis.plates': '침하판 자리', 'analysis.slope': '비탈면',
  'analysis.decompose': '방향 나누기', 'analysis.compare': '현장 대조', 'survey.compare': '현장 대조',
  'engine.hyp3.run': 'HyP3 시계열 처리', 'engine.gunw.run': 'NISAR 변위 처리', 'engine.sme2.run': 'NISAR 토양수분 처리'
}

const STAGES: Record<string, string> = {
  accepted: '순서를 기다리고 있습니다', running: '계산하고 있습니다', read: '원본을 확인하고 있습니다', fit: '관측값을 계산하고 있습니다', solve: '동서와 수직 움직임을 계산하고 있습니다',
  partition: '구역을 나누고 있습니다', coverage: '침하판 자리를 찾고 있습니다', profile: '날짜별 단면을 계산하고 있습니다', locate: '측점 위치를 맞추고 있습니다', match: '같은 날의 관측을 맞추고 있습니다',
  verify: '결과를 원본과 비교하고 있습니다', export: '결과 파일을 저장하고 있습니다', verifying: '저장한 파일을 확인하고 있습니다', cancelling: '작업을 멈추고 있습니다', interrupted: '지난번 작업이 중간에 멈췄습니다'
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
  waiting: '순서를 기다리고 있습니다', running: '계산하고 있습니다', cancelling: '취소하고 있습니다', done: '완료', caution: '완료, 확인할 점 있음',
  cancelled: '취소됨', interrupted: '중간에 멈춤', failed: '실패'
}
export const isActive = (job: JobRecord) => job.status === 'accepted' || job.status === 'running'

interface Explanation { title: string; action: string }
const ERRORS: Record<string, Explanation> = {
  not_found: { title: '파일이나 기록을 찾을 수 없습니다', action: '파일을 옮기지 않았는지 확인하고 다시 고르세요.' },
  permission_denied: { title: '읽기 권한이 없습니다', action: '파일 권한을 확인하거나, 파일을 쓰고 있는 프로그램을 닫으세요.' },
  io_error: { title: '파일을 읽거나 쓰지 못했습니다', action: '다른 프로그램이 쓰고 있는지, 디스크 공간이 남았는지 확인하세요.' },
  not_bundle: { title: 'ZIP 파일의 내용이 처음 만들 때와 다릅니다', action: '옮기다가 손상됐거나, 이 앱에서 만든 ZIP이 아닙니다.' },
  map_cell_limit: { title: '한 번에 계산할 수 있는 크기를 넘었습니다', action: '영역을 정해 자료를 다시 여세요.' },
  raster_memory_limit: { title: '파일이 한 번에 읽을 수 있는 크기를 넘었습니다', action: '영역을 줄여 다시 여세요. 그래도 안 되면 파일을 만든 곳에서 한 덩어리(HDF5 청크)를 작게 하거나 기간을 나눠 다시 저장하세요.' },
  not_drawn: { title: '이 내용을 그리지 못했습니다', action: '저장한 지도와 계산 결과는 그대로 있습니다.' },
  not_a_map: { title: 'JSON 파일은 열 수 없습니다', action: '이전 Satellite Studio의 프로젝트라면, 그 프로젝트에서 만든 HDF5나 GeoTIFF 파일을 고르세요.' },
  invalid_data: { title: '자료의 형식이나 내용이 맞지 않습니다', action: '파일을 확인하거나 다른 자료를 고르세요.' },
  raster_hdf5_decode: { title: 'HDF5 파일이 아니거나 내용이 손상됐습니다', action: '파일을 확인하거나 다른 자료를 고르세요.' },
  raster_mask_grid: { title: '마스크의 격자가 자료와 다릅니다', action: '행과 열 수, 원점, 간격, 좌표계가 같은 마스크를 고르세요.' },
  raster_coherence_grid: { title: '일관성 파일의 격자가 자료와 다릅니다', action: '행과 열 수, 원점, 간격, 좌표계가 같은 파일을 고르세요.' },
  raster_deviation_grid: { title: '속도와 표준편차의 격자가 서로 다릅니다', action: '한 파일 안의 두 값이 맞지 않습니다. 파일을 만든 곳에 물어보거나 다른 자료를 고르세요.' },
  raster_network_grid: { title: '관측망 파일의 격자가 시계열과 다릅니다', action: '시계열과 같은 폴더의 numInvIfgram.h5와 inputs\\ifgramStack.h5가 이 시계열과 함께 만들어진 것인지 확인하세요.' },
  invalid_argument: { title: '이 조건으로는 실행할 수 없습니다', action: '조건을 바꾸세요.' },
  invalid_request: { title: '요청을 처리하지 못했습니다', action: '내려받은 압축 파일을 다시 풀고, 그 폴더의 파일만 함께 쓰세요.' },
  too_large: { title: '요청이 너무 큽니다', action: '고른 범위를 줄이세요.' },
  busy: { title: '순서를 기다리는 작업이 많습니다', action: '작업이 끝난 뒤 다시 시도하세요.' },
  workspace_busy: { title: '지도를 저장하는 폴더를 다른 프로그램이 쓰고 있습니다', action: '다른 SatSonar 창을 닫고 다시 연결하세요.' },
  revision_conflict: { title: '그사이 지도가 바뀌었습니다', action: '최신 내용을 다시 불러온 뒤 한 번 더 시도하세요.' },
  id_conflict: { title: '이미 쓴 작업 번호입니다', action: '다시 실행하면 새 번호로 시작합니다.' },
  source_changed: { title: '원본 파일이 처음 열었을 때와 다릅니다', action: '원본을 되돌리거나, 바뀐 파일을 새 자료로 여세요.' },
  file_changed: { title: '읽는 사이에 파일이 바뀌었습니다', action: '다시 읽으면 바뀐 내용으로 봅니다.' },
  source_unavailable: { title: '원본 파일을 읽을 수 없습니다', action: '원본이 있던 위치와 읽기 권한을 확인하세요.' },
  engine_input_changed: { title: '확인한 뒤에 입력 파일이 바뀌었습니다', action: '입력 파일을 다시 확인하세요.' },
  output_changed: { title: '결과 파일이 저장할 때와 다릅니다', action: '이 결과는 쓸 수 없습니다. 같은 조건으로 다시 계산하세요.' },
  result_unavailable: { title: '쓸 수 있는 결과가 없습니다', action: '작업이 끝났는지 확인하세요.' },
  plan_changed: { title: '그사이 조건이나 자료가 바뀌었습니다', action: '조건을 확인하고 다시 저장하세요.' },
  no_observations: { title: '계산할 관측이 없습니다', action: '기간이나 기준점을 바꿔 보세요.' },
  single_epoch: { title: '하루치 지도로는 대조할 수 없습니다', action: '기간 변화나 연간 속도 지도를 고르세요.' },
  reference_unconfirmed: { title: '기준점이 같은지 확인되지 않았습니다', action: '현장 기록도 같은 기준점으로 정리했는지 확인하고 표시하세요.' },
  journal_write_failed: { title: '작업 기록을 저장하지 못했습니다', action: '저장 공간과 권한을 확인한 뒤 새로 실행하세요. 폴더에 남은 파일은 결과가 아닙니다.' },
  interrupted: { title: '계산하다가 엔진이 멈췄습니다', action: '원본을 확인하고 다시 실행하세요.' },
  cancelled: { title: '취소했습니다', action: '저장된 결과가 없습니다.' },
  needs_map: { title: '현장 기록은 지도와 함께 씁니다', action: '대조할 지도를 연 다음 이 파일을 놓으세요.' },
  offline: { title: '온라인 검색이 꺼져 있습니다', action: '온라인 검색을 켜면 찾을 수 있습니다. 이 PC에 있는 자료는 그대로 쓸 수 있습니다.' },
  graphics_unavailable: { title: '이 PC에서는 지도를 그릴 수 없습니다', action: '그래픽 드라이버를 새로 설치하면 볼 수 있습니다. 값은 표로 볼 수 있습니다.' },
  map_too_large: { title: '지도가 커서 한 번에 그릴 수 없습니다', action: '일부 영역만 다시 여세요. 값은 표로 볼 수 있습니다.' },
  terrain_no_overlap: { title: '이 지도가 있는 곳의 높이가 없습니다', action: '이 지역이 들어 있는 높이 파일을 고르세요.' },
  terrain_unit_invalid: { title: '높이 파일이 아닙니다', action: '미터나 피트로 적힌 높이 파일을 고르세요.' },
  terrain_unit_conflict: { title: '파일에 적힌 단위와 다릅니다', action: '높이 파일을 다시 고르세요.' },
  terrain_crs_required: { title: '높이 파일에 좌표계가 없습니다', action: '좌표계가 적힌 높이 파일을 고르세요.' },
  aster_dem_invalid: { title: '높이가 아니라 관측 수가 든 파일입니다', action: '이름이 _dem으로 끝나는 파일을 고르세요.' },
  engine_not_configured: { title: '처리 프로그램이 없습니다', action: '설정에서 MintPy가 설치된 Python 실행 파일을 고르세요.' },
  engine_start_failed: { title: '처리 프로그램을 시작하지 못했습니다', action: '설정한 실행 파일과 설치 상태를 확인하세요.' },
  timeout: { title: '정한 시간을 넘겼습니다', action: '범위를 줄이거나 다시 시도하세요.' },
  engine_exit: { title: '계산 엔진이 멈췄습니다', action: '다시 연결하면 저장된 지도를 불러옵니다.' },
  engine_blocked: { title: '계산 엔진을 시작하지 못했습니다', action: '백신이나 보안 설정이 막았는지 확인한 뒤 다시 연결하세요.' },
  engine_incompatible: { title: '앱과 계산 엔진의 버전이 다릅니다', action: '내려받은 압축 파일을 다시 풀고, 그 폴더의 파일만 함께 쓰세요.' },
  engine_lost: { title: '계산 엔진과 연결이 끊겼습니다', action: '다시 연결하면 저장된 지도를 불러옵니다.' },
  survey_coordinate_conflict: { title: '측점 위치가 서로 다릅니다', action: '원본 행·열, 좌표계, 좌표 파일을 고친 뒤 다시 불러오세요.' },
  catalog_network_error: { title: '검색 서버에 연결하지 못했습니다', action: '인터넷 연결을 확인하고 다시 시도하세요. 입력한 조건은 그대로 있습니다.' },
  catalog_timeout: { title: '검색 서버가 응답하지 않습니다', action: '잠시 뒤 다시 시도하세요. 입력한 조건은 그대로 있습니다.' },
  catalog_http_error: { title: '검색 서버가 요청을 거절했습니다', action: '조건을 줄이거나 잠시 뒤 다시 시도하세요.' },
  catalog_invalid_query: { title: '검색 조건이 올바르지 않습니다', action: '영역 형식, 날짜 순서, 궤도 번호를 확인하세요.' },
  catalog_invalid_response: { title: '검색 서버의 응답을 읽지 못했습니다', action: '잠시 뒤 다시 시도하세요.' },
  catalog_size_limit: { title: '검색 영역이나 결과가 너무 큽니다', action: '영역의 모양을 단순하게 하거나 기간을 줄이세요.' },
  map_csv_format: { title: '지도의 값을 표 파일로 저장하지 못했습니다', action: '지도는 저장되지 않았습니다. 볼 것이나 기간을 바꿔 다시 저장하세요.' },
  copy_mismatch: { title: '복사한 파일이 원래 결과와 다릅니다', action: '저장하지 않았습니다. 저장 위치를 바꿔 다시 시도하세요.' }
}

const DETAILS: Array<[RegExp, string]> = [
  [/decompressed \S+ chunk exceeds/, '한 덩어리(HDF5 청크)가 너무 크게 저장돼 있어 영역을 줄여도 읽을 수 없습니다. 파일을 만든 곳에서 청크를 작게 해 다시 저장하세요.'],
  [/limit exceeded for (acquisition dates|dates|interferogram|a single working pixel)/, '관측일이나 간섭쌍이 너무 많아 영역을 줄여도 읽을 수 없습니다. 기간을 나눈 파일을 쓰세요.'],
  [/Missing HDF5 dataset: (\S+)\./, '파일 안에 필요한 자료가 없습니다. 시계열이라면 timeseries, 속도라면 velocity가 있어야 합니다.'],
  [/Expected a numeric displacement time series/, '날짜별 변위 자료가 아닙니다. 속도 지도 한 장이라면 자료 열기에서 바로 볼 수 있습니다.'],
  [/explicit EPSG code is required/, '좌표계(EPSG) 정보가 없습니다.'],
  [/Dataset .*requires an explicit displacement unit|Explicit displacement unit/, '변위 단위(mm, cm, m)가 적혀 있지 않습니다.'],
  [/Expected a MintPy velocity product/, '속도 지도(velocity) 파일이 아닙니다.'],
  [/No cell has enough usable observations/, '필요한 관측 수를 채운 칸이 없습니다.'],
  [/LOS requires explicit zero horizontal motion/, '위성 방향 자료를 쓰려면 입사각(0°와 90° 사이)을 적고, 땅이 옆으로 움직이지 않았는지 확인해야 합니다.'],
  [/LOS geometries are singular/, '두 위성이 본 방향이 너무 비슷해 동서와 수직을 나눌 수 없습니다.'],
  [/Two different LOS sources/, '서로 다른 두 위성 방향 자료가 필요합니다.'],
  [/grids must already be aligned/, '두 자료의 격자가 다릅니다. 같은 격자의 자료가 필요합니다.'],
  [/Two or more common acquisitions/, '두 자료를 함께 관측한 날이 이틀 이상 있어야 합니다.'],
  [/reference cell must be valid on every/, '두 자료를 함께 관측한 날 가운데 기준 칸의 값이 없는 날이 있습니다. 다른 기준 칸을 고르세요.'],
  [/reference must be inside the retained/, '기준 칸이 가장자리에서 뺀 부분에 있습니다. 안쪽 칸을 고르거나 뺄 폭을 줄이세요.'],
  [/Declare the survey sign/, '현장값의 + 방향이 파일 내용과 다르거나 정해지지 않았습니다.'],
  [/Plate placement needs a projected CRS/, '침하판 자리를 찾으려면 좌표계의 단위가 미터여야 합니다.'],
  [/Minimum samples must be/, '최소 관측 수는 2부터 계산에 넣은 관측일 수까지 적을 수 있습니다.'],
  [/Start must precede end/, '시작일이 종료일보다 앞서야 합니다.'],
  [/projection|outside the grid|inside the attached grid/i, '고른 위치가 자료 영역 밖입니다.'],
  [/^Mask values must be 0 or 1/, '마스크에는 0과 1만 있어야 합니다.'],
  [/^Coherence must lie in/, '일관성 파일에 0에서 1 사이를 벗어난 값이 있습니다.'],
  [/No complete interval fits/, '고른 기간에 온전히 들어가는 구간이 없습니다. 기간을 늘리거나 일부만 걸친 구간도 넣으세요.'],
  [/do not bracket the chosen boundary/, '구간이 바뀌는 날의 앞뒤에 관측이 없습니다. 기간을 관측일 안으로 맞추세요.']
]

interface ErrorText { title: string; action: string; detail: string; code: string }
export function explain(error: Pick<EngineError, 'code' | 'message'>): ErrorText {
  const base = ERRORS[error.code]
    ?? (error.code.startsWith('survey_') ? { title: '현장 기록을 읽지 못했습니다', action: '파일을 고친 뒤 다시 고르세요.' }
      : error.code.startsWith('engine_') ? { title: '처리 프로그램에서 오류가 났습니다', action: '입력과 설치 상태를 확인하세요.' }
      : error.code.startsWith('catalog_') ? { title: '위성자료를 조회하지 못했습니다', action: '조건을 확인하고 다시 시도하세요.' }
      : { title: '처리하지 못했습니다', action: '다시 시도하세요. 계속되면 앱을 닫았다가 다시 여세요.' })
  const known = DETAILS.find(([pattern]) => pattern.test(error.message))?.[1]
  // 한국어 폴더 이름이 든 경로 때문에 영어 설명을 한국어로 여기지 않는다.
  const message = error.message.replace(/[A-Za-z]:\\(?:[^\\/:*?"<>|\r\n]+\\)*/g, ''), specific = !(error.code in ERRORS) || ['invalid_data', 'invalid_argument', 'too_large', 'catalog_invalid_query', 'plan_changed'].includes(error.code)
  const spoken = message.replace(/필수 열 (\S+?)[이가] 없습니다/, '이름이 $1인 열이 없습니다').replaceAll(' · ', ', ')
  return { ...base, code: error.code, detail: known ?? (specific && /[가-힣].*(다|요)(\. |\.?$)/m.test(message) ? spoken : '') }
}

const REMARKS: Array<[RegExp, string]> = [
  [/^LOS is positive toward the satellite\. It is not/, '위성에 가까워지면 +인 값입니다. 땅이 가라앉은 양과는 다릅니다.'],
  [/^LOS is positive toward the satellite\. Up equals/, '위성 방향 값을 입사각의 코사인으로 나눠 수직 값으로 바꿨습니다.'],
  [/^Relative displacement/, '기준과 비교한 움직임입니다. 현장에서 잰 값으로 보정하지 않았습니다.'],
  [/^Relative to the chosen reference/, '고른 기준과 비교한 값입니다. 다른 자료로 보정하지 않았습니다.'],
  [/^Some (selected )?cells have unverified/, '관측한 날이 서로 이어졌는지 모르는 칸이 있습니다.'],
  [/^No additional quality filter/, '조건으로 뺀 칸이 없습니다.'],
  [/^Fit RMSE is/, '관측값이 직선에서 벗어난 정도(mm)는 측정이 정확한 정도와 다릅니다.'],
  [/^Descriptive Moran/, 'Moran’s I는 이웃 칸끼리 얼마나 비슷한지 나타냅니다. 우연인지, 원인이 무엇인지는 알 수 없습니다.'],
  [/^Zero northward motion/, '땅이 남북으로는 움직이지 않았다고 보았습니다.'],
  [/^Zero east and north motion/, '땅이 동서와 남북으로는 움직이지 않았다고 보았습니다.'],
  [/^Paired east and up/, '동서와 수직 자료를 함께 쓰고, 땅이 남북으로는 움직이지 않았다고 보았습니다.'],
  [/^Constant look angles/, '적어 준 관측각을 모든 칸에 똑같이 썼습니다.'],
  [/^Common reference cell/, '격자가 같은 두 자료에 같은 기준 칸과 기준일을 썼습니다. 빈 값을 채워 넣지 않았습니다.'],
  [/^Orbit assignments are supplied/, '자료에 궤도 방향이 없으면 직접 고른 상행과 하행을 따릅니다.'],
  [/^Cumulative displacement minus/, '기준일부터 쌓인 움직임입니다. 높이차는 A에서 B를 뺀 값입니다.'],
  [/^Local WGS84/, '칸 가운데의 위치를 그 지역에 맞는 평면 지도로 옮겨 거리를 구했습니다.'],
  [/^Initial height is specified/, '처음 높이는 적어 준 값이나 경사비로 정했습니다. 직접 잰 높이가 아닙니다.'],
  [/^Acquisition dates only/, '관측한 날만 계산합니다. 빠진 값을 채워 넣지 않으며, 양 끝의 값이 모두 있어야 합니다.'],
  [/^No strip has two usable/, '양 끝을 같은 날 관측한 단면이 없습니다.'],
  [/^Original grid/, '원본의 격자와 측정 방향을 그대로 썼습니다.'],
  [/^Elapsed days/, '1년을 365.25일로 계산했습니다.'],
  [/^See study\.json/, '쓴 자료와 조건은 study.json에 있습니다.']
]
export const remark = (text: string) => REMARKS.find(([pattern]) => pattern.test(text))?.[1] ?? text

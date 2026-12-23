# 화면 개발 인계 · SatSonar 로컬 API v1

## 사용자 목표와 작업 환경

위성 변위를 검토하는 사용자는 대상 지역과 분석 시기를 선택하고, 사용된 관측과 제외 사유를 확인한 다음 현장의 침하판 기록과 비교한다. 작업을 취소하거나 프로그램을 다시 시작해도 실제로 완료된 결과와 중단된 시도를 구별할 수 있어야 한다. Windows x64에서 한글·공백 경로를 사용하며 분석 중에도 같은 PC에서 다른 업무를 한다.

## 범위와 소유권

[UX 검토](WORKFLOWS.md)는 작업과 오류 복구를 다룬다. 현재 버전은 SatSonar 데스크톱과의 연동을 포함한다. 원본 기준은 `4b74bc7b164c6ac3f52a61a6ae21b0fe0b6ce9e3`이다.

| 구분 | 소유자와 범위 |
|---|---|
| backend-owned | Codex. `src`의 계산·자료처리·저장·Windows 엔진, 예제, 로컬 진단과 개발자 검토. |
| frontend-owned | Claude. `desktop/`의 UI, API 소비 코드와 클라이언트 상태, 화면 검증. |
| contract-owned | Codex 작성, Claude 읽기. `src/Studio.Host`의 요청 처리·스키마, 각 모듈의 공개 입출력 자료형, `contracts/`, 이 인계서 |
| shared-root | 이번 범위의 담당자는 Codex. 루트 문서, Git 속성, 솔루션, 공통 빌드 설정, 잠금 파일과 패키징. 양쪽 작업 시 별도 작업 트리와 변경 범위를 사용 |

계약 파일과 호스트는 계약 범주가 우선한다. 제품 화면의 기술 선택과 사용 방식은 프론트엔드 담당자가 결정한다. Codex는 같은 규격을 사용하는 실제 호스트와의 통합 및 최종 검증을 맡는다.

## 연결 규격

[전체 계약](../contracts/studio-v1.schema.json)은 JSON Schema 2020-12 문서다. 버전은 정수 1이며, 56개 요청, 대응하는 56개 성공 응답, 공통 오류 응답을 포함한다. 기존 v1의 44개 요청과 59개 자료형을 유지한다. 배포 ZIP의 SHA-256은 같은 이름의 `.sha256` 파일에 기록한다. 호스트의 `--schema` 출력과 검증 단계에서 대조한다. 각 메서드의 실제 등록은 `src/Studio.Host/Operations.cs`, 입출력 규칙은 `Protocol.cs`, 검증 가능한 오류 코드는 `src/Studio.Backend/Contracts.cs`에 있다.

~~~powershell
.\engine\SatSonar.Engine.exe --workspace "C:\SatSonar\QA" --offline
~~~

- 개발 빌드의 실행 파일은 `src/Studio.Host/bin/Release/net10.0/SatSonar.Engine.exe`다. 클라이언트는 표준 입력·출력·오류를 비동기로 연결하고, 표준 출력을 계속 비운다. 셸 해석이나 별도 공개 포트가 필요 없다.
- UTF-8 한 줄에 JSON 객체 하나를 보낸다. 응답 순서는 요청 순서와 달라질 수 있다. 활성 요청 사이에 중복되지 않는 `id`로 대응한다. 1~96자이며 공백과 제어문자는 허용하지 않는다. 요청당 상한은 8,388,608 UTF-16 코드 단위다. LF와 CRLF는 모두 줄 종료로 처리한다. 잘못 인코딩된 줄은 `invalid_request`, 초과된 줄은 `too_large`로 거부하고 다음 요청을 계속 받는다. 요청 전체를 읽지 못하면 오류의 `id`가 null일 수 있다. 수신 측은 더 큰 결과를 읽을 수 있어야 한다.
- `params`는 항상 객체다. 이름과 enum은 스키마의 대소문자를 그대로 쓴다. 추가 필드·중복 키를 거부한다. 날짜는 `YYYY-MM-DD`, 시각은 오프셋 포함이다. 경로는 로컬 절대 경로, 식별자는 0이 아닌 UUID를 사용한다.
- 일반 연결은 동시 요청 16개까지다. `--batch`는 요청을 순차 처리하고 EOF에서 해당 배치가 제출한 작업을 확인한다. 실패·취소 시 비정상 종료한다. 일반 연결의 각 요청은 `ok`, 각 작업은 `status`를 따로 확인한다.
- 별도 로그인은 없다. 파일 권한은 실행 사용자의 Windows 권한을 따른다. 저장소 하나에 동시에 한 호스트만 접근한다. 임의 외부 메시지를 로컬 API로 전달하지 않는다. `--offline`은 ASF 요청을 거부한다. 서버 인증 정보나 유료 제출 권한을 받는 메서드는 없다.
- 신뢰한 엔진의 경로는 호스트 시작 시에만 `--engine <python.exe>`로 전달한다. `system.describe.engineConfigured`는 경로 지정 여부이고 버전·의존성 검사는 `engine.probe`로 확인한다. 숨김 실행과 작업 객체 연결이 거부되면 보호 없이 다시 실행하지 않는다.

## 권장 작업 순서

동일한 호스트가 JSON Lines 요청과 명령줄을 처리한다. 클라이언트는 아래 API를 직접 사용한다. 장시간 작업을 호출할 때 상주 연결을 유지해야 상태와 취소를 응답과 별개로 받을 수 있다.

| 순서 | 요청 | 다음 단계로 전달할 정보 |
|---|---|---|
| 1 | `system.describe`, `system.limits` | 사용 가능 메서드, 오프라인·엔진 여부, 요청 길이, 지도·사면·다지점 표본 수, 시간 상한을 읽는다. |
| 2 | `project.create`, `dataset.attach` | 작업마다 새 UUID를 발급한다. 데이터 등록은 `expectedRevision`으로 이전 편집과 충돌하는지 확인한다. |
| 3 | `dataset.profiles` | `points`에 등록 영역 기준의 행·열 객체를 전달한다. 입력 지점 순서와 중복, 관측 날짜와 결측을 유지한다. |
| 4 | `study.plan` | `projectId`, `datasetId`, `period`와 선택한 `focus`, `relativeTo`로 실제 검토를 요청한다. 작업을 생성하지 않는다. 요청 본문과 응답의 `planId`를 함께 보존한다. |
| 5 | `study.run` | 새 `jobId`, 원래 요청 전체인 `draft`, 검토한 `planId`를 전달한다. `canRun=false`면 실행하지 않는다. 접수 이후에는 `job.wait/status`로 확인한다. |
| 6 | `study.review` | `projectId`, `jobId`, 현재 선택의 `selectedPlanId`를 전달한다. 생략하면 원래 선택을 조회한다. 과거 결과의 `plan.canRun`을 현재 `canExport`와 혼동하지 않는다. |
| 7 | `survey.inspect`, `study.compare` | 선택한 지도 `sourceJobId`와 `planId`, 새 `jobId`, `projectId`, 계측 자료·좌표 지문, 부호와 가정을 전달한다. `result.comparison`과 `study.basis`에서 관측과 기준을 함께 읽는다. |
| 8 | `study.export`, `study.verify` | `projectId`, 새 `jobId`, 지도 `sourceJobId`, `planId`로 ZIP을 요청한다. 성공 후 `job.results`에서 받은 절대 경로를 `study.verify`에 `path`로 보내 압축을 풀지 않고 검증한다. |

- `ready`는 자료와 설정을 적용할 수 있는 상태다. `needsReview`는 확인할 조건이 있는 상태이며 `notes`와 방향·관측 수를 함께 전달한다. `noObservations`에는 요약 최솟값이나 평균을 만들지 않는다. 유효한 칸이 있더라도 특정 관심 지점에서는 `focus.value=null`일 수 있다.
- `earlierSettings`, `sourceChanged`, `sourceUnavailable`에서는 현재 결과로 내보내지 않는다. 다른 선택이나 자료로 분석을 실행하려면 새 검토가 필요하다. `plan_changed`와 `no_observations`는 계산 작업 자체의 실패 사유가 될 수 있다.
- `relativeTo.point`는 등록한 창의 상대 행·열이다. `origin.sourcePoint`는 원본 행·열이다. 선택한 기준일이 없으면 원래 시간 기준을 사용한다. `focus.series`는 전체 관측 축이고 `includedDates`는 계산을 위해 선택한 날짜다. `change`는 양 끝을 사용하고 현장 대조는 그 기간의 공통 실측일을 사용한다.
- `survey_coordinate_conflict`는 내장 좌표·별도 좌표·원본 위치가 일치하지 않는 경우다. `reference_unconfirmed`은 새 공간 기준과 같은 기준을 확인하지 않은 경우다. `single_epoch`에서는 두 날짜 이상의 비교가 불가능하다. 가정이 확인되지 않은 상태에서 자동으로 `true`를 전송하지 않는다.
- `journal_write_failed`는 최종 저장이 차단됐음을 뜻한다. 원인을 해결하고 새 시도를 만든다. 파일이 폴더에 보이더라도 이 상태에서는 결과로 제공하지 않는다.

`check`는 별도 프로세스의 `study.review`에 저장한 작업을 보내 계획 번호와 공유 가능 여부를 확인한다. 빌드 시에는 호스트에서 생성한 전체 스키마를 배포 계약과 대조한다.

### 기존 속도 지도 읽기

`raster.velocity`는 `velocity` 2차원 배열을 읽는다. `path`와 선택한 원본 `row`·`column`을 보낸다. `maskPath`는 0/1 사용 여부이며 `coherencePath`에는 0에서 1 사이의 `coherenceThreshold`가 필요하다. 격자의 크기, 원점, 간격, 좌표계 및 좌표 단위가 서로 달라지면 중지한다. `grid.epsg=null`인 경우 원본 칸의 수치만 사용한다. 시간축을 추가하거나 좌표를 임의로 변환하지 않는다. 원본 속도와 선택 기간의 재계산값은 서로 구별한다. [연말에 시간축이 달라지는 예](REAL_DATA.md#제공된-속도와-다시-구한-속도가-다를-때)를 참고한다.

`numericCells`는 조건을 통과한 유한값의 개수이며 `zeroCells`를 포함한다. `noDataCells`와 `filteredCells`를 더하면 전체 칸 수가 된다. `sourceStdMillimetresPerYear`는 원본 `velocityStd`에 있는 값이다. 시계열을 처리해 얻는 잔차 `fitRmseMm`와 구별한다. 이 요청은 프로젝트를 수정하거나 분석 이력을 추가하지 않는다.

`raster.velocityWindows`는 위 속도 자료의 분포를 원본 격자에서 읽는다. 새로 계산한 변위 시계열이나 회귀 지도에 사용하지 않는다.

- `input`에는 `raster.velocity`를 호출한 같은 입력을, `sources`에는 그 응답의 `sources` 배열을 그대로 보낸다. 필터·문턱값·파일을 바꾸면 요약부터 다시 읽는다. 다른 원본을 읽었거나 같은 파일의 내용이 달라지면 `source_changed`를 반환한다.
- `windows`에는 `{row,column,height,width}`를 1~8개 전달한다. 창마다 65,536칸까지이며 0부터 세는 원본 행·열이다. 응답은 같은 순서의 배열이다. 각 항목의 `window`는 요청 영역과 같다.
- `values`는 mm/년 단위의 속도, `support`는 `numeric`, `noData`, `filtered` 중 하나다. 원본 결측이 필터보다 우선한다. 수치가 없는 칸은 null이며 0은 유효하다. `sourceStd`는 원본 표준편차(mm/년), `temporalCoherence`는 품질값이다. 해당 자료가 없으면 배열 자체가 null이다. 모든 배열은 행 우선이며 같은 위치끼리 대응한다.

## 기존 v1 직접 연결 예시

예제 파일을 사용할 때 아래 `path`는 압축을 푼 실제 경로로 바꾼다. 일반 연결에서 앞 요청에 의존하는 다음 요청은 앞의 성공 응답을 받은 뒤 전송한다. 명령줄에서 같은 자료를 사용하는 방법은 [오프라인 예제](../examples/README.md)에 있다.

~~~jsonl
{"version":1,"id":"q1","method":"system.describe","params":{}}
{"version":1,"id":"q2","method":"project.create","params":{"projectId":"2ca73115-a98b-4015-823d-4d9f2226fef2","name":"현장 A"}}
{"version":1,"id":"q3","method":"dataset.attach","params":{"projectId":"2ca73115-a98b-4015-823d-4d9f2226fef2","expectedRevision":1,"datasetId":"cd51e4f6-01d6-4f70-a58e-38c98d44fb38","input":{"path":"C:\\SatSonar\\examples\\network\\timeseries.h5"}}}
{"version":1,"id":"q4","method":"analysis.map","params":{"projectId":"2ca73115-a98b-4015-823d-4d9f2226fef2","datasetId":"cd51e4f6-01d6-4f70-a58e-38c98d44fb38","jobId":"2a7a2b93-537c-4212-9b52-8e944db61adc","period":{"measure":"velocity"}}}
{"version":1,"id":"q5","method":"job.wait","params":{"projectId":"2ca73115-a98b-4015-823d-4d9f2226fef2","jobId":"2a7a2b93-537c-4212-9b52-8e944db61adc"}}
{"version":1,"id":"q6","method":"job.results","params":{"projectId":"2ca73115-a98b-4015-823d-4d9f2226fef2","jobId":"2a7a2b93-537c-4212-9b52-8e944db61adc"}}
~~~

## 실제 업무별 요구

| 사용자가 확인할 내용 | 계약과 실행 근거 |
|---|---|
| 이전 작업과 저장된 파일 | `project.list/create/open`, `legacy.inspect`로 V11 목록만 판독한다. 이전 프로젝트를 덮어쓰지 않는다. `Workspace.cs`, `Datasets.cs` |
| 위성 검색과 간섭쌍 | `catalog.search/stack/plan`으로 조회 범위와 잘린 결과, 채널, 관측 방향, 시간·수직 기선 한계, 제외 사유와 분리된 관측망을 확인한다. `Studio.Catalog/PairPlanner.cs` |
| 원자료 처리 | `engine.hyp3.inspect` 또는 `engine.nisar.inspect`의 지문으로 `engine.hyp3.run`, `engine.gunw.run`, `engine.sme2.run`을 요청한다. GUNW는 `engine.dem.inspect`의 SHA-256과 실제 타원체고 확인도 필요하다. HyP3는 재현이 필요하면 `referencePixel`, `referenceDate`를 명시한다. 자동 기준 선택은 실제 결과에서 확인한다. SME2의 수분값은 변위가 아니다. `EngineRuns.cs`, `Studio.MintPy` |
| 격자와 관측 | `raster.inspect`, `dataset.attach/verify/bounds/locate/sample`, `geotiff.inspect/window`. 등록하는 창은 원본 기준, 이후 표본과 미리보기 인덱스는 등록된 창 기준이다. 행·열은 0부터 시작하고 WGS84 입력 순서는 경도·위도다. `Datasets.cs`, `Studio.Gis/GridCoordinates.cs` |
| 기간과 품질 | `analysis.preview`는 65,536칸 이내 요청 영역을 읽는다. 유효값이 없으면 `summary=null`이며 칸별 제외 사유와 관측 수는 남는다. `analysis.map`은 내보내기에 최소 1개 유효값이 필요하다. 선택형 Moran’s I는 기술 통계다. `MapPreview.cs`, `Studio.Science/Displacement.cs` |
| 두 관측 방향 결합 | `analysis.decompose`에는 공통 격자·관측일·기준점과 북향 변위 0 가정이 필요하다. 결과 `east.h5`와 `up.h5`를 새 ID로 각각 등록한다. `Studio.Science/Decomposition.cs`, `Studio.Raster/DerivedSeries.cs` |
| 현장 대조 | `survey.inspect`에서 입력 부호·상태·지문을 검토한 뒤 `survey.compare`로 비교한다. 좌표 파일도 지문이 필요하다. CSV 행·열은 원본 기준이다. 직접 전달하는 `analysis.compare`의 지점은 등록 창 기준이다. 제외된 지점, 실측·보간·미표시 여부와 가정을 보존한다. `SurveyStudies.cs` |
| 구역과 배치 | `analysis.regions`에서 k를 생략하면 후보 점수만 받는다. 선택한 k로 새 작업을 만든 다음 그 ID를 `analysis.plates`에 연결한다. 지문과 m 단위 투영 좌표를 검증한다. 최소성·피복·탐색 시간 만료·개수의 상하한을 구분한다. `RegionalStudies.cs`, `PlateStudies.cs` |
| 사면 | `analysis.slope`는 두 점 또는 직사각형 범위와 방향 중 하나를 받는다. 최대 4,096셀, 날짜를 곱한 최대 표본 수는 32,768개다. LOS는 수직 가정과 입사각이 필요하다. 양 끝점의 관측이 부족하면 `metrics=null`이다. `SlopeStudies.cs`, `Studio.Slope` |
| 저장된 결과 | `job.results`로 실제 경로, 바이트 수와 SHA-256을 얻는다. `result.analysis/comparison/regions/plates/slope/engine`은 작업 유형별 상세 보고서다. `Jobs.cs`, `Operations.cs` |

표의 슬래시 표기는 같은 접두사를 갖는 여러 메서드를 줄여 쓴 것이다. 예를 들어 `job.list/status`는 `job.list`와 `job.status`다. 실제 문자열은 `system.describe.methods`를 따른다.

## 미리보기와 실행의 조건 일치

`analysis.previewBatch`는 창마다 같은 원본을 다시 여는 비용을 줄인다. `analysis.preview`의 `window` 대신 `windows`에 직사각형을 담고 같은 `projectId`, `datasetId`, `period`, 선택한 `relativeTo`를 보낸다. 한 번에 1~8개 창, 창마다 65,536칸까지 허용한다. 현재 한도는 `system.limits.previewWindows`와 `previewCells`에 있다. 성공하면 요청 순서대로 개별 미리보기와 동일한 응답 객체의 배열을 받는다. 창이 겹치거나 중복되어도 순서와 개수를 유지한다. 유효 관측이 없는 창도 원인이 있는 응답이다. 잘못된 범위가 섞였거나 처리 중 취소·원본 변경을 감지하면 묶음 전체가 실패하며 일부만 성공으로 반환하지 않는다. 요청 사이에 원본을 신뢰하는 캐시나 잠금을 남기지 않는다.

열 수 있는 자료와 계산할 수 있는 자료를 구별한다. `dataset.attach`는 형식과 격자, 자료형, 단위, 관측망과 원본 지문을 검사한다. 관측이 전혀 없거나 모든 칸이 품질 조건에서 제외된 영역도 열어서 `analysis.preview`로 원인을 확인할 수 있다. 이 경우 `study.plan`은 `status=noObservations`, `valid=0`, `summary=null`, `canRun=false`를 반환한다. 원인이 해소되기 전에는 실행·내보내기가 불가능하다. 0으로 관측된 값은 유효한 숫자다.

프로토콜 v1의 `analysis.preview`에 선택 입력 `relativeTo`가 추가됐다. `study.plan`과 같은 기간, 제외일, 최소 관측 수, 기준점·기준일을 전달해야 같은 값이 나온다. 생략하면 원본 기준이다. `relativeTo.point`는 등록 영역 안의 위치이며 미리보기 창 밖에 있어도 유효하다. 원본 셀의 시계열과 기준을 재설정한 시계열은 구분한다.

`isExample`은 배포된 합성 시계열과 원본 내용이 일치하는지 나타낸다. false만으로 실제 현장 자료라고 단정할 수 없다. `support`는 `values` 및 `samples`와 같은 행 우선 순서다. 여러 조건이 함께 적용되면 아래에서 처음 해당하는 원인을 반환한다.

| 값 | 의미 |
|---|---|
| `observed` | 선택한 조건에서 수치가 계산됐다. 실제 0 포함 |
| `maskExcluded`, `coherenceExcluded` | 마스크 또는 일관성 검사에서 제외됐다. 해당 품질값의 결측을 포함한다. |
| `networkMissing`, `networkDisconnected` | 관측망 자료에서 관측 없음 또는 연결 부족으로 판정했다. `network=unknown`은 단독으로 배제 사유가 아니다. |
| `referenceUnavailable` | 선택한 기준을 적용하기 전에는 계산할 수 있었으나 적용 후에는 계산하지 못했다. |
| `noObservation`, `insufficientObservations` | 선택 구간에서 활용할 수 있는 값이 전혀 없거나 계산에 필요한 관측 수에 미달한다. |

## 상태와 오류

상태는 `src/Studio.Backend/Jobs.cs`에 정의돼 있다. 작업마다 `projectId`와 `jobId`를 함께 보존한다.

| 관측 | 의미와 허용되는 후속 작업 |
|---|---|
| `accepted` | 접수 기록이 저장됐다. 계산 슬롯에서 기다리는 중이다. |
| `running` | 처리 중이다. `job.status`에서 진행 단계와 메시지를 읽는다. `percent=null`은 남은 비율을 계산할 수 없다는 뜻이다. |
| `cancellationRequested=true` | 중단 신호가 접수됐다. 최종 상태가 확정될 때까지 기다린다. |
| `successful` | 완료 기록이 있다. `job.results`가 현재 파일도 검증한 뒤에만 사용할 수 있다. |
| `dismissed` | 중단됐고 공개 산출물이 없다. 새 실행은 새 UUID를 사용한다. |
| `failed` | 검사·실행·정리·저장 오류가 발생했다. 이전 호스트 중단은 `interrupted`다. 실패 폴더의 잔여 파일을 결과로 간주하지 않는다. |
| `unreadableJobs`, `unreadable` | 일부 기록의 손상이나 접근 실패를 뜻한다. 읽을 수 있는 다른 작업은 유지한다. |

- `request.cancel`은 아직 진행 중인 요청이나 `job.wait` 대기만 중단한다. 계산을 멈추려면 `job.dismiss`를 사용한다. 취소 요청 자체가 실패하면 상태를 다시 읽는다. 실행 중인 ID에 같은 입력을 재전송하면 기존 기록을 받는다. 다른 입력으로 재사용하면 `id_conflict`다.
- 오류는 `ok=false`와 `error.code/message/retryable/exitCode`로 반환한다. 구문 해석 실패 시 `id`와 `method`가 null일 수 있다. 작업 자체의 실패는 정상 응답 안의 `result.status`와 `result.error`에 들어간다. 빈 목록은 성공한 조회다.
- `busy`, `workspace_busy`, `revision_conflict`는 각각 처리량, 다른 호스트의 점유, 편집 버전 충돌이다. 마지막 경우에는 최신 프로젝트를 다시 연다. `permission_denied`와 `not_found`는 파일 접근과 경로를 확인한다.
- `source_changed`, `engine_input_changed`, `output_changed`는 지문 불일치다. 변경된 자료를 검사한 뒤 새 ID로 등록한다. `result_unavailable`은 게시되지 않은 결과다. `offline`, `engine_not_configured`, `engine_start_failed`는 연결 준비 상태를 뜻한다.
- `connected`는 관측일 연결 근거가 있고, `disconnected`와 `missing`은 분석에서 제외된다. `unknown`은 연결 미확인으로, 유한한 값이 남을 수 있다. `notApplicable`은 해당 LOS 관측망 평가 대상 밖이다. `0`은 유효한 수치일 수 있다. `Studio.Raster/ObservationNetwork.cs`가 판정한다.

## 인수 조건과 남은 범위

합성 자료로 새 프로젝트를 만들고 변위와 실제 결측을 구분하며, 저장·종료 후 같은 결과를 재검증할 수 있어야 한다. 현장 부호, 기준점, 보간 제외와 투영 가정이 보고서와 일치해야 한다. 취소·강제 종료·손상된 파일·오프라인 상태를 성공으로 표시하면 실패다.

[점검 방법](ENGINEERING.md#검증-방법)은 로컬 실행, 개발자 전용 확인과 실자료 대조를 구분한다. 실제 화면이 이 규격과 같은 상태·단위·오류를 전달하는지는 화면 구현 후 사용자 과업으로 확인한다.

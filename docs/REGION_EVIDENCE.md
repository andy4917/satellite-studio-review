# SKATER 구역 검증

내장 예제에서 2024년 1월 1일부터 2월 6일까지의 변화량을 상하좌우로 연결해 블록당 세 그룹으로 나누면 **8칸 중 5칸이 1칸, 3칸, 1칸의 세 그룹**에 속합니다. 두 단독 그룹의 형성 과정이 다릅니다.

## 내장 예제의 계산

행과 열은 0부터 셉니다. 시선 방향 변위의 양수는 위성을 향합니다. 아래 표는 해석을 위해 mm로 환산한 값이며 API의 이 예제 값은 m입니다. 추가 마스크와 시계열 일관성 필터는 선택하지 않았습니다.

| 행 | 열 | 변화량(mm) | 저장 라벨 | 판정 |
|---:|---:|---:|---:|---|
| 0 | 0 | 0 | 1001 | 원래부터 같은 블록의 유효한 4방향 이웃이 없어 고립됨 |
| 0 | 1 | — | 0 | 관측망의 마지막 날짜가 연결되지 않음 |
| 0 | 2 | — | 0 | 유효 간섭쌍 수가 0 |
| 0 | 3 | −30 | 1002 | 아래쪽 (1, 3)과 같은 그룹 |
| 1 | 0 | — | 0 | 간섭쌍 2개로 관측일 4개를 모두 연결할 수 없음 |
| 1 | 1 | −100 | 1003 | 이웃 (1, 2)과의 연결을 끊으면서 단독 그룹이 됨 |
| 1 | 2 | −50 | 1002 | 기록된 간섭쌍 수와 재구성 결과가 달라 연결 상태는 `unknown`. 양 끝 관측값이 있어 포함됨 |
| 1 | 3 | −30 | 1002 | 위쪽 (0, 3), 왼쪽 (1, 2)과 같은 그룹 |

빠진 3칸의 사유는 관측망입니다. (1, 1)에는 중간 두 날짜의 값이 없지만 이번 기간 변화량은 시작일과 종료일의 관측으로 계산됩니다. `minimumSamples=3`은 회귀 속도(`ols`)에 쓰이는 최소 관측일 수입니다. 그룹의 최소 크기는 1칸입니다.

4방향 연결에서 5칸은 처음부터 두 덩어리입니다. 3개 그룹을 만들기 위해 끊을 수 있는 연결은 세 개입니다. 각 경우의 그룹 평균에서 벗어난 변위의 제곱을 더하면 다음과 같습니다.

| 끊는 연결 | 남는 제곱오차합(mm²) |
|---|---:|
| (1, 1) ↔ (1, 2) | 266.666667 |
| (1, 2) ↔ (1, 3) | 1,250 |
| (0, 3) ↔ (1, 3) | 2,600 |

가장 작은 값은 첫 번째입니다. 그룹 1002의 평균은 −110/3 mm이고 전체 제곱오차합은 0.00026666666666666673 m²입니다. `k=3`은 이 실행에서 요청한 블록당 그룹 수입니다. 이 값이 최적의 그룹 수인지는 별도 판단이 필요합니다.

| 이웃 | 처음 연결된 덩어리 수 | 가능한 k | T(1) | T(2) | T(3) | T(4) | T(5) |
|---|---:|---|---:|---:|---:|---:|---:|
| 상하좌우 `rook` | 2 | 2~5 | 불가 | 3,275 | 266.666667 | 0 | 0 |
| 대각선 포함 `queen` | 1 | 1~5 | 5,480 | 3,275 | 266.666667 | 0 | 0 |

위 표의 T(k) 단위는 mm²입니다. 대각선을 허용하면 (0, 0)에서 (1, 1)로 연결할 수 있습니다. 8방향의 `k=3`에서도 (0, 0)은 단독 그룹이지만 고립된 칸이라는 판정은 사라집니다.

## V11과 현재 계산 범위

V11의 `satellite_studio_v4/analysis/landfill_design.py`에 있는 `skater_sweep`, `calendar_series.py`의 `windows`와 `Series.evaluate`, `plates.py`의 별도 연도별 계산을 대조했습니다. 현재 기본값은 [SkaterOptions](../src/Studio.Regions/RegionContracts.cs), 구간 계산은 [CalendarFeatures](../src/Studio.Regions/CalendarFeatures.cs), 그룹 탐색은 [Skater](../src/Studio.Regions/Skater.cs)와 [SkaterForest](../src/Studio.Regions/SkaterForest.cs)에 있습니다.

| 항목 | V11 일반 탐색 | 현재 `analysis.regions` |
|---|---|---|
| 검색 범위 | 기본 상한 7, 입력 범위 1~50. 블록별 연결 성분 수가 하한이며 유효 칸 수가 상한을 제한 | 동일. `scores`는 모든 블록에 공통인 k의 결과, `ranges`는 블록별 범위. 공통 범위가 비어도 블록별로 가능한 `kByBlock`을 지정할 수 있음 |
| 이웃 | 기본 4방향, 선택 8방향. 같은 양수 블록만 연결 | 동일. 0은 제외, 경계선은 통과하지 않음 |
| 계산 | 유클리드 거리로 크루스컬 최소 신장 숲을 만들고 제곱오차합을 가장 크게 줄이는 연결부터 제거 | 동일. 거리 0인 연결도 포함하고, 동점이면 앞 그룹과 작은 행 우선 인덱스 쌍을 우선함. 수치 오차를 줄이기 위해 기준값을 빼고 합산 |
| 유효성 | 연결망과 분할용 값이 모두 유한해야 함. 단독 그룹 허용 | 동일한 유효성 조건에 등록 자료의 품질·관측망 판정을 반영. 연결 상태가 미확인인 칸은 상태를 남기고 사용 가능 |
| 기간 | 일반 함수는 준비된 연결망 배열과 선택적 분할 배열을 받음. 분할 배열을 생략하면 연결망 값을 함께 사용 | 시작일과 종료일 필수. 기본은 `annual`, 연결망·분할 모두 `cumulative`, 목적 구간 `all`, 부분 구간 허용. 이번 예제는 `total`과 양쪽 `change`를 명시 |
| 결과 보관 | 가능한 k의 라벨 격자를 각각 유지 | 탐색 점수와 선택한 분할의 라벨 격자 한 장을 저장. 다른 분할의 지도가 필요하면 새 작업 ID로 해당 k를 선택 |

기간 변화량은 각 구간의 시작과 끝, 누적량은 선택 기간의 시작과 각 구간 끝을 사용합니다. `maxGapDays=0`이면 보간을 위한 인접 관측일 간격에 별도 상한을 두지 않습니다. 관측 범위 밖으로 외삽하거나 결측값을 건너뛰지 않습니다. 연도·월의 부분 구간은 변화량과 누적량에서만 허용합니다. `objective=last`이면 연결망에는 모든 구간을 쓰고 분할 오차에는 마지막 구간만 씁니다.

V11의 `cumulative_features`는 별도 지정이 없으면 2019~2025년 각 해의 마지막 실제 관측을 고릅니다. 현재 `period=observed`, `network=stored`는 요청 기간 안에서 각 해의 마지막 실제 관측을 사용하며 종료일이 1월 1일이면 그 날을 새 연도의 관측에서 제외합니다. 이때 분할량이 `change`이면 두 번째 구간부터 직전 관측 구간의 종료일을 시작으로 삼습니다.

V11의 별도 `plates.skater_regions`는 4방향 연결과 마지막 달력 연도의 1월 1일 간 변화량을 분할 기준으로 사용합니다. `feature_indices`를 생략하면 입력 관측 전체가 연결망 특성입니다. 별도 `merge_regions`의 후처리에는 기본 0.025 m 임계값이 있습니다. 현재 과학 라이브러리의 `AnnualSweep`는 연말 특성과 마지막 해의 달력 변화량을 지원합니다. 일반 `analysis.regions` 호출은 이 별도 연도별 절차나 후처리를 자동 실행하지 않습니다.

이 예제의 두 인접 조건에서 가능한 9개 k에 대해 V11 일반 탐색과 저장 라벨 및 T(k)를 대조했습니다. 이 확인 범위에는 다른 자료의 부동소수점 근접 동점이나 전역 최적 분할 보장이 포함되지 않습니다.

## 저장 결과 확인

`result.regions`는 이전과 같은 보고서를 반환합니다. `result.regionEvidence`는 분할이 선택된 스키마 3 결과에서 지정한 창의 근거를 반환합니다. 요청에는 `projectId`, `jobId`, `window`를 넣습니다. `index`는 0부터 시작하는 선택 구간 번호로 생략하면 마지막 구간을 사용합니다.

- `total`은 전체 격자의 포함·제외 칸 수, 그룹 수, 단독 그룹 수, 최초 연결 성분 수, 블록별 k와 허용 범위, 저장 오차를 제공합니다. 블록별 재정의가 있으면 `total.k`는 기본 선택이고 `total.blocks[].k`는 실제 선택입니다.
- `cells`는 요청 창의 행 우선 순서입니다. 행과 열은 등록 격자 기준이고 `sourceRow`, `sourceColumn`은 잘라내기 전 원본 기준입니다. `label = block × 1000 + 그룹 번호`이며 0은 제외입니다.
- `groups`에는 창에 보이는 그룹만 나옵니다. `members`의 각 값은 이번 `cells`의 인덱스입니다. `size`, `sse`, `networkMean`, `cutMean`은 저장된 전체 그룹 기준입니다. `interval`에서 해당 값의 구간과 단위를 확인합니다.
- `neighbours`는 같은 블록의 유효 이웃, `groupNeighbours`는 그중 같은 그룹의 이웃 수입니다. `isolated`는 전자가 0인 포함 칸이고 `singleton`은 전체 그룹 크기가 1인 칸입니다. 창 밖 이웃을 확인하기 위해 저장 라벨을 사방 한 칸씩 더 읽습니다.
- `windowIncluded`, `windowExcluded`, `windowIsolated`, `windowSingletons`는 현재 창의 수입니다. 요청당 최대 65,536칸을 조회합니다. 관측 시계열은 요청 영역과 기준점을 블록 단위로 읽습니다. 지문 검증을 위해 파일 전체의 바이트를 순차적으로 읽을 수 있습니다.
- `source=current`이면 등록 파일 지문과 관측 조건을 확인한 뒤 `networkValue`와 `cutValue`를 해당 구간에서 다시 계산합니다. `missingFeature`는 필수 구간 중 하나 이상이 결측인 경우여서 현재 보고 있는 구간만 정상일 수도 있습니다. 분할에 쓰지 않은 구간의 `cutValue`는 비워 둡니다.
- `source=changed` 또는 `unavailable`이면 저장 라벨과 당시 그룹 통계만 유지하고 현재 관측값과 연결 상태는 비웁니다. 관측 자료 없이 제외 원인을 재확인할 수 없는 칸은 `unverifiedExclusion`입니다. 저장한 보고서나 라벨 파일이 바뀌었으면 `output_changed`, 파일이 없으면 `not_found`, 작업 조건이 일치하지 않으면 `region_evidence_mismatch`로 중단합니다. 분할을 선택하지 않은 탐색은 `region_selection_required`, 이전 형식은 `region_evidence_schema`로 구별합니다.

## Windows에서 같은 예제 실행

빌드된 저장소 루트의 PowerShell에서 실행합니다. 각 실행은 새 임시 폴더에 결과를 남깁니다.

```powershell
$engine = (Resolve-Path 'src/Studio.Host/bin/Release/net10.0/SatSonar.Engine.exe').Path
$workspace = Join-Path $env:TEMP ("SatSonar-SKATER-" + [guid]::NewGuid().ToString('N'))
$project = [guid]::NewGuid()
$dataset = [guid]::NewGuid()
$key = @{ projectId = $project; jobId = [guid]::NewGuid() }
$options = @{ start = '2024-01-01'; end = '2024-02-06'; period = 'total'
    network = 'change'; cut = 'change'; adjacency = 'rook'; maxK = 7 }
$window = @{ row = 0; column = 0; height = 2; width = 4 }
$requests = @(
    @{ method = 'project.import'; params = @{ projectId = $project; datasetId = $dataset
        name = 'SKATER'; input = @{ path = (Resolve-Path 'examples/network/timeseries.h5').Path } } }
    @{ method = 'analysis.regions'; params = $key + @{ datasetId = $dataset; options = $options; k = 3 } }
    @{ method = 'job.wait'; params = $key }
    @{ method = 'result.regionEvidence'; params = $key + @{ window = $window } }
)
$lines = $requests | ForEach-Object {
    $_.version = 1
    $_.id = [guid]::NewGuid().ToString('N')
    ConvertTo-Json $_ -Depth 8 -Compress
}
$replies = $lines | & $engine --offline --batch --workspace $workspace
if ($LASTEXITCODE) { throw ($replies -join [Environment]::NewLine) }
$evidence = ($replies[-1] | ConvertFrom-Json).result
$evidence.total
$evidence.groups | ConvertTo-Json -Depth 4
$evidence.cells | Format-Table row,column,label,neighbours,isolated,singleton,support,networkValue
```

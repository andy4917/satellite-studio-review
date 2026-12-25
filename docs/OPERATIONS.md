# 지도를 해석하고 작업을 옮기는 법

Windows에서 압축을 푼 SatSonar 폴더 안에서 PowerShell을 여세요. 이 문서의 명령은 그 폴더를 기준으로 합니다. 화면에 아직 연결되지 않은 기능도 로컬 엔진에서 직접 사용할 수 있습니다. 아래에서 `<…>`는 실제 값으로 바꿉니다.

## 처음 보는 두 숫자

```powershell
$engine = '.\engine\SatSonar.Engine.exe'
& $engine explain-example ko
& $engine find SKATER ko
& $engine guide ko
```

내장 합성 예제에서 1행 2열의 관측은 0, +20, 0, −50 mm입니다. 행과 열은 0부터 셉니다. 36일 동안 양 끝의 차이는 −50 mm입니다. 네 점을 모두 사용해 직선을 맞추면 연간 환산값은 약 −517.44 mm/년, 잔차의 제곱평균제곱근은 약 17.54 mm입니다. 1년 동안 관측한 양으로 해석하면 안 됩니다. 부호는 위성 시선방향을 따르며, 이 사례에서 음수는 위성에서 멀어짐을 뜻합니다. 수직 침하인지는 이 자료만으로 판단할 수 없습니다.

0은 관측된 값입니다. 빈 칸의 원인은 관측 부족, 품질 기준, 관측망, 기준 관측 등으로 다릅니다. `analysis.reading`은 날짜별 관측과 사용 여부를 구분하고 `analysis.coverageChange`는 조건을 바꿨을 때 새로 들어오거나 빠진 칸을 구분합니다. 구역의 근거를 확인하려면 [구역 결과 검토](REGION_EVIDENCE.md)를 참고하세요.

명령의 마지막 인수에 `ko`, `en`, `ja`를 넣어 [한국어](Guide.ko.md), [영어](Guide.en.md), [일본어](Guide.ja.md) 안내를 볼 수 있습니다. `settings.language`는 작업공간의 안내 언어를 설정합니다. 데스크톱 화면 전체의 언어는 바뀌지 않습니다.

## 목록과 작업 기록이 많은 경우

목록을 조회할 때 필요한 색인을 자동으로 만듭니다. 앱을 닫고 다음 명령을 실행하면 기존 작업공간의 색인을 미리 갱신하고 재사용·갱신·판독 실패 건수를 확인할 수 있습니다. 새 작업공간으로 기존 파일을 옮길 필요는 없습니다.

```powershell
$engine = '.\engine\SatSonar.Engine.exe'
& $engine projects index
if ($LASTEXITCODE) { exit $LASTEXITCODE }
```

다른 작업공간에는 명령 끝에 `--workspace "<작업공간>"`을 붙입니다. [저장 범위와 문제 해결](LOCAL_CATALOG.md)을 확인하세요.

## 취소, 목록 정리와 복원

데스크톱 앱을 닫고 실행하세요. 기본 작업공간은 `%LOCALAPPDATA%\SatSonar\workspace`입니다. 다른 작업공간은 명령 맨 끝에 `--workspace <폴더>`를 붙입니다. 목록에는 식별자, 현재 버전, 이름, 자료 수가 나옵니다. 같은 이름이라도 식별자를 확인하세요.

```powershell
& $engine projects list
& $engine projects recent
& $engine projects removed
```

- 목록에서 빼려면 `projects remove <프로젝트ID> <현재버전>`을 사용합니다. 원본과 이미 저장한 결과는 남습니다. 복원할 때는 `projects removed`에 표시된 **새 버전**으로 `projects restore <프로젝트ID> <새버전>`을 실행합니다.
- 첫 자료를 연결하던 중 취소한 빈 작업은 일반 목록에서 빠집니다. 이미 저장한 작업의 목록을 정리하려고 원본 파일이나 작업 폴더를 직접 지우지 마세요. 다른 작업 중이거나 버전이 바뀌면 최신 목록과 진행 상태를 다시 확인하세요.
- 이름 변경은 `projects rename <프로젝트ID> <현재버전> "<새 이름>"`, 새 검토용 복제는 `projects copy <프로젝트ID> <현재버전> "<새 이름>"`입니다. 복제본은 기존 원본을 참조하고 새 작업 기록으로 시작합니다. PC 간 이동에는 아래의 프로젝트 묶음을 사용합니다.
- `projects inputs <프로젝트ID>`로 자료 ID를 찾습니다. 옮긴 시계열을 다시 연결할 때는 `projects relink <프로젝트ID> <현재버전> <자료ID> "<옮긴 파일>"`을 실행합니다. 원본 지문과 함께 등록한 동반 자료가 일치해야 합니다. 값이 바뀐 자료는 새 입력으로 등록하세요.
- `projects recent`의 프로젝트 ID와 작업 ID로 `projects explain <프로젝트ID> <작업ID>`을 실행하면 선택한 지점을 저장한 지도의 계산 근거를 볼 수 있습니다. `projects retry <프로젝트ID> <작업ID>`은 다시 실행할 수 있는 로컬 계산을 새 작업에 남깁니다. 원격 주문은 재제출하지 않습니다.

위의 `projects`와 아래의 `v11` 명령 앞에도 PowerShell에서 `& $engine`을 붙이세요.

같은 시각에 같은 기간으로 저장한 두 지도는 `projects recent`에서 선택한 칸, 기준점, 기준일을 대조하세요. 원본 기준으로 −304.4 mm/년인 예제의 0행 3열을 기준점으로 바꾸면 그 칸은 자기 자신과 비교하므로 0이 됩니다. 이 숫자만으로 실제 정지 여부를 알 수 없습니다. `project.recent` 응답의 `focus`와 `relativeTo`는 저장할 때 지정한 조건이며 행·열은 열린 영역 안에서 0부터 셉니다. 기준을 따로 지정하지 않았다면 원본 기준을 사용합니다.

## 지표면 높이를 읽을 때

높이는 변위와 별개입니다. 로컬 자료의 수직 기준을 확인했다면 `terrain.inspect`, `terrain.window`, `terrain.preview`의 지형 입력에 `verticalDatum`을 지정하세요. 예를 들어 [Copernicus DEM의 원래 정표고](https://documentation.dataspace.copernicus.eu/APIs/SentinelHub/Data/DEM.html)는 `egm2008`, ASTER GDEM V003은 `egm96`입니다. 타원체 높이로 변환된 자료에는 해당 타원체 기준을 사용하세요. 수직 기준을 알 수 없으면 `unspecified`로 둡니다. 엔진은 지정한 기준을 기록하며 지오이드 사이의 높이 변환은 수행하지 않습니다.

`terrain.inspect`가 단위를 `auto`로 반환하면 제공처의 설명에서 단위를 확인한 뒤 입력에 지정합니다. 한 번에 읽는 모든 창에는 같은 검사에서 받은 `sourceVersion`을 보냅니다. 파일이나 동반 자료의 변경으로 `source_changed`를 받으면 이전 조각을 버리고 다시 검사합니다. 이 표지는 내용을 장기간 비교하는 해시가 아닙니다.

`terrain.window`는 목표 격자의 칸 가운데를 읽고 요청한 순서로 높이를 돌려줍니다. 원본 격자를 크게 축소할 때는 가까운 표본을 묶고, 멀리 떨어진 표본은 필요한 이웃만 읽습니다. HDF5를 읽는 순서가 달라져도 결과는 목표 행과 열 순서로 돌아옵니다. 쌍선형 보간에서 가중치가 있는 이웃이 하나라도 비었으면 해당 높이는 `null`입니다. 높이 0은 유효한 값입니다.

## V11 자료를 이용하는 경우

1. `v11 inspect "<project.json>"`으로 목록과 항목 키를 확인합니다. 외부 자료가 자동으로 열리지 않거나 읽을 수 있는 시계열이 하나도 없으면 실패 코드와 함께 목록이 나올 수 있습니다.
2. `v11 inspect "<project.json>" <항목>`으로 선택한 시계열의 범위와 두 지문을 확인합니다. 외부 원본은 `--source "<시계열 파일>"`로 직접 지정하세요. 관측망 파일도 읽으려면 이어서 `--with-network`를 붙입니다. 생략하면 연결 여부는 미확인입니다.
3. `v11 import "<project.json>" <항목> <프로젝트지문> <자료지문> "<새 이름>"`을 같은 옵션으로 실행합니다. 이전 자료 폴더 바깥에 작업공간을 둡니다. 검사와 가져오기 사이에 파일이 바뀌면 다시 확인해야 합니다.
4. 원본과 날짜·방향·기준을 대조하고 필요한 분석을 다시 계산합니다. 이 절차는 선택한 시계열을 참조합니다. 과거 명령을 실행하거나 과거 보정 조건과 결과를 승계하지 않습니다.

## 다른 PC로 옮길 때

1. `projects pack <프로젝트ID> <현재버전>`은 등록 정보와 검증 가능한 작업 결과를 묶습니다. 원본도 전달할 권한이 있으면 끝에 `--include-sources`를 붙입니다. 원본이 없으면 다시 계산하기 전에 같은 자료를 연결해야 합니다.
2. 발급된 SHA-256을 별도로 보관하세요. 묶음에는 경로, 좌표, 측정값 등 민감한 자료가 포함될 수 있습니다. 출력된 제외 항목도 확인하세요.
3. 받는 쪽에서 `projects inspect "<묶음.zip>"`으로 내용을 확인하고 송신자가 보관한 지문과 대조합니다. `projects unpack "<묶음.zip>" <SHA256>`으로 가져옵니다. 같은 식별자의 작업이 이미 있다면 별도 작업공간을 지정합니다.
4. 목록과 결과를 다시 열어 보고, 재현이 필요하면 같은 원본과 설정으로 새 계산을 수행합니다. 지도 공유용 ZIP 검사는 `verify`를 사용합니다.

## 로컬 도구 연결

PowerShell 7에서 아래 예제는 새 임시 작업공간을 만들고 외부 연결 없이 용어를 찾습니다. 실행 중인 앱과 같은 작업공간을 동시에 열지 마세요.

```powershell
$testDir = Join-Path $env:TEMP ("SatSonar-" + [guid]::NewGuid().ToString("N"))
$reply = '{"version":1,"id":"search","method":"help.search","params":{"query":"SKATER","language":"ko"}}' |
    & $engine --workspace $testDir --offline --batch | ConvertFrom-Json
if ($LASTEXITCODE -or !$reply.ok) { throw '용어 조회 실패' }
$reply.result | Select-Object title, method, requirement
```

[호출 규격](../contracts/studio-v1.schema.json)에서 입력 형식을 확인할 수 있습니다. 오류는 `error.code`, 재시도 가능 여부는 `error.retryable`을 확인하세요. 배치의 응답과 종료 코드를 모두 확인합니다.

- 입력 전체를 한 번에 연결할 때는 `project.import`를 사용합니다. 조회 중인 요청은 `request.cancel`, 등록된 실행 작업은 `job.dismiss`로 취소합니다. 기존 프로젝트의 한 자료만 정리할 때는 `dataset.delete`와 `dataset.restore`가 있습니다.
- 데스크톱은 엔진을 `--draft-projects`로 시작합니다. 이름을 만든 직후에는 목록이나 디스크에 기록하지 않습니다. 첫 자료 또는 첫 작업과 함께 등록됩니다. 이 사이에 창을 닫아도 빈 항목이 남지 않습니다. 이 옵션을 쓰는 호출자가 의도적으로 빈 프로젝트를 보존하려면 `project.create`에 `preserveEmptyOnCancel: true`를 지정합니다. 옵션 없이 사용하는 기존 도구의 생성 동작은 유지됩니다.
- 설치 상태는 `engine.installStatus`, 선택한 환경은 `engine.probe`로 확인합니다. `engine.install`은 별도 환경을 준비하므로 설치 파일을 내려받을 수 있습니다.
- 외부 조회와 자료 수령, HyP3 주문은 서로 다른 동작입니다. `hyp3.review`로 계정, 작업 수, 크레딧과 지문을 확인하세요. 사용자 승인이 있을 때만 `hyp3.submit`으로 비용을 승인합니다. 응답이 불분명한 경우 먼저 주문 내역과 상태를 대조하세요.
- AI 도구 연결은 선택 사항입니다. `agent.review`로 자료 범위를 검토한 후 `agent.authorize`로 허용한 스냅숏만 유효기간 안에 읽을 수 있습니다. `agent.revoke`로 허가를 철회합니다. 인증 정보와 임시 접근권은 기록이나 공유 파일에 남기지 마세요.

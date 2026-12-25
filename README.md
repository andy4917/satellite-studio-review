# SatSonar

SatSonar는 Windows x64에서 위성 레이더로 관측한 지표 변화를 확인하고 현장 계측과 대조하는 로컬 분석 도구입니다. **한 지점의 움직임을 어떤 방향과 기준으로 계산했는지, 몇 건의 관측으로 설명할 수 있는지** 함께 기록합니다. 이름은 Satellite와 Sonar를 합쳤습니다.

[처음 사용하기](#처음-사용하기) · [실제 자료 분석](#실제-자료-분석) · [실자료 성능 측정](docs/REAL_DATA.md#파일-판독과-결과-기록) · [API](contracts/studio-v1.schema.json) · [구조와 검증](docs/ENGINEERING.md)

## 처음 사용하기

Windows x64에서 **설치용 런처**(`SatSonar-Launcher-<버전>-x64.exe`)를 실행하고 설치를 선택하세요. 설치 후 시작 메뉴에서 SatSonar를 열 수 있습니다. 같은 런처에서 복구하거나 제거할 수 있습니다.

압축본으로 사용하려면 `SatSonar-win-x64.zip`을 새 로컬 폴더에 모두 풀고 `SatSonar.exe`를 실행하세요. 실행 파일과 `engine`, `contracts`, `examples` 폴더를 함께 둡니다. 화면에는 PC의 WebView2 런타임을 사용합니다. 소스에서 시작한다면 [패키지 빌드](#소스에서-빌드하기)를 먼저 진행하세요.

1. **예제 열기**를 누르고 0행 3열을 선택합니다. 기간 이동거리와 연평균 속도를 번갈아 보며 **−30 mm**와 **−304.375 mm/년**의 차이를 확인합니다.
2. 지도를 저장하고 현장 대조에서 예제의 공통 실측일 세 개를 확인합니다. 계측과 위성 관측의 기준 및 양수 방향이 일치해야 합니다.
3. 기록에서 저장한 결과를 다시 열어 지점과 기간을 확인합니다. 지도 ZIP과 현장 대조 CSV는 따로 저장합니다. 좌표와 측정값이 포함될 수 있으므로 공유 전에 확인하세요.

기본 설정과 작업은 `%LOCALAPPDATA%\SatSonar` 아래에 보관합니다. 별도 폴더에서 시작하려면 `.\SatSonar.exe --data-dir .\별도검토`를 사용하세요. [사용 절차와 결과 해석](docs/WORKFLOWS.md)에서 계산 기준과 한계를 확인할 수 있습니다.

### 명령줄에서 확인하기

전체 ZIP과 엔진 전용 `SatSonar-engine-win-x64.zip`에서 같은 명령을 쓸 수 있습니다. 압축을 푼 뒤 `engine`과 `examples`가 보이는 위치에서 PowerShell을 여세요.

**설치가 정상인지 확인할 때는 이 한 줄만 실행하세요.**

~~~powershell
.\engine\SatSonar.Engine.exe check
~~~

새 임시 자료로 계산과 파일 보호를 검사합니다. 완료하면 임시 자료를 정리하며 사용자 작업 폴더는 건드리지 않습니다. `PASS`와 종료 코드 0이면 다섯 단계가 통과한 것입니다. 실패하면 단계와 원인이 표시됩니다. 네트워크, Python, 별도 시험 도구는 필요하지 않습니다.

**결과를 직접 살펴보려면** 다음 명령으로 예제를 만드세요.

~~~powershell
.\engine\SatSonar.Engine.exe demo .\첫검토
~~~

이 한 줄로 합성 자료를 등록하고 지도를 만듭니다. 세션을 닫고 저장된 프로젝트를 다시 열어 현장 대조 결과와 지도 ZIP까지 확인합니다. Python, 로그인, 인터넷 연결이 필요하지 않습니다. 폴더를 생략하면 사용자별 로컬 예제 폴더를 새로 만들고 경로를 출력합니다.

| 확인할 것 | 예제에서 나오는 값 |
|---|---|
| 기본 연평균 속도 | 총 8칸 중 유효 4칸, 판단할 수 없는 곳 4칸 |
| 첫날과 마지막 날의 변화량 | 총 8칸 중 유효 5칸, 판단할 수 없는 곳 3칸 |
| 0행 3열의 시선 방향 변위 | 36일간 −30 mm, 위성에서 멀어지는 방향 |
| 같은 지점의 선형 추세 | 연간 환산 −304.375 mm/년 |
| 침하판 대조 | 공통 실측일 3개, RMSE 약 1.291 mm |

**이 값은 합성 자료의 기대값입니다.** 단일 방향 관측만으로 실제 수직 침하를 판단할 수 없습니다. 예제의 현장 비교에만 입사각 60°와 수평 이동 0을 가정했습니다.

- `첫검토\결과 안내.txt`에서 계산 기준과 한계를 확인합니다. `example-receipt.json`에는 작업 번호와 ZIP 지문이 있습니다.
- `review`는 저장한 지도를 다시 열고 원본까지 대조합니다. `verify`는 받은 ZIP 안의 파일 목록, 크기, 내용을 압축 해제 없이 검사합니다.

~~~powershell
.\engine\SatSonar.Engine.exe review .\첫검토
$r = Get-Content -LiteralPath .\첫검토\example-receipt.json -Raw -Encoding utf8 | ConvertFrom-Json
.\engine\SatSonar.Engine.exe verify (Join-Path .\첫검토 $r.archive)
~~~

[예제 안내](examples/README.md)에서 조건을 바꿨을 때 해석이 어떻게 달라지는지 확인할 수 있습니다.

## 실제 자료 분석

분석할 자료는 좌표계, 격자 간격, 변위 단위, 관측일을 가진 지오코딩된 시계열 HDF5입니다. 원본을 수정하지 않습니다. 고유한 새 작업 폴더를 사용하세요. 아래 입력은 방금 만든 예제의 복사본이므로 그대로 연습할 수 있습니다.

~~~powershell
.\engine\SatSonar.Engine.exe plan .\첫검토\자료\timeseries.h5 .\현장검토 velocity --point 0,3
~~~

출력의 기간, 기준일, 기준점, 양수 방향, 사용 가능한 관측을 확인합니다. 계속하려면 같은 폴더를 지정합니다.

~~~powershell
.\engine\SatSonar.Engine.exe run .\현장검토
.\engine\SatSonar.Engine.exe review .\현장검토
.\engine\SatSonar.Engine.exe export .\현장검토
~~~

`plan`은 계산 가능 여부를 실제 자료로 확인합니다. `run`은 그 조건과 원본이 여전히 같은지 대조하고 결과를 저장합니다. 새 기준이나 다른 기간을 적용하려면 별도 작업 폴더에 새 계획을 만드세요. 처리 중에는 Ctrl+C로 중지할 수 있습니다. 취소나 실패 원인을 해결한 뒤 아래 방법으로 재시도할 수 있습니다.

- 지도 파일이 손상되거나 사라졌을 때는 `run <폴더> --retry`, 공유 ZIP을 옮겼거나 손상됐을 때는 `export <폴더> --retry`를 사용합니다. 이전 기록과 남아 있는 파일은 그대로 보존합니다.
- 정상 결과에는 같은 명령을 `--retry` 없이 사용합니다. 파일이 잠겼다면 사용 중인 프로그램에서 닫고 다시 시도합니다. 원본이 변경된 경우에는 먼저 새 조건을 검토해야 합니다.

| 선택 | 의미 |
|---|---|
| `change`, `velocity`, `epoch` | 두 관측일의 차이, 선형 회귀 속도, 한 관측일의 상대 변위 중 하나 |
| `--start YYYY-MM-DD`, `--end YYYY-MM-DD` | 실제 관측일을 지정합니다. 생략하면 전체 기간을 사용하며 `epoch`는 마지막 날짜를 씁니다. |
| `--point 행,열`, `--reference 행,열`, `--reference-date 날짜` | 살펴볼 지점, 상대 변위의 공간 기준점, 다시 0으로 맞출 기준일입니다. 기준점의 이동은 상대 속도에 영향을 줍니다. |
| `--window 행,열,높이,너비` | 원본에서 일부 격자를 등록합니다. 행과 열은 0부터 셉니다. 지점과 변경한 기준점은 이 영역 안의 위치입니다. |
| `--minimum 개수`, `--exclude 날짜,날짜` | 속도 계산용 최소 관측 수와 제외 날짜입니다. 두 점만 사용한 추세의 잔차는 신뢰성 지표가 될 수 없습니다. |
| `--dataset 이름`, `--mask 파일`, `--coherence 파일 --threshold 값` | HDF5 자료 이름, 추가 사용 여부 마스크, 시간적 일관성과 0~1 사이의 기준값입니다. 일관성 파일과 기준값은 함께 지정합니다. |

### 이미 계산된 속도 지도 확인

MintPy의 2차원 `velocity.h5`가 있다면 `plan`을 거치지 않고 읽습니다. 아래의 파일 경로와 선택 지점은 실제 자료에 맞춰 바꾸세요.

~~~powershell
.\engine\SatSonar.Engine.exe inspect-velocity .\geo_velocity.h5 --point 180,21
~~~

단위는 mm/년으로 맞춥니다. `velocityStd`가 있으면 원본 표준편차를 함께 기록합니다. 좌표계 코드가 없으면 원본 격자 안의 위치만 다룹니다. 필터는 `--mask` 또는 `--coherence`와 `--threshold`로 직접 선택합니다. 격자가 다르면 원본에 임의로 맞추지 않습니다. 파일에 저장된 속도와 시계열에서 다시 구한 속도는 연도가 바뀌는 구간 등에서 시간축의 정의에 따라 달라질 수 있습니다. [공개 자료 검증과 속도 차이의 예](docs/REAL_DATA.md)를 참고하세요.

### 현장 계측 대조

아래 명령은 **합성 예제 전용**입니다. 현장 파일에서는 부호, 관측각과 수평 이동 가정을 먼저 확인하세요. CSV와 지원하는 XLSX·XLS 양식을 읽습니다. 보간값과 실측 여부가 불명확한 값은 기본적으로 제외합니다.

~~~powershell
.\engine\SatSonar.Engine.exe compare .\현장검토 .\첫검토\자료\field.csv --positive down --incidence 60 --assume-zero-horizontal
~~~

- 계측의 양수가 하강이면 `--positive down`, 상승이면 `--positive up`입니다. 입력 부호가 파일과 충돌하면 중지합니다. 공통 실측일 수는 `--minimum`으로 설정합니다.
- 단일 LOS에는 입사각과 수평 이동이 없다는 명시적 가정이 필요합니다. 근거가 없다면 수직량으로 환산하지 마세요. 이미 수직 성분인 자료에는 두 옵션을 사용하지 않습니다. 동서 성분은 침하 자료로 대조할 수 없습니다.
- 변경한 공간 기준점과 같은 기준으로 정리한 현장 자료에만 `--same-reference`를 사용합니다. 측점별 첫 공통 관측일을 0으로 맞추고 해당 분석에서 제외한 날짜를 그대로 뺍니다.
- `--coordinates 좌표.csv`로 측점 위치를 제공할 수 있습니다. 현장 대장의 행·열은 **원본 격자** 기준입니다. 위치가 다른 칸을 가리키면 중단합니다. [예제 CSV](examples/field.csv)를 참고하세요.

### 산출물과 공유

| 파일 | 의미 |
|---|---|
| `map.tif`, `map.csv` | 선택한 변위나 속도, 격자 좌표와 단위. 결측은 래스터에서 NaN, 표에서 빈 칸입니다. 유효한 0은 보존합니다. |
| `map-samples.tif`, `map-fit-rmse.tif` | 칸별 사용 관측 수, 속도 계산의 직선 적합 잔차(mm). 후자는 속도 지도에만 있습니다. |
| `study.json`, `README.ko.txt` | 검토한 조건, 기준, 관측 범위, 자료 지문과 해석상 주의점입니다. |
| `comparison.csv`, `comparison.json`, `basis.json` | 현장 대조 명령의 시점별 차이, 측점 통계, 검토한 기준입니다. 지도 ZIP과 별도로 보관합니다. |

공유할 때는 `export`가 알려준 ZIP을 사용하세요. 좌표와 관측값이 들어 있으니 공유 대상과 범위를 확인해야 합니다. 전체 작업 폴더에는 로컬 경로와 현장 기록이 남습니다. SHA-256 대조는 파일의 일치 여부만 확인합니다. 발행자 신원, 현장 정확도, 안전 등급은 판정하지 않습니다.

## 소스에서 빌드하기

[소스 저장소](https://github.com/andy4917/satellite-studio-review/tree/product/satsonar)의 `SatSonar.slnx`가 있는 폴더에서 실행합니다. 엔진 빌드에는 Windows x64, PowerShell 7.2 이상, `global.json`에서 허용한 .NET 10 SDK와 NuGet 패키지가 필요합니다.

### Windows 앱과 엔진 패키지 빌드

전체 앱을 빌드하려면 Node.js 22.12 이상과 npm도 준비합니다. 아래 첫 명령은 `SatSonar.exe`와 엔진을 함께 담은 `SatSonar-win-x64.zip`을 만듭니다.

~~~powershell
.\Build.ps1
~~~

명령줄 도구와 분석 엔진만 필요할 때는 다음 명령을 사용합니다.

~~~powershell
.\Build.ps1 -EngineOnly
~~~

엔진 전용 파일은 `SatSonar-engine-win-x64.zip`입니다. 두 방식 모두 기본 출력 위치는 `artifacts\satsonar-날짜-시각`이며 ZIP과 SHA-256 파일을 만듭니다. 출력 폴더 안의 `SatSonar`는 압축을 풀고 검증한 사본입니다. 그 안에서 [설치 확인과 예제 실행](#처음-사용하기)을 진행할 수 있습니다.

다른 PC용 설치 파일은 소스의 `tools/Installer/Package.ps1`로 만듭니다. WiX Toolset 7을 준비한 뒤 `-Archive`에 검증한 ZIP을 지정하세요. 자세한 절차는 소스의 `tools/Installer/README.ko.md`에 있습니다.

빌드할 때 엔진의 JSON Schema를 배포본과 대조하고 압축 해제 전후의 파일 수와 각 파일의 SHA-256을 비교합니다. 해제본에서 `check`까지 성공해야 최종 ZIP을 만듭니다. 일반 분석에는 Python과 Node.js가 필요하지 않습니다.

전체 빌드는 화면의 자료형과 계약 지문도 확인합니다. 계약을 수정했다면 `npm.cmd run contract --prefix desktop/ui`로 자료형을 다시 생성하고 호출부의 호환성을 확인하세요.

### 엔진 빌드와 점검

저장소 루트에서 실행합니다.

~~~powershell
dotnet restore SatSonar.slnx --locked-mode -m:1
if ($LASTEXITCODE) { throw '패키지 복원 실패' }
dotnet build SatSonar.slnx -c Release --no-restore -m:1
if ($LASTEXITCODE) { throw '빌드 실패' }
.\src\Studio.Host\bin\Release\net10.0\SatSonar.Engine.exe check
if ($LASTEXITCODE) { throw '엔진 점검 실패' }
~~~

- 별도 엔진과 수학 모델이 필요한 개발자 확인 절차는 [검증 방법](docs/ENGINEERING.md#검증-방법)에 있습니다.
- [원본과의 비교 기준, 모듈 구성 및 검증 범위](docs/ENGINEERING.md)와 [구성 요소 고지](notices/README.md)를 확인하세요.

## 로컬 목록과 작업 이력

큰 작업공간은 프로젝트 목록과 최근 활동을 조회할 때 Windows 내장 SQLite로 색인을 관리합니다. HDF5와 GeoTIFF 원본, 프로젝트 및 작업 JSON은 그대로 사용합니다. 앱을 닫은 뒤 `projects index`로 색인을 미리 갱신할 수 있습니다. [실행 예와 복구 방법](docs/LOCAL_CATALOG.md)을 참고하세요.

## 화면과 다른 도구의 연결

`--schema`는 [JSON Schema 2020-12](contracts/studio-v1.schema.json)를 출력합니다. `--workspace <폴더> --offline`으로 실행하면 로컬 프로세스의 표준 입출력에서 한 줄에 한 요청씩 처리합니다. `--batch`는 순서대로 처리한 뒤 제출한 작업까지 확인합니다. 지원하는 메서드는 `system.describe`로 조회합니다. 실패 응답에는 `error.code`와 `error.retryable`이 있습니다. 신뢰하는 로컬 호출자를 전제로 하므로 공개 네트워크로 직접 전달하지 마세요.

프로젝트를 목록에서 지우거나 복원할 때, 원본 위치가 바뀌었을 때, V11 시계열을 옮길 때는 [로컬 작업 안내](docs/OPERATIONS.md)를 참고하세요. 새 엔진 기능 중 일부는 명령줄 또는 로컬 API에서만 사용할 수 있습니다.

배경 지도를 켜면 보이는 범위의 지도 조각 번호가 EOX에 전달됩니다. 파일과 관측값은 전송하지 않습니다. [지도 자료와 출처](notices/README.md)를 참고하세요.

ASF 검색을 선택하면 조회 영역과 기간이 외부로 전송됩니다. 보호 자료 다운로드에는 인증이 필요합니다. HyP3 주문은 계정·건수·크레딧을 검토하고 명시적으로 승인해야 제출됩니다. 로컬에서 예제를 검토하거나 지도를 저장할 때는 로그인이나 주문이 필요 없습니다.

HyP3와 NISAR 과학 처리는 선택한 로컬 엔진에서 실행합니다. `--engine <python.exe>`를 지정하고 `engine.probe`로 버전을 확인하세요. 작업 제한 시간은 `--engine-timeout-seconds`로 변경할 수 있습니다. Python은 창이 없는 백그라운드 프로세스로만 시작합니다. ZIP에는 Python이나 MintPy 실행 환경이 들어 있지 않습니다.

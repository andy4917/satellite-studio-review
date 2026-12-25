# SatSonar 화면

Windows x64용 화면입니다. `ui`는 React와 TypeScript, `host`는 .NET WinForms와 WebView2이고, 빌드한 화면은 실행 파일 안에 들어갑니다. 계산과 저장은 모두 `SatSonar.Engine.exe`가 하며, 화면은 `contracts/studio-v1.schema.json`의 요청으로만 말합니다.

디자인의 이유는 [DESIGN.md](DESIGN.md)에 있습니다.

## 배포본

루트의 `Build.ps1`만 배포본을 만듭니다. 이 폴더에는 배포 스크립트가 없습니다.

~~~powershell
pwsh ./Build.ps1 -Destination <새 폴더>
<새 폴더>\SatSonar\SatSonar.exe
~~~

## 개발

저장소 루트에서 실행합니다. PowerShell 7, .NET SDK 10, Node.js 26, WebView2 런타임이 필요합니다.

~~~powershell
# 처음 한 번
npm ci --prefix desktop/ui --ignore-scripts

# 계약 지문과 자료형 확인, 타입 검사, 화면 빌드
npm run build --prefix desktop/ui

# 실제 엔진을 붙여 실행. 자료 폴더를 따로 주면 평소 쓰는 설정과 지도를 건드리지 않습니다.
$env:SATSONAR_ENGINE_PATH = "$PWD\artifacts\engine\SatSonar.Engine.exe"
dotnet run --project desktop/host -c Release -- --data-dir "$env:TEMP\satsonar-dev"
~~~

- 엔진은 실행 파일 옆의 `engine\SatSonar.Engine.exe`만 씁니다. 없으면 없다고 알리고, 상위 폴더에서 비슷한 이름을 찾지 않습니다. 개발 때만 `SATSONAR_ENGINE_PATH`로 정합니다.
- 계약이 바뀌면 `npm run contract --prefix desktop/ui`로 `ui/src/engine/contract.ts`를 다시 만듭니다. 이 파일은 손으로 고치지 않습니다. 지문이 다르면 빌드가 멈춥니다.
- 설정은 자료 폴더의 `SatSonar.settings.json`, 지도는 `workspace`에 있습니다. `--data-dir`이 없으면 `%LOCALAPPDATA%\SatSonar`입니다.

## 지도를 그리는 방법

칸의 색과 땅의 모양은 `ui/src/map`이 WebGL2로 직접 그립니다. 라이브러리는 쓰지 않습니다. 글자, 눈금, 고른 칸의 표시는 그 위의 2D 캔버스가 맡습니다. 계산은 모두 엔진에 있으므로 화면의 언어는 그리는 속도로만 골랐습니다.

같은 일을 이 PC(Intel Arc 130V, 2880×1660, 120Hz)에서 언어와 방법을 바꿔 가며 쟀습니다.

| 칸 1,680만 개 색칠 | 걸린 시간 |
|---|---|
| TypeScript, 처음 방식 | 230.7 ms |
| TypeScript, 색 표 | 31.2 ms |
| WebAssembly SIMD | 28.7 ms, 복사 3.4 ms |
| Rust, 네이티브 | 21.6 ms |
| C#, 엔진 쪽 | 17.9 ms |
| **WebGL2** | 한 장면 8.3 ms, 그중 스크립트 0.1 ms |

- 한 장면은 120Hz에서 8.3 ms입니다. 가장 빠른 CPU 언어도 이보다 느려서, 언어를 바꾸는 것으로는 끌거나 돌리는 동안 매끄럽지 않습니다. 그래서 언어는 TypeScript로 두고 색칠을 GPU로 옮겼습니다.
- 앞의 2D 캔버스에서는 색 범위를 끄는 동안 장면 사이가 가운데값 50 ms, 95% 92 ms였습니다.
- WebGPU는 정점 1024² 장면이 25 ms로 WebGL2의 7.1 ms보다 느렸습니다. three.js는 빨라지지 않고 앱만 0.5 MB 커집니다.
- 그래픽 장치가 없어도 WebView2가 소프트웨어로 그립니다. 그것도 막힌 PC에서는 까닭을 말하고 표를 권합니다.

`atlas.ts`는 큰 지도를 텍스처 한 장에 조각으로 나눠 담고, 높이를 읽을 창을 엔진의 한도에 맞춰 나눕니다. 두 규칙은 `choose`가 Lean 증명과 견줍니다.

## 위성자료 화면의 지도

`ui/src/data/places.json`의 해안선, 경계, 도시는 Natural Earth 5.1.2(1:1,000만, 퍼블릭 도메인)에서 만들었습니다. 나라나 범위를 바꾸려면 받은 GeoJSON 폴더로 다시 만듭니다.

~~~powershell
node desktop/ui/scripts/places.mjs <GeoJSON 폴더> --country KOR --bounds 124.4,33,131.2,38.7
~~~

## 확인

실제 앱을 띄워 실제 엔진으로 확인합니다. 모의 엔진은 쓰지 않습니다. 이름이 "흉내"로 시작하는 항목만 답을 고칩니다. `errors`는 실제 답의 일부를 지워 앱이 버티는지 보고, `forms`는 네트워크를 쓰지 않으려고 위성 목록의 답을 만들어 넣습니다. 짝짓기는 실제 엔진이 합니다.

~~~powershell
# 검증 자료가 없으면 한 번
dotnet run --project tools/ReviewInputs -c Release

# 전체. 임시 폴더에 앱을 새로 만들어 확인하고 지웁니다.
node desktop/verify/run.mjs

# 배포본을 확인할 때. 화면과 직접 호출이 모두 이 폴더의 엔진을 씁니다.
$env:SATSONAR_DIST = "<새 폴더>\SatSonar"
node desktop/verify/run.mjs

# 하나만
node desktop/verify/run.mjs keyboard
~~~

| 이름 | 보는 것 |
|---|---|
| `parity` | 화면이 쓰는 모든 계산과 직접 호출의 일치 |
| `flow` | 예제를 열고, 기간과 기준을 바꾸고, 저장하고, 다시 켜고, 대조하기까지 |
| `results` | 구역, 침하판, 비탈면의 결과 카드가 엔진의 답과 지도에 맞게 읽히는지, 다음 단추까지 스크롤 없이 보이는지 |
| `conditions` | 뺀 날짜, 기준점, 현장값의 부호가 다른 자료의 것으로 바뀌거나 사라지지 않는지, 한도를 넘은 파일과 달라진 결과에서 빠져나올 수 있는지, 현장 대조를 하며 저장할 때 취소하고 이유를 들을 수 있는지 |
| `layout` | 실제 창을 키우고 줄이고 전체 화면과 넓게 보기를 켰다 끌 때의 배치와, 조각마다 이어지는 움직임. 세로가 모자란 지도가 큰 창에서 작아지지 않는지, 켤 때부터 고른 밝기인지도 봅니다. 건너뛰거나 끊기거나 튀는 전환을 일부러 만들어 찾아내는지도 봅니다 |
| `order` | 화면이 바빠 장면의 시각, 밝기가 바뀐 알림, 계산의 끝, 누름, 파일 놓기의 차례가 뒤바뀌어도 지도와 카드가 맞는지 |
| `exports` | GeoTIFF, ZIP, CSV, JSON을 실제 저장 창으로 만들고 내용까지 대조. 취소 포함 |
| `velocity` | 이미 계산된 속도 지도의 분포, 조건, 표준편차 |
| `forms` | 조건을 잘못 적었을 때와 고친 뒤, 위성자료의 찾을 곳과 기간을 지도와 목록에서 고르기, 간섭쌍이 나오지 않는 까닭, 떠 있는 설명이 바뀐 상태를 따라가는지 |
| `p0` | 실측 파일의 좌표·부호 확인, 좁은 창의 대조 수치와 검증 자료의 기대값 |
| `errors` | 엔진 없음, 깨진 파일, 바뀐 원본, 읽는 사이에 바뀐 GeoTIFF, 여는 중과 확인 중의 취소, 닫을 때 묻기, 엔진이 끊긴 뒤, 이전 `project.json`, 화면이 멈추거나 무너졌을 때의 닫기 |
| `reading` | 숫자와 색의 일치, 유지되는 색 범위, 넘은 칸의 색과 개수, 기준 문구 |
| `window` | 실제 창의 크기, 최대화, 최소화, 다음 실행의 자리. 최대화나 전체 화면에서 최소화했다 꺼내거나 앱을 다시 실행해도 화면이 창을 꽉 채우는지 |
| `motion` | 나타나는 것마다 사라지는 움직임이 있고 끝까지 가는지, 도중에 되돌리면 이어지는지, 움직임을 줄이면 바로 바뀌는지 |
| `look` | 화면 20개를 네 가지 크기와 배율로. 잘린 글자, 길이가 다른 단추, 이름이나 설명이 없는 그림 단추, 그림으로 바꿀 수 있는데 글자로 남은 단추, 끝이 둥글지 않은 막대도 찾습니다. 움직임의 중간 장면, 움직임 줄이기. 움직임은 앱의 시계를 8배 느리게 돌려 잽니다. 실제 속도에서 얼마나 매끄러운지는 보지 않습니다 |
| `relief` | GPU가 그린 색과 앱의 색 규칙의 일치, 높이 파일로 땅을 세우고 돌리는 동안 누른 칸과 값과 높이가 맞는지, 되돌리면 처음 그림인지, 끄는 동안의 장면 간격, 그릴 수 없는 PC |
| `height-source` | 높이 교체 취소와 범위 오류 시 적용 경로 보존, 이전 설정을 읽는 동안 교체 확정, 단위 환산과 재시작 후 복원 |
| `tasks` | 표의 선택과 지도 복귀, 창 크기 경계, 검색, 관측일과 계산에 쓴 날짜, 기록 구분과 기준점이 다른 선택 지점 복원, 두 지점의 높이와 순서 |
| `keyboard` | 마우스 없이 처음부터 끝까지, 읽을 이름, 초점 표시, 글자 대비 |

`choose`는 [저장소에 지정한 Lean 버전](../assurance/lean-toolchain)을 사용해 별도로 실행합니다. 구역 수, 영역, 날짜와 지도 분할은 `proof/Choose.lean`, 표 위치와 창 크기는 `proof/Room.lean`으로 대조합니다.

`proof/Rank.lean`은 32비트와 64비트 부동소수점의 크기 순서, 동률과 결측의 순서, 칸 번호의 보존을 검증합니다. `rank.mjs`는 같은 비트열을 모델과 실제 표 정렬 함수에 넘겨 순서와 원본 보존을 확인합니다. 정렬은 표시용 반올림 전에 저장된 값의 정밀도를 유지합니다. 미리보기 자체가 32비트로 저장된 경우 그 전에 사라진 차이는 복원하지 않습니다.

`proof/History.lean`은 기록을 열 때 자료, 계산 조건과 선택 지점을 함께 복원하고 그 위치를 조회하는 규칙을 다룹니다. `history.mjs`는 실제 상태 처리 함수에 선택·열기 10종의 길이 1~3인 모든 순서와 고정 시드 4917의 긴 순서 4개를 입력합니다. 각 단계에서 상태와 설정 저장 요청, 엔진 호출을 비교하고 이전 지점의 응답이 늦게 도착하는 경우도 확인합니다. 이때 통신과 설정 기록은 모의 처리하고, 실제 저장과 다시 열기는 Windows 앱에서 별도로 검사합니다.

~~~powershell
$env:LEAN = "<lean.exe의 경로>"
node desktop/verify/choose.mjs
~~~

- 확인할 항목을 먼저 선언하고, 하나라도 빠지거나 두 번 실행되거나 실패하면 종료 코드가 0이 아닙니다. 도중에 멈추거나 응답이 없어도 같습니다.
- 임시 폴더와 앱은 검사가 만든 것만, 실패하거나 강제로 멈춰도 `janitor.mjs`가 치웁니다. `artifacts/test-input`은 읽기만 합니다.
- 그림은 `artifacts/screenshots`에 남습니다. `SATSONAR_SHOTS`로 바꿀 수 있습니다. 사용자 폴더가 적힌 자리는 회색으로 덮습니다.
- 실행하는 동안 앱의 창과 저장 창이 여러 번 뜹니다. 건드리지 않아도 됩니다.
- `look`, `forms`, `order`의 창 크기와 배율은 WebView2의 화면 지표를 바꾼 것입니다. 실제 창은 `window`가 봅니다. 파일을 끌어 놓는 마우스 동작은 디버그 신호로 대신하고, 놓은 다음부터는 실제 경로를 지나갑니다.

## 네트워크와 Python

위성 목록 검색은 켜기 전까지 네트워크를 쓰지 않습니다. 원자료 처리에는 MintPy가 설치된 Python이 필요하고 설정에서 사용자가 직접 고릅니다. 나머지 기능에는 둘 다 필요하지 않습니다.

# 제품 검증

Windows에서 .NET 10과 TypeScript 실행을 지원하는 Node.js, [지정 도구](lean-toolchain)의 Lean과 Lake를 준비합니다. 저장소 최상위에서 다음 명령을 실행합니다. 비교 도구는 각 모델 소스가 있는 폴더에서 Lake를 실행합니다.

```powershell
dotnet run --project assurance -c Release
if ($LASTEXITCODE) { exit $LASTEXITCODE }
node desktop/verify/choose.mjs
if ($LASTEXITCODE) { exit $LASTEXITCODE }
```

모델 13개 각각이 끝까지 실행되어야 합니다. 명제와 의존 정의, 허용 공리를 확인하고 모든 판단을 마지막 행까지 C#과 대조합니다. 선택 검사는 Lean과 TypeScript를 별도로 비교합니다. 전송 모델은 ASCII 분기, 접두부와 순서 보존, 정수 길이 계산을 다룹니다. 유니코드 디코딩은 .NET에 맡기며 실제 스트림 분할과 잘린 입력은 별도 대조합니다. 지형 모델은 보간에 필요한 이웃의 포함, 창 크기, 인덱스, 희소 표본의 읽기량과 일괄 조회 범위를 다룹니다. 소수 좌표의 보간, 결측, 순서 복원과 취소는 C#에서 직접 확인합니다. 평면 모델은 버퍼 확장 상한, 원본 행과 열에 따른 위치의 범위와 유일성, 블록 경계에서의 교집합을 다룹니다. 실제 HDF5의 2×2 블록을 가로질러 서로 다른 크기의 창을 연속해서 읽고 단위 변환, 유효한 0과 결측, 원래 칸 순서를 대조합니다. 증명의 범위는 모델에 명시된 성질입니다. 파일, Windows 창과 외부 서비스는 별도로 확인합니다.

기본 실행은 처음 시작하는 데 걸리는 시간을 허용합니다. 모델마다 실행 시간 예산이 있다면 `dotnet run --project assurance -c Release -- --model-timeout-seconds 60`처럼 지정합니다. Lake 시작, 컴파일, 두 출력의 읽기가 예산에 포함됩니다. 시간 초과는 재시도 없이 실패하고 Ctrl+C는 검증을 취소합니다. `TRACE`에서 경과 시간과 두 출력별 바이트 수 및 첫 출력까지의 시간(밀리초)을 확인합니다. 첫 출력 시각이 -1이면 해당 출력이 비어 있습니다. 실패 시 기록에 시작, 출력 중, 종료, 명제 검사, 제품 대조 중 어느 단계인지 남습니다.

깨끗한 소스에서 데스크톱의 잠금 파일대로 개발 의존성을 설치하고 [빌드 안내](../README.md#소스에서-빌드하기)에 따라 패키지를 만듭니다. `SATSONAR_DIST`는 압축을 푼 `SatSonar.exe`의 상위 폴더로 지정합니다. 시험 입력에는 새 경로를 사용합니다. 마지막 두 검사는 실제 창을 열므로 같은 데스크톱에서 하나씩 실행합니다.

```powershell
node assurance/workflows.mjs "$env:SATSONAR_DIST/engine/SatSonar.Engine.exe"
if ($LASTEXITCODE) { exit $LASTEXITCODE }
dotnet run --project tools/ReviewInputs -c Release -- "$PWD/artifacts/test-input"
if ($LASTEXITCODE) { exit $LASTEXITCODE }
node assurance/early-cancel.mjs
if ($LASTEXITCODE) { exit $LASTEXITCODE }
node desktop/verify/run.mjs
if ($LASTEXITCODE) { exit $LASTEXITCODE }
```

초기 취소 검사는 첫 자료 연결 요청 전에 열기를 중단합니다. 디스크에 남은 항목과 새 프로세스가 조회한 목록을 확인하고 같은 자료를 다시 엽니다. 업무 흐름 검사는 임시 작업 공간에서 삭제, 복구, 해석과 저장된 근거를 확인합니다.

`Catalog.lean`은 프로젝트와 작업 색인의 독립 갱신, 전체 대체, 재사용, 롤백, 잠금 순서와 폴더 탐색 상한에 관한 8개 명제를 확인합니다. `CatalogChecks.cs`는 9가지 동작으로 길이 1~3인 모든 순서와 시드 4917의 512단계 순서 2개를 만듭니다. 총 3,382단계에서 실제 Windows SQLite 파일의 저장 행, 재사용 횟수와 원본 해석 횟수를 대조합니다. 모형에서 0은 행 없음, 1과 2는 서로 다른 원본입니다.

폴더 탐색의 918가지 입력에서 직접 조회 여부와 읽은 항목 수를 대조하고 작은 목록의 ID와 경로 순서를 확인합니다. 색인 크기 조건과 쓰기 잠금 보유 여부의 네 조합을 모두 대조하고 대기 중 취소를 따로 확인합니다. 지문 계산, 스레드 실행 순서와 SQLite 자체의 구현은 증명 범위에 들지 않습니다.

`workflows.mjs`는 별도 프로세스로 색인을 만들고 원본 교체·손상·복구와 DB 오류 시 직접 조회를 확인합니다. 프로젝트 64개가 있는 작업공간에서 V11 가져오기, 목록 조회와 최근 작업 조회를 동시에 요청합니다. 세 응답이 돌아온 뒤 중복 등록 거부와 저장 결과를 확인합니다.

## 요청의 실행과 취소

`Wire.lean`은 요청을 처음 맡은 경로만 실행 또는 취소 처리를 시작한다는 조건, 실행 전 취소의 효과와 요청 ID 재사용을 확인합니다. `WireChecks.cs`는 호스트가 사용하는 `PendingRequest.cs`를 직접 빌드합니다. 네 동작을 길이 1~3까지 전수 대조하고 시드 4917로 512단계씩 두 번 더 대조합니다. 총 1,252단계에서 실행·취소·종료·다음 요청에 따른 신호, 처리 횟수, 수락 여부와 종료 상태를 비교합니다. 같은 입력으로 두 요청이 같은 ID에 등록하고 해제하는 순서도 대조합니다. 종료된 요청이 새 등록을 지울 수 없습니다.

추가로 16개 실행·취소 요청을 동시에 시작하는 검사를 64회 진행합니다. 모델은 런타임 스케줄이나 취소에 걸리는 시간을 보장하지 않습니다.

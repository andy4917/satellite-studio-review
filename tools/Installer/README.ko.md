# Windows 설치용 런처

설치 PC에 전달할 파일은 `dist`의 `SatSonar-Launcher-<버전>-x64.exe` 한 개입니다. 설치 안내와 SHA-256 파일을 함께 보낼 수 있습니다. 제작용 `build` 폴더, 개발 작업 공간과 원본 관측 자료는 전달하지 않습니다.

## 설치

Windows 10 또는 11 x64의 현재 사용자 계정에 설치합니다. 완료 화면의 **실행**이나 Windows 시작 메뉴의 **SatSonar**를 이용하세요. 같은 런처에서 복구·제거할 수 있습니다. 설치, 복구 또는 업그레이드 전에는 앱을 닫아 진행 중인 분석을 마치세요.

- 프로그램은 `%LOCALAPPDATA%\Programs\SatSonar`에 둡니다. 이 위치에 작업 파일을 보관하지 마세요.
- 기본 작업 공간과 설정은 `%LOCALAPPDATA%\SatSonar`에 있습니다. 앱 제거 시 이 위치는 유지됩니다. 사용자 지정 자료 폴더와 원본 관측 파일은 따로 백업하세요.
- [Microsoft WebView2 런타임 배포 방법](https://learn.microsoft.com/microsoft-edge/webview2/concepts/distribution)에 따라 PC와 현재 사용자의 설치 상태를 조회합니다. 사용할 런타임이 없을 때만 포함된 x64 Evergreen 설치 파일을 실행합니다. 여러 앱이 쓰는 런타임은 제거하지 않습니다.
- [WiX Burn](https://docs.firegiant.com/wix/tools/burn/)과 Windows Installer를 사용합니다. 화면, 분석 엔진, 계약, 예제와 고지 파일은 검증된 ZIP과 같은 버전을 사용합니다.

## 제작

Windows x64, PowerShell 7.2 이상과 WiX Toolset 7이 필요합니다. `wix.exe`가 PATH에 있어야 합니다. WiX의 BootstrapperApplications 및 Util 확장 7.0.0은 제작 폴더에만 받습니다. 런처를 만드는 PC에는 NuGet 연결이 필요합니다.

~~~powershell
pwsh ./Build.ps1 -Destination ./artifacts/windows-build
if ($LASTEXITCODE) { exit $LASTEXITCODE }
pwsh ./tools/Installer/Package.ps1 -Archive ./artifacts/windows-build/SatSonar-win-x64.zip -Destination ./artifacts/installer
if ($LASTEXITCODE) { exit $LASTEXITCODE }
~~~

ZIP 옆의 `.sha256`과 대조합니다. 믿을 수 있는 빌드에서 나온 ZIP과 체크섬을 함께 사용하세요. 출력 위치에는 새 폴더를 지정합니다. [Microsoft 오프라인 설치 파일](https://developer.microsoft.com/microsoft-edge/webview2/)을 미리 받은 경우 `-WebView2Installer <MicrosoftEdgeWebView2RuntimeInstallerX64.exe 경로>`를 추가합니다. 생략하면 공식 배포 경로에서 받습니다. 두 경우 모두 Microsoft 서명을 검증합니다.

기본 설치 버전은 앱의 숫자 버전입니다. 배포한 내용을 변경할 때는 [Windows Installer 버전 규칙](https://learn.microsoft.com/windows/win32/msi/productversion)에 맞게 더 높은 세 자리 버전을 지정합니다. 예를 들어 `-Version 1.0.1`을 사용합니다. 새 버전도 기존 설치의 업그레이드 코드를 유지합니다. 이전 버전으로의 덮어쓰기를 막습니다.

제작 도중 런처를 다시 열어 포함된 MSI와 런타임 해시를 확인합니다. MSI의 파일을 모두 추출해 상대 경로와 SHA-256을 원래 배포본과 대조합니다. `receipt.json`에 앱 버전, 원본 및 런타임 해시, 파일 수, 제작 도구 버전과 런처 해시를 기록합니다. 릴리스에 코드 서명이 필요하면 승인된 서명 절차가 끝난 최종 파일로 해시를 새로 만들고 설치 검증을 다시 진행합니다.

## 릴리스 확인

1. 빈 설치 경로에서 표준 계정으로 설치하고 시작 메뉴의 대상과 앱 실행을 확인합니다. 런타임이 있는 PC에서 다시 설치하지 않는지, 없는 PC에서 네트워크 없이 설치되는지 구분해 확인합니다.
2. 별도 자료 폴더에서 기존 예제를 열어 지도, 지점 선택, 표, 복귀를 확인합니다. 설치본 `engine\SatSonar.Engine.exe check`의 종료 코드를 확인합니다.
3. 낮은 시험 버전에서 업그레이드한 뒤 앱이 하나만 표시되는지 확인합니다. 설치된 예제 파일 하나를 임시 보관하고 복구한 뒤 원래 해시와 대조합니다.
4. 제거 후 등록 항목과 바로가기가 해제됐는지, 기존 설정·작업 공간·원본과 공유 런타임이 보존됐는지 확인합니다.

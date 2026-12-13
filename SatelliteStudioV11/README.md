# Satellite Studio 11.0.0 개발용 전체 소스

Windows 10 및 11 x64용입니다. 고객용 설치 파일과 개발용 소스는 분리하여 배포합니다. 앱과 엔진은 각각 다른 Python 환경을 사용합니다.

## 구성

- `launcher.py`에서 앱이 시작됩니다. 앱 코드는 `satellite_studio_v4`, MintPy 연결 코드는 `engine_bridge`에 있습니다. 패키지 이름은 기존 모듈의 호환성을 위해 유지했습니다.
- `assets`에 화면 리소스, 언어 사전, 엔진 설치 목록과 무결성 정보가 있습니다. `docs`에는 NISAR 처리 모듈과 참고 문서가 있습니다.
- `Guide-v11.html`은 한국어·영어·일본어 사용 안내서입니다.
- `Source-Manifest.json`에는 압축 파일 내 각 소스와 리소스의 SHA-256 및 크기가 기록됩니다.
- `tests`에는 개발용 회귀 시험이 있습니다. 설치 프로그램은 테스트 디렉터리를 설치하지 않습니다.
- `third_party_licenses` 및 `assets`의 이미지 출처와 사용 조건을 배포 전에 확인하세요.

## Windows 빌드

개발 기준 환경은 Python 3.12.16 x64, PySide6 6.8.3, PyInstaller 6.19.0, Inno Setup 6입니다. 새 conda 환경에서 빌드하세요. 과학계산 모듈의 네이티브 DLL이 로드되도록 환경을 활성화합니다. 설치된 컴파일러의 위치가 다르면 환경 변수 값을 조정하세요.

```powershell
conda create --name ss11-build --channel conda-forge python=3.12.16 pip
conda activate ss11-build
$env:PYTHONUTF8 = "1"
$env:PYTHONNOUSERSITE = "1"
python -m pip install -r requirements-build.txt
$env:INNO_SETUP_COMPILER = "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
python -m PyInstaller SatelliteStudioV11.spec
python package_release.py
```

설치 파일과 소스 압축 파일은 `release/v11.0.0`에서 확인할 수 있습니다. `package_release.py`는 설치 파일 생성 전에 실행 파일의 앱 모듈과 원본 코드를 대조합니다. 소스만 다시 압축할 때는 `python package_full_source.py`를 실행하세요.

## 개발 환경 실행과 검증

`python launcher.py`로 앱을 실행합니다. MintPy 엔진은 앱의 기존 엔진 설치 메뉴에서 별도로 준비합니다. 패키지 다운로드를 위한 네트워크 연결이 필요합니다.

`python -m pytest tests`로 회귀 시험을 실행합니다. 실제 Windows 화면과 OpenGL을 사용하는 시험은 대화형 데스크톱에서 실행하세요. `tests/test_v11_nisar_engine.py`는 MintPy와 GDAL이 있는 엔진 환경에서 실행합니다. 검증 중 생성한 프로젝트, 로그 및 사용자 설정은 빌드 디렉터리 밖에 보관하세요.

Satellite Studio 0.1.0
Windows에서 MintPy 분석 도구를 GUI로 실행하고 HDF5/GeoTIFF 결과를 확인하는 데스크톱 프로그램입니다.
실행
release/SatelliteStudioSetup.exe를 설치한 뒤 바탕화면의 Satellite Studio를 실행합니다.
GUI에는 Python 런타임이 포함되어 있어 별도 Python 설치가 필요하지 않습니다.
분석 엔진은 외부 환경입니다. 기존 MintPy를 자동 탐지하거나 엔진 / 사용법 → 새 PC용 MintPy 엔진 설치로 설치합니다. 온라인 설치는 인터넷이 필요합니다.
기능 범위
HyP3 데이터 검사, 입력 복사, 분석 설정, smallbaselineApp 실행
MintPy 1.6.4의 70개 console entry point 전체 노출: 자동 옵션 폼, 도움말, 추가 인수, 설정 저장/복원
legacy multi_transect는 해당 버전의 전체 getopt 옵션을 별도 폼으로 제공
로그, 종료 코드, 취소, 결과 폴더, 실행 요청 JSON 저장
GeoTIFF/HDF5 2D 미리보기, zoom/pan, 원본 픽셀 조회, 관측일 슬라이더, 시계열, 3D surface
PNG / 픽셀 시계열 CSV / 원본 해상도 GeoTIFF 저장
전체 도구에 접근할 수 있다는 것과 전체 과학 알고리즘의 실행/정확성을 검증했다는 것은 다릅니다.
보정 자료, 계정, 외부 실행 파일, 특정 형식이 필요한 기능은 해당 조건이 충족되어야 실행됩니다.
범용 도구는 입력을 변경할 수 있으므로 작업 사본을 사용하세요. 전용 HyP3 흐름은 입력을 복사합니다.
코드 구조
launcher.py                 시작과 오류 로그
satellite_studio/
  main_window.py            화면 구성과 사용자 작업 연결
  tools_panel.py            MintPy 옵션 폼과 실행 설정
  viewer.py                 지도·시계열·3D·내보내기 UI
  raster.py                 데이터 읽기·원본 픽셀·GeoTIFF 저장
  workflow.py               HyP3 검사와 독립 작업 폴더 준비
  engine.py                 외부 엔진 탐지·JSON·인수 구성
  jobs.py                   비동기 작업·외부 프로세스·로그·중지
  setup_engine.py           외부 엔진 온라인 설치
  appearance.py             글꼴 설정
  diagnostic.py             설치된 EXE 자체 검증
engine_bridge/
  bridge.py                 외부 Python에서만 실행하는 MintPy 연결기
  hyp3_compat.py            외부 엔진 전용 Rasterio 호환 처리
tests/                      핵심 정확성 회귀 테스트
installer/                  Inno Setup 스크립트
docs/                       사용법·검증 결과·화면
licenses/                   직접/간접 의존성 메타데이터와 라이선스
​
GUI 코드는 MintPy를 import하지 않습니다. 외부 연결기만 선택한 엔진 Python에서 MintPy를 읽습니다.
실행 인수는 JSON 배열이며 shell=True를 사용하지 않습니다.
Qt 위젯은 메인 스레드에서 갱신하고, 파일 읽기는 worker, 분석은 별도 QProcess에서 실행합니다.
개발 / 재빌드
Python 3.12 x64 환경에서 requirements-dev.txt를 설치한 뒤 build.ps1에 Python 및 ISCC 경로를 전달합니다.
고정된 전체 Python 패키지 목록은 docs/gui-lock.txt에 기록합니다.
Inno Setup은 개발 도구이며 상업적 사용 시 현재 배포사 조건을 확인해야 합니다.
알려진 범위
지도는 raster 좌표를 정확히 조회하는 뷰어입니다. 웹 배경지도/벡터 편집 기능은 없습니다.
3D는 샘플링한 현재 raster 값을 높이로 표현하며 DEM+변위 결합 분석이 아닙니다.
임의 HDF5 시간축을 추측하지 않습니다. 3D dataset의 첫 축을 slice로 취급하고 길이가 맞는 date dataset만 날짜로 사용합니다.
MintPy timeseries/velocity의 원본에서 상속된 zero-NoData 속성은 기준일/기준점의 유효한 0을 보호하기 위해 무시합니다. 신뢰도 마스크 적용은 MintPy mask 도구로 별도 수행하세요.
최종 상용 배포의 서명, 라이선스 준수 검토, 모든 외부 자료별 과학적 검증은 이 개발판의 범위와 별개입니다.

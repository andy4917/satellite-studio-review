# Satellite Studio

Windows용 위성 지반변위 분석 도구입니다. ASF에서 관측 자료를 찾고, MintPy로 시계열을 계산하고, 현장 침하판과 위성 격자의 변화를 대조합니다.

**2026.12.12 · 개발 보존본 11.0.0**  
[전체 버전 기록](CHANGELOG.md) · [V11 소스](SatelliteStudioV11/) · [실행 및 빌드 안내](SatelliteStudioV11/README.md) · [검증 결과와 한계](docs/releases/SatelliteStudio-v11-QA.md) · [원본 ZIP](resources/SatelliteStudio-v11.0.0-Full-Resources.zip)

## V11의 주요 변경

- 관측망이 끊겨 값을 구할 수 없는 칸과 실제 변위가 0인 칸을 구분합니다.
- 현장·위성 자료를 함께 회귀 분석할 때 두 자료가 공유하는 관측일만 사용합니다.
- 입력 검사와 설정을 나란히 표시하고 기울기 분석, 저장 후 종료, 폴더 선택과 한국어·영어·일본어 전환을 보완했습니다.

12월 12일 설치본 시험에서 15회 실행에 걸쳐 반복 포함 180개 항목을 확인했습니다. 실측과 위성 자료 805쌍은 기존 입력의 대응을 다시 확인한 수치입니다. NISAR 실자료 전 과정은 검증이 남아 있습니다.

## 소스와 버전 구분

`SatelliteStudioV11/launcher.py`가 V11의 시작점입니다. 내부의 `satellite_studio_v4` 모듈 이름은 호환성을 위해 유지했습니다. 루트의 `SatelliteStudioV4/`는 앞서 보관한 별도 버전입니다. V9의 일반인 모드 실험과 채팅 연동 버전은 서로 다른 개발 경로입니다.

원본 ZIP의 SHA-256은 `f6f12ccc75bc67c72d89556446b5bdb9aee2cd87d8350b7ce6bacee449c8c1ad`입니다. 설치 프로그램과 분석 현장의 원시 관측 파일은 이번 커밋에 포함하지 않았습니다. 외부 배포 전 제3자 라이선스와 이미지의 사용 조건을 확인하세요.

---

## 보존 문서 · 2026년 10월

### Satellite Studio V4

**위성 자료 검색부터 InSAR 해석, 공간분석, 결과 탐색까지 하나의 연구 작업 공간에서.**

![V4](https://img.shields.io/badge/Release-V4-16324F) ![Internal version](https://img.shields.io/badge/Source-4.0.6-007F86) ![Platform](https://img.shields.io/badge/Platform-Windows_x64-4567A9) ![Python](https://img.shields.io/badge/App-Python_3.12-3776AB)

[English](docs/README.en.md) · [日本語](docs/README.ja.md) · [빠른 시작](docs/QUICKSTART.md) · [V4 업데이트](docs/RELEASE-v4.md) · [리소스 다운로드](resources/SatelliteStudio-v4.0-Full-Resources.zip)

> **2026-10-12 · V4 리소스 코드 업데이트**  
> OneDrive 바탕화면의 V4 리소스 패키지를 비공개 저장소에 반영했습니다. 배포 파일명은 `v4.0`, 포함된 시작 화면과 설치 설정의 내부 버전은 `4.0.6`입니다. 이 저장소에는 편집 가능한 코드·리소스·빌드 설정·문서를 제공합니다.

## V4에서 달라진 작업 흐름

```text
자료검색 → 데이터 인풋 → 검사 · MintPy 검증 → 해석
                                            ↓
최근 작업물 ← 저장된 해석 결과 ← 결과보기 · 2D / 3D / 시계열
                                            ↓
                     공간분석 · 구역 팔레트 / SKATER / 침하판 / Moran
```

| 작업 | V4에 포함된 기능 |
|---|---|
| 자료와 입력 | ASF·ASTER 자료검색, 통합 InSAR 입력, NISAR 입력·검사 관련 코드 |
| 분석과 지형 | 별도 MintPy 엔진 연결·검수, ASC/DESC 정렬과 East/Up 결합, ASTER 지형 통합 |
| 공간분석 | 구역 팔레트, SKATER 군집, 가변 반경 침하판 배치·피복, Moran 공간통계 |
| 결과 탐색 | 2D 지도, DEM 기반 3D 지형, 지점·그룹 시계열, 영역 통계, 집중 보기 |
| 내보내기 | PNG·CSV·GeoTIFF, Google Earth용 범위 KML/KMZ, 침하판 시계열 비교 |
| 사용성 | 한국어·영어 전환, 결과 도구창, 최근 작업물과 프로젝트 관리, 종료·취소 처리 |

## 소스를 지도처럼 살펴보기

![V4 Source Atlas](SatelliteStudioV4/docs/visual-source-atlas-overview.png)

![소스 탐색 상세](SatelliteStudioV4/docs/visual-source-atlas-code.png)

리소스 패키지에 포함된 소스 탐색 화면입니다. `build_visual.py`로 독립 HTML 소스 탐색기를 만들 수 있습니다. 정적 코드 연결을 탐색하는 화면이며 실행형 노드 파이프라인이나 전체 런타임 추적을 의미하지 않습니다.

## 편집 가능한 리소스 코드

```text
SatelliteStudioV4/
├── launcher.py            앱 시작점
├── satellite_studio_v4/   앱 · 입력 · 해석 · 공간분석 · 결과보기
├── engine_bridge/         외부 엔진 연결
├── assets/                화면 리소스와 출처 정보
├── docs/                  가이드 · 릴리스 기록 · 검토 자료
├── requirements-build.txt 빌드 환경 패키지 목록
└── Source-Manifest.json   원본 파일별 SHA-256
resources/
└── SatelliteStudio-v4.0-Full-Resources.zip
```

원본 패키지의 **응용 Python 코드 177개 / 전체 Python 파일 184개**를 보존했습니다. 앱 보호용 `.pyd` 파일은 포함되지 않으며, 외부 라이브러리의 네이티브 확장은 별도입니다. EXE 및 설치 프로그램은 이번 코드 업로드에 포함하지 않았습니다.

## 시작하기

Windows에서 앱은 **Python 3.12**, MintPy 엔진은 별도 **Python 3.11** 환경을 사용합니다.

```powershell
cd SatelliteStudioV4
python -m pip install -r requirements-build.txt
python launcher.py
```

환경별 GIS/Qt 의존성이 필요합니다. 엔진 및 도움말에서 외부 MintPy 환경을 연결하고 검수한 뒤 해석하세요. [빠른 시작](docs/QUICKSTART.md)과 [원본 가이드](SatelliteStudioV4/Guide-v4.html)를 함께 참고할 수 있습니다. 원본 가이드의 6개 목차 설명은 이전 기록이며, 후속 릴리스 문서는 7개 목차를 기준으로 합니다.

## 결과를 읽을 때

- 단일 궤도 LOS는 시선 방향 변위입니다. 수직 추정은 수평변위 0, ASC+DESC의 East/Up 결합은 N=0 가정을 사용합니다.
- 지형 높이, 변위, 표시 배율은 서로 다른 값입니다. 재표본화한 격자 간격은 센서 해상도를 높이지 않습니다.
- 해석 결과 파일은 보존되지만 팔레트·SKATER·침하판·Moran의 현재 편집 상태는 세션 메모리에 유지됩니다. 필요한 결과를 직접 내보내세요.
- 포함된 과거 검증 문서는 당시 입력·범위·조건에 대한 기록입니다. 이번 업로드를 새로운 실측 정확도 검증으로 제시하지 않습니다.

## 업데이트 기록과 출처

[V4 업데이트](docs/RELEASE-v4.md) · [배포 및 무결성](docs/DISTRIBUTION.md) · [이전 Prototype 0.5.2 기록](docs/RELEASE-v0.5.2.md) · [초기 README](docs/archive/README-0.1.0.md)

소스·리소스는 제공된 V4 ZIP에서 가져왔습니다. 원본 릴리스 문서와 타사 라이선스·출처 표기는 그대로 보존했습니다. 저장소의 비공개 설정은 코드 사용권을 새로 부여하는 라이선스가 아닙니다.

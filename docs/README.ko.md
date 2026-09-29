# Satellite Studio

**InSAR·달 지형·열 자료 연구 환경 · Prototype 0.5.2**

[English](../README.md) · [日本語](README.ja.md) · [시작 안내](QUICKSTART.md)

Satellite Studio는 프로그램 안에서 위성 자료를 검색·다운로드하고, 입력자료를 검사한 뒤 분석과 결과 확인으로 이어가는 프로젝트 기반 데스크톱 프로그램입니다. InSAR는 외부 MintPy 엔진과 연결하고, Lunar / ODE는 달의 지형·열 자료를 별도 작업 공간에서 다룹니다.

## 작업 흐름

**프로젝트 생성 → 자료 검색·다운로드 → 입력 검사·범위 선택 → 분석 → 결과 비교·내보내기**

InSAR에서는 ASF Vertex와 native search로 자료와 SBAS stack을 찾고, 사용자가 설정한 조건으로 지원되는 HyP3 간섭쌍 처리를 요청합니다. 서버의 처리 상태와 이 PC의 다운로드 상태를 구분해 표시합니다. 내려받은 자료는 Data Input에서 검사하고, MintPy validation을 거쳐 분석합니다.

Results Viewer에서는 2D 지도, 픽셀 시계열, DEM 기반 GPU 3D 지형과 메타데이터를 확인합니다. PNG·시계열 CSV·GeoTIFF를 내보낼 수 있습니다. 첨부 화면에는 MintPy 1.6.4의 70개 도구가 연결되어 있으며, 실제 도구 목록은 연결한 엔진에 따라 달라집니다.

Lunar / ODE에서는 지원되는 LOLA·SLDEM2015·Diviner GHRM 자료를 검색하고, 수치자료와 label을 함께 내려받습니다. 달 좌표계와 단위를 확인한 뒤 지형·열 분석, 단면, 영역 비교 및 연구 메모를 프로젝트별로 관리합니다. Native search는 지원되는 공식 PDS/MIT catalog를 사용하며, ODE 전체 검색 API와 동일한 범위라고 주장하지 않습니다.

## 0.5.2 화면 구성

| 영역 | 내용 |
|---|---|
| Start screen | InSAR / Lunar 선택, 프로젝트 생성, 최근 프로젝트 |
| Data Research | 자료 검색, 원격 처리 요청, 처리 이력, 로컬 다운로드 |
| Data Input | 파일 검사, AOI 선택, 분석 설정, 준비 상태 확인 |
| Results | 2D·시계열·3D·메타데이터, 결과 저장 |
| Appearance | Dark mode / White mode |
| Visual Scripting | 코드 파일·클래스·함수·정적 연결을 탐색하는 오프라인 HTML |

## 해석할 때 구분할 것

3D 화면의 DEM 고도와 LOS 변위는 다른 물리량입니다. 선택 가능한 수직 변위는 **수평 변위가 0이라는 가정에 따른 추정치**이며, 화면의 높이·변위 확대배율은 실제 계측값이 아닙니다.

Diviner GHRM은 조건이 정해진 정적 지도입니다. 여러 해의 관측자료를 사용했다는 이유만으로 픽셀별 시간변화 자료로 취급하지 않습니다. Visual Scripting 역시 실행 가능한 노드 편집기가 아니라 읽기 전용 소스 탐색기입니다.

자료 검사 통과나 프로그램 실행 완료는 현장 계측에 대한 과학적 검증을 의미하지 않습니다. 클라우드 동기화·범용 센서 융합·원시 열 자료 보정·열관성 역산은 구현된 기능으로 소개하지 않습니다.

## 파일과 검증 기록

[설치·분석 시작 안내](QUICKSTART.md), [업데이트 설명](RELEASE-v0.5.2.md), [업로드 상태·체크섬](DISTRIBUTION.md)을 참고하세요.

이 소개는 제공된 0.5.2 자료와 화면을 바탕으로 정리했습니다. 포함된 `RELEASE_VALIDATION.json`은 0.3.3 기록이므로 그 시험 결과를 0.5.2의 신규 검증 결과로 옮겨 적지 않았습니다. 이번 저장소 정리에서 분석 알고리즘이나 실행 파일을 새로 빌드하지 않았습니다.

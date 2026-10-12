# V4 빠른 시작

1. 저장소를 받거나 [원본 리소스 ZIP](../resources/SatelliteStudio-v4.0-Full-Resources.zip)을 압축 해제합니다.
2. Windows / Python 3.12에서 `SatelliteStudioV4` 폴더의 `requirements-build.txt`를 설치하고 `python launcher.py`로 실행합니다.
3. 엔진 및 도움말에서 별도의 Python 3.11 MintPy 환경을 연결·검수합니다.
4. 프로젝트를 생성하고 데이터 인풋에서 입력 파일, 궤도, 분석 영역을 확인합니다.
5. 데이터 체크와 MintPy 검증을 마친 뒤 해석을 시작합니다.
6. 결과보기에서 지도·3D·시계열을 확인하고 공간분석을 진행합니다. 필요한 결과는 직접 내보냅니다.

이 저장소의 코드는 EXE처럼 의존성을 내장하지 않습니다. GIS/Qt 환경 구성이 필요합니다. 빌드 목록은 제공된 원본 환경 기록을 보존한 것이며 모든 환경에서 재설치를 검증한 목록은 아닙니다.

원본 사용 안내: [Guide-v4.html](../SatelliteStudioV4/Guide-v4.html) · [상세 HTML 안내](../SatelliteStudioV4/docs/NEXT_USER_GUIDE.html). GitHub에서 HTML은 소스로 표시될 수 있으므로 다운로드해 브라우저에서 여세요.

MintPy 결과는 프로젝트의 analysis 폴더에 남습니다. 공간분석의 현재 편집 상태는 종료 시 초기화될 수 있으므로 PNG·CSV·GeoTIFF 등 필요한 결과를 내보내세요. 과학적 가정과 자료 품질을 확인한 뒤 결과를 해석합니다.

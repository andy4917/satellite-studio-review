# 구성 요소 출처

로컬 Windows 백엔드의 관리형 라이브러리는 `packages.lock.json`의 버전을 사용한다. ExcelDataReader 3.9.0, NetTopologySuite 2.6.0, MaxRev.Gdal.Core와 MaxRev.Gdal.WindowsRuntime.Minimal 3.13.4.708, PureHDF 2.2.0이 포함된다. 패키지 저장소에 명시된 고지를 동봉했다.

- [ExcelDataReader 원문](https://github.com/ExcelDataReader/ExcelDataReader/blob/f3343f5524518923bdeb4801e5003c0417fd35f3/LICENSE)과 [포함한 사본](ExcelDataReader.md)
- [NetTopologySuite 원문](https://github.com/NetTopologySuite/NetTopologySuite/blob/97d26b92586448b52d5a4f0c060217f94f882c75/License.md)과 [포함한 사본](NetTopologySuite.md)
- [gdal.netcore 원문](https://github.com/MaxRev-Dev/gdal.netcore/blob/c2e2f8239991a0b9c9a4dc2bf1f839881a74f1bc/LICENSE)과 [포함한 사본](gdal.netcore.md)
- [PureHDF 원문](https://github.com/Apollo3zehn/PureHDF/blob/c2cea464ad2a6649258ab14c8d798cb6239b9e1e/LICENSE.md)과 [포함한 사본](PureHDF.md)

로컬 색인에는 Windows의 `winsqlite3.dll`을 사용한다. SQLite 엔진이나 별도 서비스는 설치하지 않는다.

- [Microsoft.Data.Sqlite.Core 10.0.16](https://www.nuget.org/packages/Microsoft.Data.Sqlite.Core/10.0.16) · [MIT 원문](https://github.com/dotnet/dotnet/blob/70751fcf866e05a69b085a8d9e233b5da81aef80/src/efcore/LICENSE.txt). 배포본의 `notices/DotNet-LICENSE.TXT`와 고지가 같다.
- [SQLitePCLRaw.bundle_winsqlite3 2.1.11](https://www.nuget.org/packages/SQLitePCLRaw.bundle_winsqlite3/2.1.11), [SQLitePCLRaw.provider.winsqlite3 2.1.11](https://www.nuget.org/packages/SQLitePCLRaw.provider.winsqlite3/2.1.11), [SQLitePCLRaw.core 2.1.14](https://www.nuget.org/packages/SQLitePCLRaw.core/2.1.14) · Eric Sink · [Apache License 2.0](SQLitePCLRaw.txt).

독립 실행 폴더에는 .NET 런타임 패키지의 LICENSE, THIRD-PARTY-NOTICES를 각각 `notices/DotNet-LICENSE.TXT`, `notices/DotNet-THIRD-PARTY-NOTICES.TXT`로 둔다. GDAL/OGR 고지는 `engine/LICENSE.TXT`다.

데스크톱 앱이 포함된 패키지만 Windows Desktop 런타임과 WebView2 SDK를 사용한다. 해당 고지는 `notices/WindowsDesktop-LICENSE`, `notices/WebView2-LICENSE.txt`, `notices/WebView2-NOTICE.txt`에 있다. WebView2 브라우저 런타임은 PC에 설치된 버전을 사용한다. React, React DOM, Scheduler, Zustand, Lucide, Pretendard의 라이선스는 `desktop/ui/package-lock.json`과 일치하는 패키지에서 가져와 `notices/ui`에 이름과 버전별로 넣는다.

`engine/Python`에는 백그라운드 작업자와 과학 계산 보조 파일 12개가 있다. [MintPy 라이선스 고지](MintPy-LICENSE.txt)를 동봉했다. `src/Studio.MintPy/Python/Origins.props`는 원본 경로와 현재 파일의 SHA-256을 기록한다. 작업자 전용으로 변경한 `studio_nisar/gunw.py`와 `prep_nisar.py`는 변경 전 지문도 기록한다. MintPy, Python 인터프리터와 별도 분석 환경은 포함하지 않는다. NISAR 준비 코드는 원본 V11의 [출처 표시](https://github.com/ruchio3480/satellite-studio/tree/4b74bc7b164c6ac3f52a61a6ae21b0fe0b6ce9e3/SatelliteStudioV11/docs)를 유지한다.

위성자료 화면의 해안선, 경계, 도시는 [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/) 5.1.2의 1:1,000만 자료에서 만들었다. 퍼블릭 도메인이며, 만든 파일은 `desktop/ui/src/data/places.json`이다.

지도의 우리나라 땅 이름은 [GeoNames](https://www.geonames.org)의 KR 자료에서 골라 다듬었다. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)이며, 만든 파일은 `desktop/ui/src/data/names.json`이다.

배경 지도는 사용자가 켜면 [EOX::Maps](https://maps.eox.at/)에서 Terrain Light와 Overlay를 받습니다. 지도 데이터는 © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors ([ODbL](https://opendatacommons.org/licenses/odbl/))와 [기타 제공자](https://maps.eox.at/#data), [Natural Earth](https://www.naturalearthdata.com/)에서 왔습니다. 렌더링은 © [EOX](https://eox.at/)입니다. 지도를 표시할 때 밝기와 색을 조정합니다.

이 묶음은 개발과 검증을 위한 로컬 사본이다. 원본 프로젝트와 외부 구성 요소의 재배포 조건을 이 파일에서 결정하지 않는다.

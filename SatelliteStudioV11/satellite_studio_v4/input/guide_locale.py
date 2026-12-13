"""Offline bilingual guide for the current application workflows."""
import html

SECTIONS = [
('language','언어와 화면','Language and display',
 '도움말 → 언어에서 한국어 또는 English를 선택합니다. 시작 화면 오른쪽 위에서도 선택할 수 있습니다. 설정은 다음 실행에도 유지됩니다. 파일명·프로젝트 이름·경로·데이터셋 식별자·단위는 원래 표기를 사용합니다. 오른쪽 위에서 다크 모드와 화이트 모드를 전환할 수 있습니다.',
 'Choose Help → Language → 한국어 or English. A selector is also available at the upper right of the start screen. The preference persists across restarts. Filenames, project names, paths, dataset identifiers and units retain their original notation. Use the upper-right theme selector for dark or white mode.'),
('projects','프로젝트와 저장','Projects and saving',
 '시작 화면에서 InSAR 또는 NISAR를 선택하고 프로젝트 이름과 저장 위치를 지정합니다. 최근 프로젝트는 두 번 클릭해 엽니다. 우클릭 메뉴로 폴더 열기, 목록 삭제, 전체 비우기를 할 수 있으며 목록 삭제는 실제 파일을 지우지 않습니다. 같은 저장 위치에서 파일·폴더 이름을 바꾸면 최근 목록이 갱신됩니다. 다른 곳으로 이동한 파일은 위치 다시 연결을 사용하세요. 파일 → 다른 이름으로 저장(Ctrl+Shift+S)은 프로젝트 내부의 자료·설정·분석 결과를 새 폴더에 복사하고 사본을 엽니다. 외부 데이터는 기존 경로를 참조합니다. 분석·다운로드가 끝난 뒤 저장하세요.',
 'Select InSAR or NISAR on the start screen, then enter a project name and destination. Double-click a recent project to open it. Right-click to open its folder, remove its recent entry or clear the list; this does not delete files. Renames in the same storage location update the recent list. Use Relink file for a project moved elsewhere. File → Save As (Ctrl+Shift+S) copies internal data, settings and results into a new project folder and opens the copy. External data remains linked to its original location. Wait for analysis/downloads to finish before copying.'),
('engine','MintPy 엔진','MintPy engine',
 '엔진 및 도움말에서 기존 MintPy Python 실행파일을 선택하고 연결합니다. 새 엔진은 별도 환경에 설치합니다. 데이터 입력은 일반적인 처리 순서를 제공하며, MintPy 도구에서는 개별 도구와 고급 옵션을 사용할 수 있습니다. 필요한 옵션·자료와 실행 인수를 확인하세요. 메모리 할당량은 MintPy 설정입니다.',
 'Select and connect an existing MintPy Python executable in Engine & Help. A new engine installs into a separate environment. Data Input provides the common workflow; MintPy Tools exposes individual tools and advanced options. Check required data, options and command arguments. The memory budget is a MintPy setting.'),
('search','ASF 검색과 구역 선택','ASF search and area selection',
 '자료 검색에서 ASF Vertex에 연결하고 Earthdata로 로그인합니다. 구역·기간·궤도·편파·제품 필터를 확인합니다. OSM 지도에서 구역 선택을 켜고 드래그하여 관심 영역을 저장하세요. InSAR에서는 SBAS 간섭쌍을 미리 확인한 뒤 처리 요청을 보냅니다. 요청은 ASF 크레딧을 사용할 수 있고 앱을 닫아도 서버 작업은 계속됩니다. 완료된 결과를 다운로드하고 압축 해제한 폴더를 입력에 연결하세요. 원본 SLC에는 MintPy 이전의 간섭도 전처리가 필요합니다.',
 'Connect to ASF Vertex from Data Research and sign in with Earthdata. Check area, dates, track, polarization and product filters. Enable area selection on the OSM map and drag to save an area of interest. For InSAR, preview SBAS pairs before submitting processing jobs. Jobs may use ASF credits and continue on the server after the app closes. Download completed results, extract them and connect the folder to Data Input. Raw SLC needs interferogram preprocessing before MintPy.'),
('insar','InSAR 입력과 분석','InSAR input and analysis',
 '데이터 입력에서 전처리된 입력 폴더를 지정하고 데이터 확인을 실행합니다. 파일 구조·관측일·공간 범위와 기선 정보를 확인한 뒤 구역과 기준 날짜, 필요한 보정 옵션을 설정합니다. 준비 상태가 확인되면 분석 시작을 누릅니다. 결과는 새 분석 폴더에 저장됩니다. 변위는 위성 시선 방향의 상대 변위입니다. 수직 침하로 해석하려면 화면에 명시된 추가 가정을 검토해야 합니다.',
 'Choose a preprocessed input folder and run Check Data. Review structure, acquisition dates, extent and baselines, then set the area, reference date and required corrections. Start Analysis when the readiness checks pass. Results are written to a new analysis folder. Displacement is relative motion along the satellite line of sight. Interpreting it as vertical subsidence requires the additional assumptions explicitly shown in the interface.'),
('nisar','NISAR 제품 검사','NISAR product inspection',
 'NISAR 자료 검색에서 GUNW 또는 SME2와 날짜·궤도를 선택해 검색하고 다운로드합니다. 데이터 입력에 파일이나 폴더를 추가하면 내부 구조로 제품을 판별합니다. 같은 제품·궤도·프레임·격자의 자료를 사용하세요. GUNW와 SME2는 별도 입력 묶음으로 분석합니다. 제품에 맞는 설정 탭과 실행 버튼이 활성화됩니다.',
 'Search and download GUNW or SME2 in NISAR Data Research using dates and track filters. Add files or a folder in Data Input; product detection checks internal structure. Use compatible products with matching track, frame and grid. Analyze GUNW and SME2 as separate input groups. The corresponding settings and run button become available after inspection.'),
('gunw','GUNW 변위','GUNW displacement',
 '연결된 관측 날짜가 3개 이상인 GUNW 묶음, 선택한 구역, MintPy Python과 실제 타원체고 DEM이 필요합니다. 전리권·대류권·고체지구조석 보정 선택을 확인하고 MintPy 시작을 누르세요. 보정 전·후 결과를 비교할 수 있습니다. DEM 잔차 추정에는 관측 6개 이상과 기준선 독립성 검사가 필요합니다. 관측 수가 적은 결과를 장기간 변위 검증으로 해석하지 마세요.',
 'GUNW requires at least three connected acquisition dates, a selected area, MintPy Python and an actual ellipsoidal-height DEM. Review ionosphere, troposphere and solid Earth tide correction choices, then start MintPy. Corrected and uncorrected results are available for comparison. DEM residual estimation requires at least six acquisitions and a baseline independence check. A short series does not establish long-term displacement accuracy.'),
('sme2','SME2 표층수분','SME2 surface moisture',
 'SME2 파일 검사가 끝나면 권장 품질 조건을 확인하고 SME2 시작을 누릅니다. 날짜별 표층 체적수분율과 유효 격자 통계, 마지막−첫 관측 변화량을 저장합니다. 수분은 표층 값이며 사면 토양 내부 수분량과 같지 않습니다. 원본 약 200 m 격자의 관측 해상도를 화면 확대가 높이지 않습니다. 제품의 잠정 상태와 품질 플래그를 함께 확인하세요.',
 'After SME2 inspection, review the recommended quality setting and start SME2. Outputs include surface volumetric moisture by date, valid-cell statistics and last-minus-first changes. These are surface measurements, not internal slope soil moisture. Zooming does not increase the observational resolution of the native approximately 200 m grid. Review provisional product status and quality flags.'),
('view','2D·3D와 지점 시계열','2D, 3D and point time series',
 '결과 보기에서 결과 파일·데이터셋·날짜를 선택합니다. 2D 자유 보기에서는 드래그 이동, 휠 확대·축소, 격자 선택을 사용할 수 있습니다. OSM은 원본 좌표를 변환해 겹친 위치 참고 배경이며 관측일의 위성 영상이 아닙니다. 주황선은 데이터 범위입니다. 지점 값과 시계열은 원본 격자에서 읽습니다. 시계열 CSV와 그림을 저장할 수 있습니다. 별도 창 보기·화면 확대 후에는 닫기 또는 복귀 버튼으로 돌아옵니다. 3D는 실제 DEM이 있으면 지형 위에 표시하고, 없으면 측정값 표면으로 표시합니다. 표시 배율은 원본 값을 바꾸지 않습니다.',
 'Choose the result file, dataset and date in Results Viewer. The free 2D view supports drag-to-pan, wheel zoom and cell selection. OSM is a location reference with coordinates transformed from the source; it is not satellite imagery from the acquisition date. The orange outline marks data extent. Point values and time series are read from native cells. Export time-series CSV and figures as needed. Close a floating window or use Return after expansion. 3D drapes results on an actual DEM when supplied; otherwise it is labelled a measurement surface. Display exaggeration does not alter source values.'),
('spatial','공간분석 자료와 기간','Spatial inputs and periods',
 '공간분석에서 현재 결과 연결 후 데이터 확인을 실행합니다. 결과·마스크·품질 파일은 같은 처리 작업과 격자에 맞아야 합니다. 현재 지도, 기간 변위(종료−시작), 기간 속도(실제 날짜를 사용한 선형 추세)를 선택할 수 있습니다. 전체·부분 기간, 시작·종료일, 제외 날짜, 최소 관측 수를 확인합니다. 유효 격자 수와 적용된 마스크가 달라지면 분석 대상도 달라집니다. 과거 값과 비교할 때는 결과 데이터·기간·마스크·이웃·가중치 조건을 함께 맞추세요.',
 'In Spatial, connect the current result and run Check Data. Result, mask and quality files must match the processing run and grid. Choose the selected map, period displacement (end−start) or period velocity (linear trend using actual dates). Review full/partial period, endpoints, excluded dates and minimum observations. Different masks and valid-cell counts change the analysis support. Compare prior values only after matching data, period, masks, neighbour definition and weights.'),
('moran','Moran 분석과 해석','Moran analysis and interpretation',
 '전체 Moran I는 전체 공간 연관성, 거리·방향별 Moran I는 거리 구간별 연관성, LISA는 지점별 군집과 이상값을 나타냅니다. 이변량·국소 이변량 분석, 고유벡터, 시간별 Moran I, LISA 전이, 조건부 블록 순열, 가중치 민감도는 각 방법 설명의 자료와 가정을 확인하세요. 상하좌우·대각선·원형·정방형 이웃, 독립 링·누적 구간, 동일·행 표준화 가중치를 선택할 수 있습니다. 순열 횟수·시드·검정 방향·다중검정 보정을 기록하세요. 강한 공간 연관성이 원인이나 안전성을 직접 증명하지 않으며, 반감거리를 최적 계측 간격으로 단정하지 않습니다.',
 'Global Moran I describes overall spatial association; distance/directional Moran I describes association across distance bands; LISA identifies local clusters and outliers. Review required data and assumptions for bivariate/local bivariate analysis, eigenvectors, Moran I over time, LISA transitions, conditional block permutations and weight sensitivity. Choose orthogonal/diagonal/circular/square neighbours, independent rings or cumulative bands, and binary or row-standardized weights. Record permutations, seed, test tail and multiple-testing correction. Strong spatial association does not by itself establish causality or safety, and a half-decay distance is not automatically an optimal monitoring interval.'),
('troubleshooting','결과 확인과 오류','Results and troubleshooting',
 '지도·그래프·표와 검사/결과 안내에서 값·단위·유효 격자·가정을 함께 확인하고 결과 저장을 사용하세요. 지점별 군집의 높고 낮음은 숫자 기준이므로 LOS 부호와 침하 방향을 따로 검토합니다. 격자 불일치는 같은 작업의 파일을 연결해 해결하며 임의 리샘플링으로 숨기지 않습니다. 연결망이 너무 크면 거리 반경이나 분석 범위를 줄이세요. 실패 시 처리 로그와 기록된 입력·옵션을 확인하세요. 외부 ASF 웹페이지와 엔진이 작성한 원문 로그·명령 이름은 제공처 표기를 따릅니다.',
 'Review maps, graphs, tables and the check/result guide together with values, units, valid support and assumptions, then save the results. Local high/low labels refer to numeric values; consider LOS sign and subsidence direction separately. Resolve grid mismatches by selecting files from the same run rather than hiding them through implicit resampling. Reduce radius or extent if a graph is too large. On failure, inspect processing logs and recorded inputs/options. External ASF pages and original engine logs/command names retain their provider notation.')
]

def embed(soup):
    from bs4 import BeautifulSoup
    content='<section id="current-guide"><div class="guide-language"><label>Language / 언어 <select id="guide-language"><option value="ko">한국어</option><option value="en">English</option></select></label></div>'
    for lang,title in [('ko','Satellite Studio 2.0 사용 안내서'),('en','Satellite Studio 2.0 User Guide')]:
        content+=f'<article data-guide-language="{lang}"><h1>{title}</h1><div class="guide-index">'
        for key,ko,en,body_ko,body_en in SECTIONS:content+=f'<a href="#{key}-{lang}">{html.escape(ko if lang=="ko" else en)}</a> '
        content+='</div>'
        for key,ko,en,body_ko,body_en in SECTIONS:
            content+=f'<section id="{key}-{lang}"><h2>{html.escape(ko if lang=="ko" else en)}</h2><p>{html.escape(body_ko if lang=="ko" else body_en)}</p></section>'
        content+='</article>'
    content+='</section>'
    soup.main.insert(0,BeautifulSoup(content,'html.parser').section)
    style=soup.new_tag('style');style.string='body>nav,body>a.skip{display:none!important} main{margin-left:0!important}main>:not(#current-guide){display:none!important}.guide-language{position:sticky;top:0;background:#10243b;padding:16px;z-index:20;color:white}.guide-language select{margin-left:12px;padding:8px;font:inherit}.guide-index{display:flex;flex-wrap:wrap;gap:12px;margin:20px 0}.guide-index a{padding:8px 12px;border:1px solid #8ca1b9}#current-guide article{max-width:1080px;margin:auto}#current-guide p{line-height:1.9}[data-guide-language][hidden]{display:none!important}'
    soup.head.append(style)
    script=soup.new_tag('script');script.string="""(()=>{const box=document.getElementById('guide-language');function set(lang){if(!['ko','en'].includes(lang))lang='ko';document.documentElement.lang=lang;box.value=lang;document.querySelectorAll('[data-guide-language]').forEach(x=>x.hidden=x.dataset.guideLanguage!==lang);try{localStorage.setItem('studio-language',lang)}catch(e){}}let initial=new URLSearchParams(location.search).get('lang');if(!initial){try{initial=localStorage.getItem('studio-language')}catch(e){}}set(initial||'ko');box.addEventListener('change',()=>set(box.value));})();"""
    soup.body.append(script)

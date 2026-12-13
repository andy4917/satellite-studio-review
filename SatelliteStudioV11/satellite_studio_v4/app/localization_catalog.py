"""Reviewed V4 presentation strings. Keep identifiers and user data literal."""

KO_EN = {'분석결과 저장': 'Save analysis result',
 'MintPy 기준 격자 표시': 'Show MintPy reference pixel',
 '분석결과 관리': 'Analysis result manager',
 '결과 관리 닫기': 'Close result manager',
 '결과 열기': 'Open result',
 '선택 삭제': 'Delete selected',
 '분석결과 삭제': 'Delete analysis results',
 '결과를 두 번 클릭하면 열립니다. Ctrl/Shift로 여러 결과를 선택할 수 있습니다.': 'Double-click to open a result. Use Ctrl/Shift to select multiple results.',
 '분석 파일 내보내기': 'Export analysis files',
 '분석결과 저장 완료 · 공간분석 결과에서 선택할 수 있습니다.': 'Analysis result saved · select it in Spatial results.',
 '자료검색': 'Data research',
 '데이터 인풋': 'Data input',
 '최근 작업물': 'Recent work',
 '공간분석': 'Spatial analysis',
 '결과보기': 'Results',
 '엔진 및 도움말': 'Engine and help',
 'InSAR 입력': 'InSAR input',
 'ASTER / 지형': 'ASTER / terrain',
 'ASC + DESC 결합': 'ASC + DESC combination',
 'MintPy 도구': 'MintPy tools',
 'Moran · 공간통계': 'Moran · spatial statistics',
 'SKATER · 실측값 데이터 배치': 'SKATER · settlement plate placement',
 '실측값 데이터 입력': 'Settlement plate data input',
 '집중 보기': 'Focus view',
 '집중 보기 종료': 'Exit focus view',
 '폴더 하나로 시작하세요. 데이터 체크로 자료 형식과 궤도를 확인하고, MintPy에서 실행 가능 여부를 검증합니다.': 'Start with one folder. Check the data '
                                                                     'format and orbit, then validate '
                                                                     'processing with MintPy.',
 '01   입력 자료': '01   Input data',
 '간섭쌍 폴더': 'Interferogram folder',
 '궤도 방향 · 데이터 체크 후 표시': 'Orbit direction · shown after data check',
 '02   데이터 확인 → 엔진 검증 → 해석': '02   Data check → engine validation → analysis',
 '전체 검사 보고서': 'Full check report',
 '검사 중단': 'Stop check',
 '03   분석 영역': '03   Analysis area',
 '지도에서 영역 선택': 'Select area on map',
 '선택 영역 지우기': 'Clear selected area',
 '분석 설정 펼치기': 'Show analysis settings',
 '분석 설정': 'Analysis settings',
 '기준 날짜': 'Reference date',
 '마지막 단계': 'Last step',
 '메모리': 'Memory',
 '일관성 임계값': 'Coherence threshold',
 '추가 설정': 'Additional settings',
 '간섭쌍 폴더를 선택하고 데이터 체크를 실행하세요.': 'Select an interferogram folder and run the data check.',
 '전처리 간섭쌍 폴더 선택': 'Select preprocessed interferogram folder',
 '1  데이터 체크': '1  Data check',
 '2  MintPy 검증': '2  MintPy validation',
 '3  해석 시작': '3  Start analysis',
 '실행 진행 상황은 화면 아래에서 확인할 수 있습니다.': 'Processing progress is shown at the bottom of the screen.',
 '아래 오류 원문과 관련 폴더를 확인하세요.': 'Check the original error and related folder below.',
 '해석 진행 중': 'Analysis in progress',
 'MintPy 엔진 검증 중': 'Validating the MintPy engine',
 '분석 자료 준비 중': 'Preparing analysis data',
 '선택한 영역과 설정으로 입력 자료를 준비합니다.': 'Preparing input data with the selected area and settings.',
 '데이터 체크에서 단일 ASC 또는 DESC 궤도를 확인해야 합니다.': 'The data check must identify a single ASC or DESC orbit.',
 'ASC / DESC 혼합 · 궤도별 폴더를 선택하세요': 'Mixed ASC / DESC · select a folder for one orbit',
 '데이터 검사 중': 'Checking data',
 '간섭쌍, 좌표 격자와 관측 날짜 연결 상태를 확인합니다.': 'Checking interferograms, coordinate grids, and the acquisition-date '
                                    'network.',
 'ASC · 상승궤도': 'ASC · ascending orbit',
 'DESC · 하강궤도': 'DESC · descending orbit',
 '해석 실행 중 오류가 발생했습니다': 'An error occurred during analysis',
 '아래 엔진 오류와 실행 폴더를 확인하세요. 전체 로그도 열 수 있습니다.': 'Check the engine error and run folder below. The full log is '
                                             'also available.',
 '입력 경로와 검사 원문을 확인한 뒤 데이터 체크를 다시 실행하세요.': 'Check the input path and original findings, then run the data '
                                          'check again.',
 'MintPy 엔진 검증을 완료하지 못했습니다': 'MintPy engine validation did not complete',
 '실패한 단계와 엔진 오류를 아래에서 확인하세요. 설정은 자동으로 완화하지 않습니다.': 'Review the failed step and engine error below. Settings '
                                                   'are not relaxed automatically.',
 '궤도 미확인': 'Orbit unconfirmed',
 '데이터 검사를 완료하지 못했습니다': 'Data check did not complete',
 '검사가 중단되었습니다': 'The check was stopped',
 'ASC / DESC가 섞여 있습니다': 'ASC and DESC data are mixed',
 '같은 궤도의 간섭쌍만 포함한 폴더를 선택하고 다시 검사하세요.': 'Select a folder containing interferograms from one orbit and check '
                                       'again.',
 '해석 준비 완료': 'Ready for analysis',
 'MintPy 검증을 통과했습니다. 해석 시작을 누르세요.': 'MintPy validation passed. Select Start analysis.',
 '자료 확인 완료': 'Data check complete',
 '이제 MintPy 검증을 실행하세요.': 'Run MintPy validation next.',
 '엔진 및 도움말에서 엔진을 연결한 뒤 MintPy 검증을 실행하세요.': 'Connect an engine in Engine and help, then run MintPy '
                                           'validation.',
 '입력 자료 확인이 필요합니다': 'Input data need review',
 '아래 검사 내용을 확인하고 해당 자료를 수정한 뒤 다시 검사하세요.': 'Review the findings below, correct the relevant data, and check '
                                          'again.',
 '입력 대기': 'Waiting for input',
 '입력 검사': 'Input check',
 '폴더를 선택한 뒤 데이터 체크를 실행하세요.': 'Select a folder, then run the data check.',
 '대기': 'Waiting',
 '준비 중': 'Preparing',
 '검사 중': 'Checking',
 '완료': 'Complete',
 '확인 필요': 'Review required',
 '실패': 'Failed',
 '추가 확인사항': 'Additional findings',
 '입력 확인': 'Input review',
 '확인사항': 'Findings',
 '검사 정보': 'Check information',
 '검증 오류': 'Validation error',
 '검증 결과': 'Validation result',
 '진행 상황을 확인하는 중…': 'Checking progress…',
 '자료 형식 확인 중': 'Identifying data formats',
 '간섭쌍과 좌표 격자 검사 중': 'Checking interferograms and coordinate grids',
 '기선 검증': 'Baseline validation',
 '날짜 연결망': 'Date Network',
 '활성 날짜 연결망': 'Active acquisition-date network',
 '공간 격자 검사': 'Spatial grid check',
 'MintPy 해석': 'MintPy analysis',
 '실제 해석 실행 로그': 'Actual analysis run log',
 '실제 MintPy 검증 실행 결과': 'Actual MintPy validation result',
 'Studio 데이터 관측 · MintPy 실행 결과 아님': 'Studio data inspection · not a MintPy execution result',
 '해석 실행 실패': 'Analysis execution failed',
 '아래 원문과 관련 파일을 확인하세요.': 'Review the original findings and related files below.',
 '아래 엔진 원문을 확인하세요. 전체 실행 문맥은 화면 아래 로그 표시에서 확인할 수 있습니다.': 'Review the original engine output below. The full '
                                                         'execution context is available in the log at the '
                                                         'bottom.',
 '엔진 원문과 실행 폴더를 확인하세요. 전체 실행 문맥은 화면 아래 로그 표시에서 확인할 수 있습니다.': 'Review the engine output and run folder. The '
                                                             'full execution context is available in the log '
                                                             'at the bottom.',
 '보고서에 특정 파일이 지정되지 않았습니다.': 'The report does not identify a specific file.',
 '할 일': 'Action',
 '검사 원문': 'Original check output',
 '조치 원문': 'Original action text',
 '관련 파일 / 폴더': 'Related files / folders',
 '내 컴퓨터에 저장된 분석 결과': 'Analysis results saved on this computer',
 '새로고침': 'Refresh',
 '프로젝트 · ASC/DESC · 관측 기간 검색': 'Search projects, ASC/DESC, or observation periods',
 '저장된 작업을 찾는 중…': 'Finding saved runs…',
 '저장된 작업물을 선택하세요': 'Select a saved run',
 '처리 상태 미확인': 'Processing status unconfirmed',
 '과학적 품질 미판정': 'Scientific quality not assessed',
 '프로젝트별 결과와 관측 위치를 한곳에서 확인할 수 있습니다.': 'Review project results and observation locations in one place.',
 '범위 맞춤': 'Fit extent',
 '주황선은 잘라낸 결과 래스터의 범위입니다. ASF 원본 장면 전체 범위와 다를 수 있습니다.': 'The orange outline marks the cropped result raster. '
                                                        'It may differ from the full original ASF scene.',
 '배경사진은 위치 참고용이며 해석에 사용된 SAR 관측일 영상이 아닙니다.': 'Background imagery provides location context and is not the '
                                             'SAR acquisition imagery used for analysis.',
 '폴더': 'Folder',
 'KMZ 열기': 'Open KMZ',
 '결과보기  →': 'View results  →',
 '저장된 실행 상태입니다. 출력 파일과 과학적 품질은 각각 확인합니다.': 'This is the recorded run status. Output files and scientific '
                                           'quality are checked separately.',
 '프로젝트에 저장된 품질 기록입니다. 라이브러리가 물리적 정확성을 새로 판정하지 않습니다.': "This is the project's saved quality record. The "
                                                      'library does not independently assess physical '
                                                      'accuracy.',
 '격자 미확인': 'Grid unconfirmed',
 '좌표계 미확인': 'CRS unconfirmed',
 '검색 결과가 없습니다': 'No search results',
 '첫 번째 분석을 시작해 보세요': 'Start your first analysis',
 '데이터 인풋에서 프로젝트를 만들고 해석하면 이곳에 자동으로 쌓입니다.': 'Create and analyze a project in Data input. Its results will '
                                           'appear here automatically.',
 '주황선: 실제 결과 래스터 범위 · ASF 원본 장면 전체 범위와 다를 수 있습니다.': 'Orange outline: actual result raster extent · may '
                                                    'differ from the full ASF scene.',
 '변위 결과와 별도 파일입니다.': 'This is a separate file from the displacement result.',
 '미확인': 'Unconfirmed',
 '해석 대기': 'Waiting for analysis',
 '결과 파일 없음': 'No result file',
 '선택한 결과 파일이 없습니다.': 'The selected result file is missing.',
 '처리 실패 · 기록': 'Processing failed · recorded',
 '처리 완료 · 기록': 'Processing complete · recorded',
 '처리 중 · 기록': 'Processing in progress · recorded',
 '처리 취소 · 기록': 'Processing cancelled · recorded',
 '관측 기간 미확인': 'Observation period unconfirmed',
 '파일 구조 확인': 'File structure checked',
 '파일의 구조·날짜·좌표 메타데이터를 확인했습니다. 처리 완료와 과학적 품질은 별도로 표시합니다.': 'File structure, dates, and coordinate metadata '
                                                          'were checked. Processing completion and '
                                                          'scientific quality are shown separately.',
 '부분 결과 · 실행 상태 확인': 'Partial result · review run status',
 '이 실행은 정상 완료 기록이 아닙니다.': 'This run has no successful completion record.',
 '품질 기록 검토 필요': 'Quality record needs review',
 '공항 품질 부족 · 기록': 'Insufficient airport quality · recorded',
 '상대 LOS 진단 · 기록': 'Relative LOS diagnostic · recorded',
 '프로젝트 확인 필요': 'Project needs review',
 '결과 생성 전': 'No results yet',
 '해석이 완료되고 결과 파일이 저장되면 자동으로 표시됩니다.': 'Results appear automatically after analysis completes and output files '
                                     'are saved.',
 '지점 시계열': 'Point time series',
 '지점 시계열 보기': 'View point time series',
 '파일 · 저장': 'Files · export',
 '도구 열기': 'Open tools',
 '도구 닫기': 'Close tools',
 '자료 · 색상': 'Data · colors',
 '자동': 'Auto',
 '색상 범위': 'Color limits',
 '결합 결과 · 색상': 'Combined result · colors',
 '결과 파일': 'Result file',
 '데이터셋': 'Dataset',
 '색상': 'Colormap',
 '최소': 'Minimum',
 '최대': 'Maximum',
 '최소 · 자동': 'Minimum · auto',
 '최대 · 자동': 'Maximum · auto',
 '행 (0부터)': 'Row (0-based)',
 '열 (0부터)': 'Column (0-based)',
 '입력한 지점 보기': 'View entered point',
 '시계열 그림 저장': 'Export time-series figure',
 '이 지점과 실측값 데이터 비교': 'Compare this point with settlement plates',
 '지도에서 지점을 선택하거나 행·열을 입력하세요. 원본 날짜와 값을 표시합니다.': 'Select a point on the map or enter a row and column. '
                                                'Original dates and values are shown.',
 '결과 파일을 선택하세요.': 'Select a result file.',
 '지도 표시': 'Map display',
 '배경': 'Background',
 '불투명도': 'Opacity',
 '시계열 지점 선택 · 지도/3D 지형에서 데이터 격자를 클릭하세요.': 'Select a time-series point · click a data cell on the map or 3D '
                                          'terrain.',
 '결측': 'Missing',
 '결과 파일 열기': 'Open result file',
 '결과 파일 열기…': 'Open result file…',
 '시계열 파일 열기': 'Open time-series file',
 'ASC + DESC 결합 결과 열기…': 'Open ASC + DESC combined result…',
 '처리 기록 · 메타데이터': 'Processing record · metadata',
 '현재 보기 PNG 저장…': 'Export current view as PNG…',
 '지점 시계열 CSV 저장…': 'Export point time series as CSV…',
 '현재 격자 GeoTIFF 저장…': 'Export current grid as GeoTIFF…',
 'Google Earth용 범위 저장…': 'Export extent for Google Earth…',
 'Google Earth에서 열 범위 저장': 'Save extent to open in Google Earth',
 '현재 보기 PNG 저장': 'Export current view as PNG',
 '선택 지점 CSV 저장': 'Export selected point as CSV',
 '현재 격자 GeoTIFF 저장': 'Export current grid as GeoTIFF',
 '현재 결과 → 공간분석': 'Current result → spatial analysis',
 '현재 시계열 → SKATER': 'Current time series → SKATER',
 '지점 시계열 · 원본 격자': 'Point time series · original grid',
 '관측 날짜': 'Observation date',
 '− 축소': '− Zoom out',
 '+ 확대': '+ Zoom in',
 '수직 U': 'Vertical U',
 '동서 E': 'East–West E',
 '유한한 숫자를 입력하세요.': 'Enter finite numbers.',
 '최소값은 최대값보다 작아야 합니다.': 'The minimum must be less than the maximum.',
 '새 관측값에 적용할 수 없는 색상 범위여서 자동 범위로 전환했습니다.': 'The color limits cannot be applied to the new observation; '
                                           'automatic limits were restored.',
 '색상 2–98 백분위': 'Color percentiles 2–98',
 '사용자 색상 범위': 'Custom color limits',
 '이전 범위를 유지합니다.': 'The previous limits are retained.',
 '분석 결과 래스터 범위. 배경사진과 SAR 관측일은 다를 수 있습니다.': 'Analysis raster extent. Background imagery may have a different '
                                            'date from the SAR acquisition.',
 '현재 결과 그림 저장': 'Export current result figure',
 '선택 지점 시계열 저장': 'Export selected point time series',
 '현재 성분 원본 격자 저장': 'Export original grid for the current component',
 '선택 영역 원본 격자를 읽는 중…': 'Reading original grid cells in the selected area…',
 '결과를 먼저 여세요.': 'Open a result first.',
 '먼저 지도에서 시계열 지점을 선택하세요.': 'Select a time-series point on the map first.',
 '저장할 결합 결과를 먼저 여세요.': 'Open the combined result to export first.',
 '먼저 지도에서 지점을 선택하세요.': 'Select a point on the map first.',
 '실행 중인 SKATER 작업을 먼저 마치세요.': 'Finish the running SKATER task first.',
 '누적 변위 시계열을 먼저 여세요.': 'Open a cumulative displacement time series first.',
 '좌표가 있는 누적 변위 시계열을 선택하세요.': 'Select a georeferenced cumulative displacement time series.',
 '이 시계열은 큽니다. 분석 영역을 줄인 프로젝트를 사용하세요.': 'This time series is large. Use a project with a smaller analysis '
                                       'area.',
 '좌표가 있는 결과를 먼저 여세요.': 'Open a georeferenced result first.',
 '선택 영역에 데이터가 없습니다.': 'The selected area contains no data.',
 '영역이 큽니다. 500만 격자 이하로 나눠 선택하세요.': 'The selected area is large. Select sections with at most 5 million '
                                   'cells.',
 '현재 지도·영역 통계에 별도 품질 마스크를 적용하지 않았습니다.': 'No separate quality mask has been applied to the current map or '
                                        'area statistics.',
 '품질 마스크 자동 적용 없음 · 분석 전 유효 영역을 확인하세요.': 'No automatic quality masking · review valid coverage before '
                                         'analysis.',
 '지도 시점 갱신 후 영역을 다시 선택하세요.': 'Select the area again after the map observation updates.',
 '선택 영역에 유효한 관측값이 없습니다.': 'The selected area contains no valid observations.',
 '별도 품질 마스크 미적용': 'No separate quality mask applied',
 '사분면 분류 (유의성은 p값 별도)': 'Quadrant classification (significance assessed separately by p-value)',
 '실측값 데이터 · InSAR 시계열 비교': 'Settlement plates · InSAR time-series comparison',
 '실측값 데이터 CSV 열기': 'Open settlement plate CSV',
 '비교 CSV 저장': 'Export comparison CSV',
 '결과보기에서 비교할 InSAR 격자를 선택하세요.': 'Select an InSAR cell in Results to compare.',
 'CSV: gauge_id, date, ground_mm · 선택 열 is_actual (1 실제 / 0 보간)': 'CSV: gauge_id, date, ground_mm · optional '
                                                                  'is_actual (1 observed / 0 interpolated)',
 '보간 실측값 데이터 행 제외': 'Exclude interpolated settlement-plate rows',
 '상향 + / 침하 -': 'Upward + / subsidence -',
 '침하 + / 상향 -': 'Subsidence + / upward -',
 '위성 방향 / 상향 +': 'Toward satellite / upward +',
 '위성 반대 / 하향 +': 'Away from satellite / downward +',
 'LOS 수직 환산 · 수평 변위 0 가정': 'Convert LOS to vertical · assume zero horizontal displacement',
 '입력 필요': 'Required',
 '선택 격자의 실제 입사각을 확인하여 설정하세요. 입사각을 임의로 추정하지 않습니다.': 'Enter the verified incidence angle for the selected '
                                                   'cell. The angle is not estimated automatically.',
 '공통 기간 첫 실측값 데이터 관측일': 'First plate observation in the common period',
 '실측값 데이터 파일과 선택한 InSAR 격자를 함께 지정하면 비교할 수 있습니다.': 'Provide a settlement-plate file and select an InSAR cell to '
                                              'compare.',
 'RMSE · MAE · 편향 · 상관계수': 'RMSE · MAE · bias · correlation',
 '실측값 데이터 CSV': 'Settlement plate CSV',
 '보간 실측값 데이터 포함 · 독립 검증 통계로 해석하지 마세요.': 'Interpolated plate values included · do not treat these statistics as '
                                    'independent validation.',
 '실측값 데이터 비교 CSV 저장': 'Export settlement-plate comparison CSV',
 '수직': 'Vertical',
 '수평 변위 0 가정 · LOS / cos(입사각)': 'Zero horizontal displacement assumed · LOS / cos(incidence angle)',
 '수직 성분 직접 비교': 'Direct comparison of the vertical component',
 '실측값 데이터': 'Settlement plate',
 '실측값 데이터 부호': 'Plate sign convention',
 'InSAR 부호': 'InSAR sign convention',
 '입사각 (확인 필요)': 'Incidence angle (verify)',
 '공통 기준일': 'Common reference date',
 '비교 대기 · CSV와 InSAR 격자가 필요합니다.': 'Waiting for comparison · a CSV and InSAR cell are required.',
 '실제 관측 기준': 'Based on actual observations',
 '관측/보간 구분 없는 행 포함': 'Includes rows without observed/interpolated classification',
 '정의 불가 (변동 없음)': 'Undefined (no variation)',
 '유효한 공통 관측 3개 미만 · 비교 통계 산출 안 함': 'Fewer than 3 valid common observations · comparison statistics not '
                                   'computed',
 '유효한 공통 기간의 비교 결과가 있어야 CSV로 저장할 수 있습니다.': 'A valid comparison over the common period is required before CSV '
                                           'export.',
 '원자료 파일을 덮어쓸 수 없습니다. 다른 저장 이름을 선택하세요.': 'Source files cannot be overwritten. Choose another output name.',
 'CSV 읽기 실패 · 파일을 확인하고 다시 여세요.': 'CSV read failed · check the file and open it again.',
 '비교 통계 산출 안 함': 'Comparison statistics not computed',
 '선택 격자': 'Selected cell',
 '배경지도': 'Basemap',
 '지도 키': 'Map key',
 'Google Maps 공식 API 키 · 이번 실행에만 적용': 'Official Google Maps API key · this session only',
 'Google 위성 지도 연결': 'Connect Google satellite map',
 'OSM 지도': 'OSM map',
 'GSI 항공사진 · 일본': 'GSI aerial imagery · Japan',
 'Google 위성 · API 키': 'Google satellite · API key',
 'Google 위성 지도: API 키 설정이 필요합니다. OSM / GSI를 사용할 수 있습니다.': 'Google satellite: an API key is required. OSM / '
                                                          'GSI are also available.',
 '좌표 정보가 없어 지도 위치를 추정하지 않습니다.': 'No coordinate information; a map location is not inferred.',
 '이 범위의 지도 미리보기를 지원하지 않습니다.': 'Map preview is not supported for this extent.',
 '지도 표시 메모리 한도 도달 · 범위를 좁히거나 배경을 다시 선택하세요.': 'Map display memory limit reached · narrow the extent or select '
                                             'the background again.',
 '공식 지도 세션 연결 대기': 'Waiting for an official map session',
 'Google 지도 연결 실패 · Map Tiles API 활성화, 키 제한 및 결제 계정을 확인하세요.': 'Google Maps connection failed · check Map '
                                                              'Tiles API, key restrictions, and billing.',
 '배경사진 범위 없음 또는 연결 실패 · GSI는 일본 지역 제공 · 기존 지도 유지': 'No imagery coverage or connection failed · GSI covers '
                                                   'Japan · previous map retained',
 '새 배경지도 연결 실패 · 기존 지도와 분석 데이터 유지 · 배경을 다시 선택하여 재시도': 'New basemap connection failed · existing map and '
                                                      'analysis retained · select the background again to '
                                                      'retry',
 'V4 엔진 검증': 'V4 engine validation',
 'MintPy 엔진 설치 및 검증 중': 'Installing and validating the MintPy engine',
 '엔진 설치 및 검증 완료': 'Engine installation and validation complete',
 '엔진 설치 실패 — 로그 확인 후 재시도': 'Engine installation failed — review the log and retry',
 '다른 프로젝트에서 엔진을 설치 중입니다. 완료 후 다시 시도하세요.': 'Another project is installing an engine. Retry after it finishes.',
 '다른 Satellite Studio에서 엔진을 설치 중입니다. 완료 후 다시 시도하세요.': 'Another Satellite Studio instance is installing an '
                                                      'engine. Retry after it finishes.',
 '건강한 기존 엔진은 경로를 선택하여 재사용할 수 있습니다. 연결 검사는 패키지를 설치·수정하지 않습니다. 설치 버튼은 별도 V4 환경을 만듭니다.': 'Select the path of a '
                                                                                      'healthy existing '
                                                                                      'engine to reuse it. '
                                                                                      'Connection checks do '
                                                                                      'not install or modify '
                                                                                      'packages. Install '
                                                                                      'creates a separate V4 '
                                                                                      'environment.',
 'GDAL·PROJ 자료는 선택한 엔진 내부 경로만 사용합니다. 검증 실패 시 불완전한 엔진을 보존하고 새로운 V4 환경으로 복구합니다.': 'GDAL and PROJ use resources '
                                                                                'inside the selected engine. '
                                                                                'If validation fails, the '
                                                                                'incomplete environment is '
                                                                                'preserved while a new V4 '
                                                                                'environment is created.',
 '설치 및 연결 시 Python 3.11, MintPy 1.6.4, NumPy < 2, GDAL(osgeo), PROJ 데이터베이스, 좌표 변환, GeoTIFF 읽기·쓰기와 pip 의존성을 확인합니다.': 'Installation '
                                                                                                                    'and '
                                                                                                                    'connection '
                                                                                                                    'check '
                                                                                                                    'Python '
                                                                                                                    '3.11, '
                                                                                                                    'MintPy '
                                                                                                                    '1.6.4, '
                                                                                                                    'NumPy '
                                                                                                                    '< '
                                                                                                                    '2, '
                                                                                                                    'GDAL '
                                                                                                                    '(osgeo), '
                                                                                                                    'the '
                                                                                                                    'PROJ '
                                                                                                                    'database, '
                                                                                                                    'coordinate '
                                                                                                                    'transforms, '
                                                                                                                    'GeoTIFF '
                                                                                                                    'reading/writing, '
                                                                                                                    'and '
                                                                                                                    'pip '
                                                                                                                    'dependencies.',
 '기존 프로젝트를 복사하는 중입니다. 잠시 기다리세요.': 'An existing project is being copied. Please wait.',
 'V4 저장 위치로 프로젝트 복사 중 · 원본은 유지됩니다': 'Copying the project to V4 storage · the original is preserved',
 '프로젝트 복사가 끝난 뒤 전환할 수 있습니다.': 'Wait for the project copy to finish before switching.',
 '프로젝트 복사가 끝난 뒤 종료하세요.': 'Wait for the project copy to finish before closing.',
 '결과 파일을 찾을 수 없습니다. 최근 작업물를 새로고침하세요.': 'The result file was not found. Refresh Cloud.',
 '분석 완료 후 자동 등록\n목록을 선택하면 오른쪽에 실제 결과 범위가 표시됩니다.': 'Registered automatically after analysis\n'
                                                  'Select a run to preview its actual result extent on the '
                                                  'right.',
 'Shift + 드래그 · 영역 통계  |  클릭 · 지점 선택  |  별도 품질 마스크 미적용': 'Shift + drag · area statistics  |  Click · select '
                                                         'point  |  No separate quality mask applied',
 'Shift + 드래그 · 선택 영역 통계   |   클릭 · 지점 시계열   |   별도 품질 마스크 미적용': 'Shift + drag · selected-area statistics   '
                                                                 '|   Click · point time series   |   No '
                                                                 'separate quality mask applied',
 '비교축: 침하 +, mm · 두 자료를 동일 기준일로 재영점 · InSAR만 관측 기간 안에서 선형 보간 · 외삽 없음': 'Comparison: subsidence +, mm · '
                                                                       'common reference date · InSAR '
                                                                       'linearly interpolated within its '
                                                                       'observation period · no '
                                                                       'extrapolation',
 '내 컴퓨터에 저장된 프로젝트': 'Projects saved on this computer',
 '저장된 프로젝트를 찾는 중…': 'Finding saved projects…',
 '프로젝트를 선택하세요': 'Select a project',
 '프로젝트마다 하나씩 표시됩니다.\n자동저장과 분석 결과는 해당 프로젝트 안에 보관됩니다.': 'One entry per project.\n'
                                                      'Autosaves and analysis results stay inside the '
                                                      'project.',
 '프로젝트 안의 결과': 'Results in this project',
 '데이터 인풋에서 프로젝트를 만들면 이곳에 하나씩 표시됩니다.': 'Each project created in Data Input appears here once.',
 '구역 팔레트': 'Region palette',
 '현재 결과 → Moran': 'Current result → Moran',
 '현재 시계열 → 구역 팔레트': 'Current time series → Region palette',
 '프로젝트에 저장 중…': 'Saving to project…',
 '프로젝트 저장 완료 · 결과보기에서 선택할 수 있습니다.': 'Saved to project · available in Results.',
 '이 프로젝트의 마지막 구역 편집을 복원했습니다.': 'Restored this project’s last region edit.',
 '이 프로젝트의 마지막 작업을 복원했습니다.': 'Restored this project’s last work.',
 '초록 경계를 칠해 구역을 만드세요.': 'Paint green boundaries to define closed regions.',
 '공간분석 저장·불러오기가 끝난 뒤 전환할 수 있습니다.': 'Wait for spatial saving / loading before switching.',
 '공간분석 계산·저장이 끝난 뒤 종료하세요.': 'Wait for spatial computation / saving before closing.',
 '분석·불러오기가 끝난 뒤 저장하세요.': 'Wait for analysis / loading before saving.',
 '작업 저장 중…': 'Saving work…',
 '작업 저장 완료 · 최근 작업물에서 다시 열 수 있습니다.': 'Work saved · reopen it from Cloud.',
 '이 프로젝트의 공간분석 저장 파일이 아닙니다.': 'This spatial snapshot does not belong to the current project.',
 '저장 결과 목록에서 해당 작업을 찾을 수 없습니다.': 'The saved work was not found in the result list.',
 '자동 저장': 'Autosave',
 '1분마다 (기본)': 'Every minute (default)',
 '30초마다': 'Every 30 seconds',
 '끄기': 'Off',
 '다른 이름으로 저장이 끝난 뒤 전환하세요.': 'Wait for Save As to finish before switching.',
 '드래그 회전 · Shift + 드래그 이동 · 휠 확대': 'Drag to rotate · Shift + drag to pan · Wheel to zoom',
 '목차 펼치기': 'Expand navigation',
 '목차 접기': 'Collapse navigation',
 '파일 · 내보내기': 'Files · Export',
 '데이터 검사 보고서': 'Data Check Report',
 '실제 MintPy 검증': 'Actual MintPy Validation',
 '요약 및 조치': 'Summary & Actions',
 '식별된 자료': 'Detected Data',
 '관측 그룹': 'Observation Groups',
 '조건 비교': 'Condition Comparison',
 '공간 격자': 'Spatial Grid',
 '래스터 상세 정보': 'Raster Details',
 '전체 보고서 저장 (JSON)': 'Save Full Report (JSON)',
 '데이터 검사 보고서 저장': 'Save Data Check Report',
 '보고서를 저장하지 못했습니다': 'Report could not be saved',
 '원본 입력 폴더 밖에 보고서를 저장하세요.': 'Save the report outside the original input folder.',
 '분석 영역 선택': 'Select Analysis Area',
 '영역 그리기': 'Draw Area',
 '지도 이동': 'Pan Map',
 '전체 보기': 'Fit All',
 '공통 영역 사용': 'Use Common Area',
 '파랑: 각 간섭도 래스터 범위 · 초록: 공통 영역 · 주황: 선택한 원본 격자 영역': 'Blue: each interferogram raster extent · Green: common '
                                                    'coverage · Orange: selected source-pixel area',
 '드래그하여 영역을 그리세요. 휠로 확대·축소하고 지도 이동으로 지도를 움직이세요. 래스터 범위에는 결측값 여백이 포함됩니다.': 'Drag to draw an area. Scroll to '
                                                                          'zoom. Use Pan Map to move the '
                                                                          'map. Raster extents include '
                                                                          'NoData margins.',
 '지도를 보려면 인터넷 연결이 필요합니다. 원본 래스터 자료는 업로드하지 않습니다.': 'Map requires internet; no source raster data is uploaded.',
 '영역 저장 — 재검사 필요': 'Save Area — Recheck Required',
 '지도 오류 신고': 'Report a map issue',
 'OpenStreetMap 불러오기 완료': 'OpenStreetMap loaded',
 '지도 타일을 불러올 수 없습니다. 인터넷 연결을 확인하세요. 래스터 윤곽은 계속 사용할 수 있습니다.': 'Map tiles unavailable. Check internet; raster '
                                                             'outlines remain usable.',
 '일부 지도 타일을 불러올 수 없습니다. 인터넷 연결을 확인하세요. 래스터 윤곽은 계속 사용할 수 있습니다.': 'Some map tiles unavailable. Check internet; '
                                                                'raster outlines remain usable.',
 '식별된 산출물:': 'Detected products:',
 '검증 준비 완료': 'READY TO VALIDATE',
 '실행하지 않음': 'NOT RUN',
 '입력 메타데이터 검사': 'Input metadata inspection',
 '저장된 영역 없음': 'No saved area',
 '수행한 검사에서 실행을 막는 문제가 발견되지 않았습니다.': 'No blocking issues found in the checks performed.',
 'MintPy 산출물': 'MintPy outputs',
 '해석 폴더 열기…': 'Open analysis folder…',
 'MintPy 해석 폴더': 'MintPy analysis folder',
 '공간분석을 실행한 뒤 위 목록에서 결과를 선택하세요.': 'Run spatial analysis, then select a result from the list above.',
 'MintPy 산출물은 목차의 «MintPy 결과 보기»에서 확인합니다.': 'View MintPy outputs under «MintPy Results Viewer» in the '
                                            'navigation.',
 '공통 변위 기준영역: ASC + DESC 결합에서 지정한 영역입니다.': 'Common displacement reference area: the area selected in ASC + '
                                           'DESC combination.',
 '기간 변위 · 종료−시작': 'Period displacement · end − start',
 '기간 속도 · 선형 추세': 'Period velocity · linear trend',
 '대각선 포함 8곳': '8 neighbors, including diagonals',
 '동일 가중치 (Binary)': 'Equal weights (binary)',
 '부분 기간': 'Selected period',
 '상하좌우 4곳': '4 edge-sharing neighbors',
 '원형 거리 구간': 'Circular distance band',
 '전체 기간': 'Full period',
 '정방형 링 / 거리 구간': 'Square ring / distance band',
 '행별 합 1 (Row)': 'Row-standardized weights',
 '현재 선택한 지도': 'Currently selected map',
 "S008 · 전체 군집성 · Moran's I": "S008 · Global clustering · Moran's I",
 "S009 · 거리·방향별 Moran's I": "S009 · Moran's I by distance and direction",
 'S013 · 지점별 군집·이상값 · LISA': 'S013 · Local clusters and outliers · LISA',
 'S047 · 두 지도 사이의 공간 연관': 'S047 · Spatial association between two maps',
 'S048 · 두 지도의 지점별 공간 연관': 'S048 · Local spatial association between two maps',
 'S058 · LISA 군집 전이': 'S058 · LISA cluster transitions',
 'S056 · Moran 고유벡터': 'S056 · Moran eigenvectors',
 "S057 · 시간별 Moran's I": 'S057 · Moran I over time',
 'S069 · 조건부 Moran 블록 순열': 'S069 · Conditional Moran block permutation',
 'S072 · Moran 가중치 민감도': 'S072 · Moran weight sensitivity',
 '1  군집 계산': '1  Calculate groups',
 '2  커버리지 계산': '2  Calculate coverage',
 '분석 영역 범위': 'AOI bounds',
 '고정 실측값 데이터 추가': 'Add fixed plate',
 '동서·수직 정렬 및 분해': 'Align and decompose E / U',
 'Vertex 전체 데이터셋': 'All Vertex Datasets',
 '계정의 모든 InSAR 작업': 'All account InSAR jobs',
 '모든 유한값 격자': 'All finite pixels',
 '격자의 네 꼭짓점 모두': 'All four cell corners',
 '모든 도구': 'All tools',
 '분석': 'Analysis',
 '모든 궤도 방향': 'Any direction',
 '모든 편파': 'Any polarization',
 '자동 (잔차 오차 최소)': 'Automatic (lowest residual error)',
 '뒤 (+Y)': 'Back (+Y)',
 '아래 (-Z)': 'Bottom (-Z)',
 '격자 중심만': 'Cell centre only',
 '채널…': 'Channel…',
 '분석 엔진 확인 중…': 'Checking analysis engine...',
 '고정 실측값 데이터 지우기': 'Clear fixed plates',
 '공통 결과 날짜': 'Common output dates',
 '공통 기준영역': 'Common reference area',
 '분해를 완료하면 원본 MintPy 지형과 상대 수직 변위를 볼 수 있습니다.': 'Complete decomposition to view the original MintPy terrain + '
                                               'relative U.',
 'DESC 설정 / 처리': 'Configure / process DESC',
 '보정': 'Corrections',
 '커버리지': 'Coverage',
 '현재 프로젝트': 'Current project',
 '어두운 모드': 'Dark mode',
 '기준영역과 안정성의 근거 또는 가정을 설명하세요': 'Describe this reference region and its stability evidence / assumption',
 '정밀 · 100만 격자': 'Detailed · 1M',
 '동서 방향 (E)': 'East–West (E)',
 '변위 및 속도 추정': 'Estimate Displacement & Velocity',
 '명시적 임계값, m': 'Explicit threshold, m',
 '관측 범위 내 모든 시간 간격 허용': 'Explicitly allow all gaps within observed coverage',
 '내보내기': 'Export',
 '빠르게 · 25만 격자': 'Fast · 250K',
 '첫 촬영일': 'First acquisition date',
 '앞 (-Y)': 'Front (-Y)',
 '전체 처리 (HDF-EOS5)': 'Full Workflow (HDF-EOS5)',
 '위성 진행방향 대체값 · 우측 관측': 'Heading fallback · right-looking',
 '과거 참고 자료': 'Historical reference',
 '초기 군집 수': 'Initial group count',
 '입력': 'Input',
 '입력 및 준비': 'Input & preparation',
 '검사 및 유틸리티': 'Inspect & utilities',
 '검사 / 이동': 'Inspect / navigate',
 'ASC / DESC 검사': 'Inspect ASC / DESC',
 '무효값: 회색': 'Invalid: gray',
 '무효값: 투명': 'Invalid: transparent',
 '등각 보기': 'Isometric',
 '왼쪽 (-X)': 'Left (-X)',
 '자료 불러오기만': 'Load Data Only',
 '관측 기하': 'Look geometry',
 '멀티룩: HyP3 기본값': 'Looks: HyP3 default',
 '마스크 (선택)': 'Mask (optional)',
 '최대 · 400만 격자': 'Maximum · 4M',
 '병합 차이': 'Merge difference',
 '미터 단위 분석 좌표계': 'Metric analysis CRS',
 '미터 좌표계면 원본 사용, 아니면 EPSG:…': 'Native if metric; else EPSG:…',
 '이동': 'Navigate',
 '네트워크 및 기준 설정': 'Network & reference',
 '주문형 처리 작업': 'On Demand Jobs',
 '결과 파일을 열거나 기존 결과 폴더를 선택하세요': 'Open a result file or select an existing results folder',
 '출력 상위 폴더': 'Output parent',
 '지점 1 선택': 'Pick point 1',
 '지점 2 선택': 'Pick point 2',
 '양의 일수': 'Positive days',
 '기준 격자': 'Reference grid',
 '기준 격자와 시간': 'Reference grid and time',
 '기준영역의 의미': 'Reference-area meaning',
 '고정 실측값 데이터 제거': 'Remove fixed plate',
 '대표 반경': 'Representative radius',
 '필수: 구역별 군집 수': 'Required: groups per sector',
 '필수: 반경 (m)': 'Required: radius in metres',
 '오른쪽 (+X)': 'Right (+X)',
 '변을 공유하는 인접성 · 유클리드 특성 최소신장트리 · 탐욕적 SSE 분할. 병합은 선택 날짜의 동일 가중 평균을 비교하므로, 시간에 따라 반대인 차이가 상쇄될 수 있습니다.': 'Rook '
                                                                                                      'adjacency '
                                                                                                      '· '
                                                                                                      'Euclidean '
                                                                                                      'feature '
                                                                                                      'MST · '
                                                                                                      'greedy '
                                                                                                      'SSE '
                                                                                                      'cuts. '
                                                                                                      'Merge '
                                                                                                      'compares '
                                                                                                      'the '
                                                                                                      'equal-weight '
                                                                                                      'mean '
                                                                                                      'of '
                                                                                                      'your '
                                                                                                      'selected '
                                                                                                      'dates; '
                                                                                                      'it '
                                                                                                      'can '
                                                                                                      'cancel '
                                                                                                      'opposite '
                                                                                                      'temporal '
                                                                                                      'differences.',
 '다중 관측기하 분석을 실행하거나 저장된 동서·수직 결과를 여세요.': 'Run Multi-Geometry or open a saved E / U result.',
 'S1 버스트': 'S1 Bursts',
 'SBAS 검색': 'SBAS Search',
 'SKATER / 실측값 데이터 배치': 'SKATER / settlement plate planning',
 '선택 성분을 SKATER / 실측값 데이터로 보내기': 'Send selected component to SKATER / Plates',
 'Sentinel-1 버스트': 'Sentinel-1 Bursts',
 'Vertex와 다른 PC의 작업을 포함하여 계정 작업을 동기화하려면 로그인하세요.': 'Sign in to sync account jobs, including jobs from Vertex '
                                                  'and other PCs.',
 '해석 제한 시간': 'Solver time limit',
 '중단': 'Stop',
 '위 (+Z)': 'Top (+Z)',
 '독립적인 MintPy LOS 시계열 두 개 → 공통 격자·날짜·기준영역 → 동서 및 수직 변위. 남북 변위는 0으로 가정합니다.': 'Two independent MintPy LOS '
                                                                            'series → common grid / date / '
                                                                            'reference area → East–West + '
                                                                            'Vertical. North motion is '
                                                                            'assumed zero.',
 'azimuthAngle이 없을 때만 HEADING을 사용합니다. 단일 진행방향으로 근사한 관측 기하이며 처리 기록에 남깁니다.': 'Use HEADING only if azimuthAngle '
                                                                           'is absent. Explicit '
                                                                           'single-heading geometry '
                                                                           'approximation, recorded in '
                                                                           'provenance.',
 '공통 기간의 월별 날짜 사용': 'Use monthly dates within overlap',
 '기준 촬영일들 사용': 'Use reference acquisitions',
 '제공된 초기 구역 라벨 사용': 'Use supplied initial labels',
 '유효 격자만': 'Valid pixels only',
 '수직 방향 (U)': 'Vertical (U)',
 '시각화': 'Visualization',
 '밝은 모드': 'White mode',
 'YYYYMMDD · 공통 관측 기간 내': 'YYYYMMDD · within common observed period',
 '경도, 위도 | 서, 남, 동, 북 | WKT 다각형': 'lon, lat  |  west, south, east, north  |  WKT polygon',
 'r0,r1,c0,c1 · 끝 인덱스 제외, 전체 기준 격자': 'r0,r1,c0,c1 · end exclusive, full reference grid',
 'xmin, ymin, xmax, ymax · 기준 좌표계 · 비움 = 공통 범위': 'xmin, ymin, xmax, ymax · reference CRS · blank = common '
                                                 'coverage',
 '● 사용 중 · ASC': '● Active · ASC',
 '● 사용 중 · DESC': '● Active · DESC',
 'ASC 설정 / 처리': 'Configure / process ASC',
 '한국어': 'Korean',
 '영어': 'English',
 '초 / 군집': 's / group',
 '거리 구간 (m)': 'Distance bands (m)',
 '검정 반복 횟수': 'Permutation count',
 '검정 방향': 'Test alternative',
 '구간 방식': 'Band type',
 '군집 수': 'Group count',
 '난수 시드': 'Random seed',
 '누적 거리 이내': 'Cumulative radii',
 '다중검정 보정': 'Multiple-testing correction',
 '단일 궤도 LOS 결과 · 3D 수직환산은 수평변위 0 가정입니다. 지도에서 지점을 선택하면 해당 격자의 시계열을 확인합니다.': 'Single-track LOS. 3D vertical '
                                                                           'motion assumes zero horizontal '
                                                                           'displacement. Select a map cell '
                                                                           'for its time series.',
 'ASC + DESC 결합 · N=0 가정. 3D 높이 = 기존 기준고도 + U · 색상은 선택한 변위 성분입니다.': 'ASC + DESC combination · N=0 assumed. '
                                                                    '3D height = original elevation + U; '
                                                                    'colors show the selected displacement '
                                                                    'component.',
 '독립 링 (안쪽, 바깥쪽]': 'Disjoint rings (inner, outer]',
 '먼저 ① 데이터 확인을 눌러주세요.': 'Run ① Data check first.',
 '바깥 거리 (m)': 'Outer distance (m)',
 '방향 (°)': 'Direction (°)',
 '방향 허용폭 (°)': 'Direction tolerance (°)',
 '분석 기간': 'Analysis period',
 '분석 범위': 'Analysis extent',
 '분석할 값': 'Analysis value',
 '비교 날짜 번호': 'Comparison date index',
 '비교 데이터셋': 'Secondary dataset',
 '비교 파일': 'Comparison file',
 '시작 날짜': 'Start date',
 '안쪽 거리 (m)': 'Inner distance (m)',
 '유의수준': 'Significance level',
 '이동창 (칸)': 'Moving window (cells)',
 '이웃 가중치': 'Neighbor weights',
 '이웃 모양': 'Neighborhood shape',
 '정방형 링': 'Square ring',
 '제외 날짜': 'Excluded dates',
 '종료 날짜': 'End date',
 '주변 지점 기준': 'Neighborhood criterion',
 '최소 관측 수': 'Minimum observations',
 '지점 1 행': 'Point 1 row',
 '지점 1 열': 'Point 1 column',
 '기준값': 'Threshold',
 '영역 경계 (m)': 'Area bounds (m)',
 '영역 1 범위': 'Area 1 extent',
 '영역 2 범위': 'Area 2 extent',
 '최소 기간 (일)': 'Minimum duration (days)',
 '시간창 (일)': 'Time window (days)',
 '최대 간격 (일)': 'Maximum gap (days)',
 '시간 구간 (일)': 'Time bins (days)',
 '최소 표본 수': 'Minimum samples',
 '최대 이웃 수': 'Maximum neighbors',
 '거리 차수': 'Distance power',
 '다항식 차수': 'Polynomial degree',
 '최소 주기 (일)': 'Minimum period (days)',
 '최대 주기 (일)': 'Maximum period (days)',
 '주기 분할 수': 'Period steps',
 '2D 성분': '2D Components',
 '3D 지형': '3D Terrain',
 '촬영일 변위': 'Acquisition displacement',
 '연간 기간 속도': 'Annual period velocity',
 '블록 교환 가능성': 'Block exchangeability',
 '조건부 교환 가능 블록': 'Conditional exchangeable blocks',
 '고유벡터': 'Eigenvectors',
 '하측 검정': 'Lower tail',
 '다중검정': 'Multiple testing',
 '순열검정 방향': 'Permutation tail',
 '처리 기록': 'Processing record',
 '비교 날짜 번호 · 0부터 시작': 'Secondary date index · starts at 0',
 '비교 결과': 'Secondary result',
 '상측 검정': 'Upper tail',
 'MintPy 결과 보기': 'MintPy results',
 '공간분석 결과': 'Spatial results',
 'ASTER 지형': 'ASTER Terrain',
 '사용 가능': 'AVAILABLE',
 '다중 관측기하': 'Multi-Geometry',
 'SKATER / 실측값 데이터': 'SKATER / Plates',
 '위성 자료, MintPy 처리, 결과 지도, 시계열 및 지형 보기.': 'Satellite data, MintPy processing, result maps, time series and '
                                          'terrain viewing.',
 '배경사진의 촬영일은 해석 관측일과 다를 수 있습니다.': 'Basemap imagery dates may differ from the analysis acquisition dates.',
 '미리보기 불러오는 중…': 'Loading preview...',
 '지표 이동 속도 (위성 시선방향)': 'Ground Motion Rate (Line of Sight)',
 '이동 속도 불확실도': 'Motion Rate Uncertainty',
 '시간에 따른 변위': 'Displacement Over Time',
 '시간에 따른 변위 — 표고 오차 보정': 'Displacement Over Time — Elevation Error Corrected',
 '시계열 잔차': 'Remaining Time-Series Error',
 '잔차 — 공간 추세 제거': 'Remaining Error — Spatial Trend Removed',
 '위상 기반 평균 이동 속도': 'Average Phase-Based Motion Rate',
 '평균 간섭도 긴밀도 (신호 품질)': 'Average Interferogram Coherence (Signal Quality)',
 '시계열 일관성 (시간 긴밀도)': 'Time-Series Consistency (Temporal Coherence)',
 '신뢰할 수 있는 시계열 격자': 'Reliable Time-Series Pixels',
 '연결된 유효 격자': 'Connected Valid Pixels',
 '선택된 유효 격자': 'Selected Valid Pixels',
 '추정 표고모델 오차': 'Estimated Elevation Model Error',
 '지형 및 위성 관측기하': 'Terrain and Satellite Viewing Geometry',
 '지형 및 관측기하 (레이더 격자)': 'Terrain and Viewing Geometry (Radar Grid)',
 '입력 간섭도 (위성 관측쌍)': 'Input Interferograms (Paired Satellite Observations)',
 '격자별 사용 관측 수': 'Number of Observations Used per Pixel',
 '격자별 위상 일관성 실패 수': 'Phase-Consistency Failures per Pixel',
 '날짜별 잔차': 'Residual Error by Date',
 '관측일 사이 연결': 'Connections Between Observation Dates',
 '관측일 사이 신호 품질': 'Signal Quality Between Observation Dates',
 '간섭쌍별 평균 신호 품질': 'Average Signal Quality for Each Interferogram',
 '위성 궤도 간격': 'Satellite Orbit Separation',
 '선택된 기준일': 'Selected Reference Date',
 '제외된 관측일': 'Excluded Observation Dates'}

KO_EN['미리보기: 처음 2 MB'] = 'Preview: first 2 MB'
KO_EN.update({'내 컴퓨터':'Computer', '표시 형식':'Show Type', '표시 크기':'Show Size',
              '표시 수정한 날짜':'Show Date Modified', '숨김 파일 표시(H)':'Show hidden files (H)',
              '숨김 파일 표시(&H)':'Show &hidden files', '크기 표시':'Show Size',
              '형식 표시':'Show Type', '수정한 날짜 표시':'Show Date Modified'})
KO_EN['확인된 궤도  ASC · 상승궤도'] = 'Confirmed orbit  ASC · ascending orbit'
KO_EN['확인된 궤도  DESC · 하강궤도'] = 'Confirmed orbit  DESC · descending orbit'
KO_EN['분석 그래프']='Analysis graph'
KO_EN['계산 프로세스가 결과 없이 종료되었습니다. 분석을 다시 실행하세요.']='Calculation ended without a result. Retry the analysis.'
KO_EN.update({
 '브이월드 위성 · API 키': 'VWorld satellite · API key',
 '브이월드 위성 지도 연결': 'Connect VWorld satellite map',
 '선택한 배경지도의 API 키 설정': 'Set the selected basemap API key',
 '브이월드 지도 키': 'VWorld map key',
 '브이월드 위성 지도: 지도 키 버튼에서 API 키를 입력하세요.': 'VWorld satellite: enter an API key using Map key.',
 '브이월드 연결 실패 · API 키 유효기간·등록 조건·영상 제공 범위를 확인하세요. 분석 데이터는 유지됩니다.': 'VWorld connection failed · check key validity, registration restrictions and imagery coverage. Analysis data is retained.',
})
EN_KO = {english: korean for korean, english in KO_EN.items()}
# Alternate English spellings used by legacy controls.
EN_KO.update({'Acquisition-date network': '날짜 연결망',
 'No matching results': '검색 결과가 없습니다',
 'Input required': '입력 필요',
 'Comparison dataset': '비교 데이터셋'})

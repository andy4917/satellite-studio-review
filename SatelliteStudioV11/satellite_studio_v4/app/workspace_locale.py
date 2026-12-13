"""Presentation strings for mission and spatial analysis workspaces."""
import re


KO_EN = {
    "DEM 선택": "Choose DEM",
    "3D 지형을 표시하려면 결과와 좌표계·격자·크기가 일치하는 DEM을 선택하세요.": "To display 3D terrain, choose an elevation raster with the same CRS, grid and dimensions as the result.",
    "현재 격자 열기 (.npz)": "Open current grid (.npz)",
    "인접 그룹의 연간 LOS 차이로 병합": "Apply adjacent annual LOS post-merge",
    "연간 평균 차이, m/년": "Mean annual difference, m/year",
    "같은 그룹의 유효 격자 중심만 사용합니다. 좌표를 분석 좌표계로 투영하며 원본 값과 인덱스를 유지합니다. 네 모서리 피복 검사는 투영한 모서리 다각형에 적용하며, 곡선 형태의 경위도 격자 경계는 검증하지 않습니다. 반경은 사용자가 정한 기하학적 가정입니다.": "Same-group valid cell centres only. An analysis CRS projects coordinates, preserving original values/indices. Four-corner coverage tests the projected corner polygon; curved geographic-cell edges are not certified. Radius is a chosen geometric assumption.",
    "전역·국지 Moran, 공간상관도, 이변량 Moran, Moran 고유벡터, 시간 Moran/LISA 및 관련 추론 검정.": "Global / Local Moran, correlogram, bivariate Moran, Moran eigenvectors, temporal Moran / LISA and related inference checks.",
    "방향 허용 반폭 (도)": "Direction half-width (degrees)",
    "정방형 블록 폭 (격자 수)": "Square block width (cells)",
    "현재 지도: 선택 관측일의 변위 또는 열린 속도 지도. 기간 변위: 종료일−시작일의 LOS 변위(m). 기간 속도: 기간 안의 관측값에 실제 날짜를 사용한 선형회귀(m/year, 1년=365.25일). 원본은 변경하지 않습니다.": "The current map shows the selected acquisition's displacement or the open velocity map. Period displacement is the end minus the start LOS displacement (m). Period velocity fits a line to actual acquisition dates (m/year, 365.25 days/year). Source data are preserved.",
    "전체 기간은 자료의 첫 관측일부터 마지막 관측일까지, 부분 기간은 선택한 시작·종료일을 포함합니다. 속도 계산에는 제외 날짜와 최소 관측 수를 적용합니다.": "The full period spans the first to last acquisitions. A custom period includes both endpoints. Velocity estimation uses the excluded dates and minimum observation count.",
    "원형은 직선거리, 정방형은 max(|Δx|, |Δy|)로 거리를 정합니다. 20m 정방형 격자에서 첫 20m 링은 각각 4곳과 8곳입니다. 유효 이웃만 사용합니다.": "Circular neighborhoods use Euclidean distance. Square neighborhoods use max(|Δx|, |Δy|). On a 20 m square grid the first 20 m ring contains four and eight neighbors respectively. Only valid neighbors are used.",
    "독립 링은 직전 거리 초과~현재 거리 이하만, 누적 방식은 현재 거리 이하의 모든 이웃을 사용합니다. 자기 자신은 제외합니다.": "Independent rings include distances above the previous bound and up to the current bound. Cumulative neighborhoods include all neighbors within the current bound. The focal cell is excluded.",
    "비워두면 전체 영역. 일부만 분석하려면 시작행,끝행,시작열,끝열을 입력하세요. 0부터 세며 끝 번호는 포함하지 않습니다.": "Leave blank for the full extent. For a subset, enter start row, end row, start column, end column. Indices start at zero and exclude the end values.",
    "상하좌우 4곳, 대각선 포함 8곳, 원형 거리 구간, 정방형 거리 구간 중 선택합니다. 정방형은 지도 X/Y축 기준 max(|Δx|, |Δy|) 거리입니다. 안쪽 초과~바깥쪽 이하, 자기 자신 제외. 마스크·결측을 통과한 유효 격자만 계산합니다.": "Choose four edge neighbors, eight adjacent neighbors, circular rings or square rings. Square rings use max(|Δx|, |Δy|) on the map axes. The inner bound is excluded and the outer bound included. Only valid neighboring cells are used.",
    "동쪽 0°, 북쪽 90°. 양방향 축을 기준으로 허용폭 내의 이웃을 사용합니다. 비우면 모든 방향입니다.": "East is 0° and north is 90°. Include neighbors within the tolerance of either direction along the axis. Leave blank for all directions.",
    "동일 가중치는 이웃마다 1, 행별 합 1은 각 지점의 이웃 가중치 합을 1로 맞춥니다.": "Binary weights give each neighbor weight 1. Row standardization makes each point's neighbor weights sum to 1.",
    "거리 이웃 방식에서 사용할 바깥쪽 반경입니다. 단위: m.": "Outer radius for distance-based neighbors, in meters.",
    "거리 이웃 방식에서 제외할 안쪽 반경입니다. 0이면 안쪽 제외 구역이 없습니다.": "Inner radius excluded from a distance neighborhood, in meters. A value of 0 means no inner exclusion zone.",
    "0이면 통계값만 계산합니다. 양수를 입력하면 그 횟수만큼 순열 검정을 수행합니다. 횟수가 많으면 시간이 더 걸립니다.": "Set 0 to compute the statistic alone. A positive value sets the number of permutations. More permutations take longer.",
    "같은 입력과 같은 시드로 무작위 계산을 재현합니다. 순열 검정이 0회이면 사용하지 않습니다.": "Reuse the same seed and input to reproduce randomized calculations. The seed is unused with zero permutations.",
    "YYYYMMDD 형식. 비워두면 자료의 첫 관측일부터 사용합니다.": "Enter YYYYMMDD or leave blank to use the first acquisition date.",
    "YYYYMMDD 형식. 비워두면 자료의 마지막 관측일까지 사용합니다.": "Enter YYYYMMDD or leave blank to use the last acquisition date.",
    "제외할 관측 날짜를 YYYYMMDD 형식으로 입력하고 여러 날짜는 쉼표로 구분합니다.": "Enter excluded acquisition dates as YYYYMMDD, separated by commas.",
    "행은 위에서부터 0부터 셉니다. 지도에서 지점 1 선택을 이용할 수도 있습니다.": "Rows are numbered from zero at the top. You can also select point 1 on the map.",
    "열은 왼쪽에서부터 0부터 셉니다. 지도에서 지점 1 선택을 이용할 수도 있습니다.": "Columns are numbered from zero at the left. You can also select point 1 on the map.",
    "Sentinel-1 버스트 또는 전체 SLC로 만든 ASF HyP3 간섭쌍을 사용합니다. ZIP은 먼저 압축을 풀고 폴더를 선택하세요. 원본 SLC SAFE는 자료 검색/처리에서 간섭쌍 생성이 먼저 필요합니다.": "Use ASF HyP3 interferograms produced from Sentinel-1 bursts or full SLC scenes. Extract each ZIP before choosing its folder. For raw SLC SAFE data, first generate interferograms in Data Research.",
    "날짜가 있는 변위 격자를 보내거나 격자 패키지를 여세요. 이 화면은 LOS 변위를 수직 변위로 환산하지 않습니다.": "Send a dated displacement grid or open a grid package. This panel preserves LOS displacement without converting it to vertical motion.",
    "달력 연도 범위": "Calendar-year period",
    "초기 그룹에 사용할 관측일 직접 선택": "Choose custom initial observations",
    "초기 그룹은 연도별 마지막 실제 관측을 사용합니다. 관측일을 직접 지정하면 MST 특성만 바뀝니다. SSE와 병합은 전체 시계열의 마지막 연도를 사용합니다.": "Initial groups use the last actual observation of each calendar year. Custom selection changes MST features only. SSE and merging use the last year from the full dated source series.",
    "구역당 그룹 수": "Groups per sector",
    "병합 기준 차이 (m/년)": "Merge difference (m/year)",
    "상하좌우 인접 · 유클리드 거리 MST · 단계별 SSE 절단. SSE 절단과 후속 병합에는 마지막 연도의 LOS 변화량을, MST 거리에는 선택한 누적 변위 관측을 사용합니다. 1월 1일 경계값은 전후 관측으로 선형보간하며 외삽과 LOS 수직환산은 하지 않습니다. 차이가 기준값 미만일 때만 병합합니다.": "Rook adjacency · Euclidean MST · greedy SSE cuts. SSE cuts and post-merge use the last calendar-year LOS change; MST distances use the selected cumulative observations. January 1 boundaries use bracketed linear interpolation; no extrapolation or LOS-to-vertical conversion. Merge only below the threshold.",
    "반경 (m)": "Radius in metres",
    "기울기 분석": "Slope analysis",
    "현재 InSAR 결과 불러오기": "Load current InSAR result",
    "시계열 파일 열기…": "Open time series file…",
    "누적 변위 시계열을 불러오세요.": "Load a cumulative displacement time series.",
    "지도 이동": "Pan map",
    "두 점 클릭": "Pick two points",
    "상단 선 · 범위 선택": "Select upper edge and extent",
    "선택 없음": "No selection",
    "선택 지우기": "Clear selection",
    "초기 형상": "Initial geometry",
    "사면비 입력": "Enter slope ratio",
    "수평거리 · 고도차 입력": "Enter horizontal distance and elevation difference",
    "사면비 1 : n (수직:수평)": "Slope ratio 1 : n (vertical:horizontal)",
    "수평거리 (m)": "Horizontal distance (m)",
    "고도차 (m)": "Elevation difference (m)",
    "사면 상단 (높은 쪽)": "Upper slope edge (high side)",
    "위쪽 변이 높음 → 아래쪽": "Top edge high → bottom",
    "아래쪽 변이 높음 → 위쪽": "Bottom edge high → top",
    "왼쪽 변이 높음 → 오른쪽": "Left edge high → right",
    "오른쪽 변이 높음 → 왼쪽": "Right edge high → left",
    "위 → 아래": "Top → bottom",
    "아래 → 위": "Bottom → top",
    "왼쪽 → 오른쪽": "Left → right",
    "오른쪽 → 왼쪽": "Right → left",
    "① 시작 클릭 → ② 상단 끝 클릭 → ③ 범위 끝 클릭": "① Pick start → ② Pick end of upper edge → ③ Pick opposite edge",
    "가로·세로 선택 · 빨강: 상단 · 주황: 하단": "Select horizontally or vertically · Red: upper edge · Orange: lower edge",
    "형상 기준 날짜": "Geometry reference date",
    "LOS → 수직 추정: 수평 이동 0 가정": "Estimate vertical motion from LOS assuming zero horizontal motion",
    "입사각 자료": "Incidence angle source",
    "직접 입력 입사각 (°)": "Manual incidence angle (°)",
    "자료의 입사각 사용": "Use incidence angle from data",
    "입사각 직접 입력": "Enter incidence angle",
    "단일 LOS는 수평·수직을 독립적으로 결정할 수 없습니다. 수직 추정은 위 가정을 직접 선택해야 합니다.": "A single LOS does not resolve horizontal and vertical motion separately. Select the assumption above to estimate vertical motion.",
    "기울기 분석 실행": "Run slope analysis",
    "← 지도 · 입력으로": "← Back to map and inputs",
    "사면 분석 결과": "Slope analysis results",
    "결과 내보내기": "Export result",
    "사면 부분 선택 모드": "Select slope strips",
    "클릭 선택 · Shift+클릭 추가/해제": "Click to select · Shift+click to add or remove",
    "비율 바꾸기 · 편집 구역 등록": "Change ratio and create an edit region",
    "변위 표시 배율": "Displacement display scale",
    "높이축 배율 (Z)": "Height axis scale (Z)",
    "표시 배율": "Display scale",
    "표시 배율은 그림에만 적용됩니다. 수치·CSV는 실제 변위입니다.": "Scaling affects the plot only. Values and CSV exports retain actual displacement.",
    "배율은 화면 표시에만 적용됩니다. 수치·CSV는 실제 변위입니다.": "Display scaling applies to the view only. Values and CSV exports retain actual displacement.",
    "▶ 재생": "▶ Play",
    "누적 변위 시계열 선택": "Select cumulative displacement time series",
    "지도와 원본 시계열 정보를 읽는 중…": "Reading the map and source time series…",
    "선택한 격자의 시계열과 사면 형상을 준비하는 중…": "Preparing the time series and slope geometry for the selected cells…",
    "구역별 초기 형상을 다시 구성하는 중…": "Rebuilding the initial geometry for each region…",
    "사면 분석 저장": "Save slope analysis",
    "사면 그림 저장": "Save slope figure",
    "선택을 취소했습니다. 상단 선의 시작 격자를 다시 클릭하세요.": "Selection cancelled. Click the starting cell of the upper edge again.",
    "가로 또는 세로로 이동한 뒤 상단 선의 끝 격자를 클릭하세요.": "Move horizontally or vertically, then click the last cell of the upper edge.",
    "상단 선 확정 · 직각 방향으로 범위를 넓힌 뒤 끝부분을 클릭하면 하단 선이 됩니다.": "Upper edge set. Move perpendicular to it and click to set the lower edge.",
    "가로 또는 세로로 상단 선을 늘린 뒤 끝 격자를 다시 클릭하세요.": "Extend the upper edge horizontally or vertically, then click its last cell.",
    "마우스 버튼을 놓아도 상단 선은 계속 선택 중입니다.": "Releasing the mouse leaves upper-edge selection active.",
    "시작 클릭 → 가로/세로 상단 끝 클릭 → 범위 끝 클릭 · 휠 확대/축소 · Esc 취소": "Click the start, the horizontal or vertical upper-edge endpoint, then the opposite edge · Wheel to zoom · Esc to cancel",
    "클릭 두 점 선택 · 드래그 이동 · 휠 확대/축소": "Click two points · Drag to pan · Wheel to zoom",
    "드래그 이동 · 휠 확대/축소": "Drag to pan · Wheel to zoom",
    "사면 분석 바꾸기": "Replace slope analysis",
    "현재 사면 결과와 편집 구역을 버리고 새 자료를 불러오겠습니까?": "Discard the current slope result and edit regions and load new data?",
    "결과 보기에서 누적 변위 결과를 먼저 여세요.": "Open a cumulative displacement result in the results viewer first.",
    "분석할 두 점 또는 범위를 선택하세요.": "Select two points or an extent to analyze.",
    "상단 선과 다른 행/열을 클릭하여 사면 길이를 정하세요.": "Click a different row or column to set the slope length.",
    "선택 완료 · 사면비와 방향을 확인한 뒤 기울기 분석을 실행하세요.": "Selection complete. Check the slope ratio and direction, then run the analysis.",
    "서로 다른 격자 두 개를 선택하세요.": "Select two different cells.",
    "시작점과 상단 선 끝을 차례로 클릭한 뒤, 직각 방향으로 범위를 넓혀 하단 끝을 클릭하세요.": "Click the start and end of the upper edge, extend perpendicular to it, then click the lower edge.",
    "상단 선을 놓은 뒤, 직각 방향으로 이동하여 한 번 더 클릭해 범위를 확정하세요.": "After setting the upper edge, move perpendicular to it and click again to confirm the extent.",
    "LOS를 사용하려면 수평 이동 0의 수직 추정 가정을 직접 선택하세요.": "To use LOS, select the vertical estimate assumption of zero horizontal motion.",
    "입사각을 직접 입력하세요(0°보다 크고 89° 미만).": "Enter an incidence angle greater than 0° and less than 89°.",
    "두 점 사면 · 2D": "Two-point slope · 2D",
    "사면 부분 선택 모드에서 띠를 클릭하세요. Shift+클릭으로 여러 띠를 묶습니다.": "Click a strip in selection mode. Shift+click to group multiple strips.",
    "구역 다시 지정": "Reassign region",
    "이미 편집 구역에 속한 띠가 있습니다. 선택한 띠를 새 구역으로 옮기겠습니까?": "Some strips already belong to an edit region. Move the selected strips to the new region?",
    "사면비 1 : n": "Slope ratio 1 : n",
    "구역 삭제": "Remove region",
    "구역별 실제 경사 수치는 CSV로 저장할 수 있습니다.": "Actual slope measurements by region can be saved to CSV.",
    "범위를 넓힌 끝부분이 주황 하단입니다. 클릭하면 확정됩니다.": "The orange edge marks the lower end of the extent. Click to confirm.",
    "선택 완료 · 빨간 상단 → 주황 하단": "Selection complete · Red upper edge → orange lower edge",
    "사면 길이: 세로 · 폭: 가로": "Slope length: vertical on map · Width: horizontal on map",
    "사면 길이: 가로 · 폭: 세로": "Slope length: horizontal on map · Width: vertical on map",
    "사면비": "Slope ratio",
    "수평거리 · 고도차": "Horizontal distance and elevation difference",
    "저장된 표시 마스크": "Saved display mask",
    "저장한 E/U 결과를 먼저 연 뒤 현재 결과를 불러오세요.": "Open the saved E/U result first, then load the current result.",
    "E/U 결합 · 남북 이동 0 가정": "Combined E/U · Assumes zero north–south motion",
    "저장된 사면의 E/U 실행과 현재 실행이 다릅니다. 원래 E/U 결과를 열거나 범위를 새로 선택하세요.": "The saved slope uses a different E/U run. Open the original E/U result or select a new extent.",
    "입사각 자료가 변경되어 이전 사면 편집을 자동 복원하지 않았습니다. 입사각을 확인하고 다시 실행하세요.": "Incidence angle data changed. Check the angle and rerun before restoring slope edits.",
    "입력 형상의 방향이며, 실제 지형의 높은 쪽을 추정한 것은 아닙니다.": "This direction describes the input geometry. The actual uphill side must be determined independently.",
    "A 상단 · 높음": "A upper edge · high",
    "B 하단 · 낮음": "B lower edge · low",
    "선택 날짜의 관측 없음": "No observations on the selected date",
    "저장된 표시 마스크 좌표가 달라 복원을 중단했습니다.": "The saved display mask has different coordinates. Restoration stopped.",
    "저장된 표시 마스크 크기가 달라 복원을 중단했습니다.": "The saved display mask has different dimensions. Restoration stopped.",
    "수직 변위": "Vertical displacement",
    "단일 LOS": "Single LOS",
    "동서 변위": "East–west displacement",
    "원본 파일이 변경되어 이전 사면 편집을 자동 복원하지 않았습니다. 범위를 다시 선택하세요.": "The source file changed. Select the extent again to edit the slope.",
    "빨강: 상단(높음) · 주황: 하단(낮음)": "Red: upper edge (high) · Orange: lower edge (low)",
    "E/U 변위 · 남북 이동 0 가정": "E/U displacement · Assumes zero north–south motion",
    "수직 변위 · 수평 이동 0 가정": "Vertical displacement · Assumes zero horizontal motion",
    "LOS / cos(입사각) · 수평 이동 0 가정": "LOS / cos(incidence angle) · Assumes zero horizontal motion",
    "초기 사면은 입력 형상입니다.": "The initial slope uses the input geometry.",
    "결측 관측은 연결하지 않습니다.": "Missing observations are shown as gaps.",
    "2D는 초기 사면 방향의 단면 투영이며, 횡방향 이동은 수치로 표시합니다.": "The 2D section is projected along the initial slope direction. Transverse motion is shown numerically.",
    "변위만 확대해서 표시합니다. 1×는 원래 변위이며 분석 수치와 내보내기는 바뀌지 않습니다.": "Magnify displayed displacement. At 1× it is shown at its actual scale. Analysis and export use actual values.",
    "초기 사면과 변위를 포함한 전체 높이축의 표시 배율입니다. 원본 높이·변위·분석 수치는 바뀌지 않습니다.": "Scale the height axis, including the initial slope and displacement. Source heights, displacements and analysis values are preserved.",
    "색상 · 격자": "Colors and grid",
    "색상은 표시 배율을 적용하기 전의 수직 변위 또는 사면 높이를 나타냅니다.": "Color represents vertical displacement or slope height before display scaling.",
    "색칠할 값": "Color by",
    "색상표": "Color map",
    "색상 범위 자동": "Automatic color range",
    "최솟값 (m)": "Minimum (m)",
    "최댓값 (m)": "Maximum (m)",
    "단색 선택…": "Choose solid color…",
    "단색 표면에 사용할 색을 선택합니다.": "Choose a solid surface color.",
    "단색": "Solid color",
    "화면의 색상 밝기를 조정합니다. 수치·색상 범위는 바뀌지 않습니다.": "Adjust display brightness. Values and color limits are preserved.",
    "원본 격자선": "Source grid lines",
    "삼각형 망": "Triangle mesh",
    "원본 격자 간격의 사각 구분선입니다. 삼각형 대각선은 표시하지 않습니다.": "Draw rectangular cells at the source grid spacing, without triangle diagonals.",
    "렌더링용 삼각형 메시를 추가로 표시합니다. 원본 격자선과 별개이며 기본값은 꺼짐입니다.": "Show the rendering triangles in addition to source grid lines. Off by default.",
    "초기 사면선": "Initial slope outline",
    "좌표축": "Coordinate axes",
    "빨강: 상단선 · 주황: 하단선": "Red: upper edge · Orange: lower edge",
    "원본 격자의 양 끝 관측점을 연결합니다.": "Connect the observed endpoints of the source cells.",
    "사면 부분 선택": "Select slope strips",
    "수직 변위 (m)": "Vertical displacement (m)",
    "사면 높이 (m)": "Slope height (m)",
    "사면 표면 색상": "Slope surface color",
    "클릭: 사면 선택 · Shift+클릭: 추가/해제 · 가운데 드래그: 회전 · 오른쪽 드래그: 이동 · 휠: 확대/축소": "Click to select · Shift+click to add or remove · Middle-drag to rotate · Right-drag to pan · Wheel to zoom",
    "단색 표시": "Solid color display",
    "색상 단위: m · 표시 배율을 적용하기 전의 값": "Color unit: m · Values before display scaling",
    "색상 최솟값은 최댓값보다 작아야 합니다.": "The minimum color limit must be less than the maximum.",
    "NISAR GUNW 간섭쌍은 LOS 변위 해석, SME2 제품은 표층수분 분석에 사용합니다. 같은 제품·궤도·프레임의 HDF5 파일을 선택하세요.": "Use GUNW interferograms for LOS displacement and SME2 products for surface soil moisture. Select HDF5 files with the same product type, track and frame.",
    "2  MintPy 해석 시작": "2  Start MintPy analysis",
    "2  표층수분 분석 시작": "2  Start soil moisture analysis",
    "지점 CSV 저장": "Save point CSV",
    "NISAR 자료": "NISAR data",
    "NISAR · 결과": "NISAR · Results",
    "NISAR 산출물": "NISAR outputs",
    "NISAR · 토양수분 결과": "NISAR · Soil moisture results",
    "NISAR · LOS 변위 결과": "NISAR · LOS displacement results",
    "NISAR 입력": "NISAR input",
    "공간분석 저장이 끝난 뒤 닫아 주세요.": "Wait for spatial analysis to finish saving before closing.",
    "토양수분 결과 보기": "Soil moisture results",
    "SME2 표층수분": "SME2 surface soil moisture",
    "GUNW LOS 변위": "GUNW LOS displacement",
    "MintPy · GUNW 변위": "MintPy · GUNW displacement",
    "SME2 · 표층수분": "SME2 · Surface soil moisture",
    "원본 제품": "Source product",
    "품질": "Quality",
    "결측 관측은 빈 구간으로 유지합니다. 저장된 표층수분 원본 격자값입니다.": "Gaps indicate missing observations. Values are from the saved soil moisture grid.",
    "SME2 표층 체적수분율 · 변위가 아닙니다.": "SME2 surface volumetric soil moisture",
    "NISAR 단일 궤도 LOS · 원본 격자와 관측 날짜를 사용합니다.": "Single-track NISAR LOS · Uses native cells and acquisition dates.",
    "표층수분은 침하 그룹화 입력이 아닙니다.": "Settlement grouping requires displacement data. The selected result contains soil moisture.",
    "표층수분은 실측값 데이터 변위 비교 대상이 아닙니다.": "Settlement plate comparison requires displacement data. The selected result contains soil moisture.",
    "이 산출물에 연결된 시계열이 없습니다.": "This product has no associated time series.",
    "간섭쌍 평균 공간 코히런스 선별 · no=끔 / yes=켬": "Filter pairs by mean spatial coherence · no=off / yes=on",
    "간섭쌍 평균 하한 · coherenceBased=yes일 때만 사용": "Minimum pair mean coherence · Used when coherenceBased=yes",
    "날짜 연결 유지 · yes이면 일부 낮은 평균 간섭쌍도 보존": "Keep acquisition dates connected · yes retains some pairs below the mean threshold",
    "간섭쌍 안의 격자 관측 제외 · no=끔 / coherence=공간 코히런스 / connectComponent=연결영역": "Exclude pixel observations within a pair · no=off / coherence=spatial coherence / connectComponent=connected component",
    "격자별 공간 코히런스 하한 · maskDataset=coherence일 때 사용": "Minimum spatial coherence per cell · Used when maskDataset=coherence",
    "계산 후 격자 시간 코히런스 하한 · 결과 마스크 생성": "Minimum temporal coherence per cell after inversion · Creates the output mask",
    "관측 가중치 · var=위상 분산 역수 / fim=정보량 / coh=코히런스 / no=균등": "Observation weights · var=inverse phase variance / fim=information / coh=coherence / no=equal weights",
    "격자별 날짜당 최소 간섭쌍 수": "Minimum pairs per date for each cell",
    "MintPy 추가 언래핑 오류 보정 · ASF 언래핑과 별도": "Additional MintPy unwrapping error correction after ASF unwrapping",
    "언래핑 보정 최소 연결영역 면적 · 픽셀": "Minimum connected-component area for unwrapping correction (pixels)",
    "위상 폐합 보정 표본 수": "Sample count for phase closure correction",
    "언래핑 연결점 반경 · 픽셀": "Bridge point radius for unwrapping (pixels)",
    "대류권 보정 · no=끔 / height_correlation=고도상관 / pyaps=별도 기상자료 필요": "Tropospheric correction · no=off / height_correlation=height correlation / pyaps=requires external weather data",
    "고도상관 보정 다항식 차수": "Polynomial order for height correlation correction",
    "고도상관 계수 추정용 멀티룩": "Multilooking factor for height correlation estimation",
    "고도·위상 상관 최소값": "Minimum height–phase correlation",
    "공간 추세 제거 · no=끔 / linear=선형 / quadratic=이차": "Remove spatial ramp · no=off / linear=linear / quadratic=quadratic",
    "DEM 오차 보정 · no=끔 / yes=켬": "DEM error correction · no=off / yes=on",
    "DEM 오차 보정의 시간 변위 모델 차수": "Temporal displacement model order for DEM error correction",
    "전리층 보정 · split_spectrum은 별도 전리층 간섭쌍 필요": "Ionospheric correction · split_spectrum requires separate ionospheric interferograms",
    "기준격자 자동 선택 평균 코히런스 하한 · 결과 마스크와 별도": "Minimum mean coherence for automatic reference cell selection · Independent of the output mask",
    "고체 지구조석 보정 · no=끔 / yes=켬": "Solid Earth tide correction · no=off / yes=on",
    "각 줄의 = 오른쪽 값만 수정하세요. 설정 이름과 줄은 삭제되지 않습니다. 시간 기준은 결과 마스크를 생성합니다.": "Edit the value after each equals sign. Parameter names and rows are fixed. The temporal coherence threshold creates the output mask.",
    "실제 MintPy 설정 코드 보기 / 복사": "View or copy the MintPy configuration",
    "평균 공간 코히런스 표시 기준 (추가)": "Additional mean spatial coherence display threshold",
    "격자별 간섭쌍 평균값으로 표시만 제한 · 간섭쌍 선별/역산 필터와 다름": "Limits displayed cells using their mean across pairs. Pair selection and inversion use separate settings.",
    "평균 공간 코히런스 표시 마스크 (추가)": "Additional mean spatial coherence display mask",
    "시간 + 평균 공간 표시 마스크 (추가)": "Temporal and mean spatial coherence display masks",
    "원본 (표시 마스크 없음)": "Original (no display mask)",
    "표시 전용 · 원본 파일은 변경하지 않음": "Display only · Source file preserved",
    "원본 · 별도 표시 마스크 미적용": "Original · No additional display mask",
    "현재 보기": "Current view",
    "원본 부호 유지 · 각도 환산 없음": "Original sign · No angle conversion",
    "표시는 원본 부호 · 차이와 통계는 상향 + 로 맞춤 · 각도 환산 없음": "Shown with original signs · Difference and statistics use upward + · No angle conversion",
    "현재 산출물 보기 저장": "Save current product view",
    "결합 결과의 유효 영역": "Valid area of the combined result",
    "공통 기간 시작일 (또는 YYYY-MM-DD 입력)": "Common start (or enter YYYY-MM-DD)",
    "지도 설정": "Map settings",
    "배경지도, 격자선과 불투명도 설정": "Set the basemap, grid lines and opacity",
    "데이터를 확인하면 지도가 표시됩니다.": "The map appears after you check the data.",
    "드래그 이동 · 휠 확대/축소 · 툴바 Home으로 초기 범위 복원": "Drag to pan · Wheel to zoom · Use Home to restore the initial extent",
    "휠: 스크롤 · Shift+휠: 좌우 · Ctrl+휠: 글자 크기 · 가운데 버튼 드래그: 이동": "Wheel: scroll · Shift+wheel: horizontal scroll · Ctrl+wheel: font size · Middle-drag: pan",
    "유효값 없음": "No valid values",
    "시간 마스크": "Temporal mask",
    "계산된 격자만": "Computed cells only",
    "저장된 기준": "Saved threshold",
    "공간분석에서 이어서 작업": "Continue in spatial analysis",
    "구역 설정": "Region settings",
    "SKATER 그룹": "SKATER groups",
    "실측값 데이터 시계열 비교": "Settlement plate time series comparison",
    "유효 격자만": "Valid cells only",
    "실측 여부 미지정": "Measurement status unspecified",
    "격자": "Grid",
    "초록 경계": "Green boundaries",
    "InSAR 데이터": "InSAR data",
    "실측값 데이터": "Measured plates",
    "실측값 데이터 반경": "Plate radii",
    "표시 상태 저장": "Save view state",
    "번호·이름": "IDs / names",
    "시계열 닫기": "Close time series",
    "누적변위 · 원본 부호 (mm)": "Cumulative displacement · Original sign (mm)",
    "실측값 데이터 (mm)": "Settlement plate (mm)",
    "기준일": "Reference date",
    "공통 관측 3개 미만 · 비교 통계 산출 안 함": "Fewer than three common observations · Comparison statistics unavailable",
    "분석 입력 지도": "Analysis input map",
    "현재 유의수준·다중검정 보정에서 유의한 군집이 없습니다. 회색은 비유의 격자입니다.": "No significant clusters at the selected significance level and multiple-testing correction. Gray cells are nonsignificant.",
    "토양수분은 변위가 아닙니다. 누적 변위 시계열을 선택하세요.": "Select a cumulative displacement time series to analyze slope. The selected data contains soil moisture.",
    "날짜가 있는 누적 변위 timeseries HDF5를 선택하세요. 속도·위상·고도만으로는 분석할 수 없습니다.": "Select a cumulative displacement time series HDF5 with dates. Velocity, phase or elevation alone cannot support this analysis.",
    "원본 격자의 좌표계가 필요합니다.": "The coordinate reference system of the source grid is required.",
    "누적 변위 단위가 m, cm 또는 mm여야 합니다.": "Cumulative displacement units must be m, cm or mm.",
    "시계열 날짜와 관측 수가 일치하지 않습니다.": "The time series date and observation counts differ.",
    "선택 범위가 원본 격자 밖입니다.": "The selection is outside the source grid.",
    "선택 범위의 시계열이 큽니다. 범위를 줄여 주세요(준비 메모리 512 MB 제한).": "Reduce the selected time series extent to fit the 512 MB preparation limit.",
    "동서 변위만으로는 높이 변화를 계산할 수 없습니다. E/U 결합 결과 또는 수직 변위 결과를 선택하세요.": "Select a combined E/U or vertical displacement result. East–west displacement alone cannot determine height changes.",
    "원본 파일이 바뀌었습니다. 자료를 다시 불러온 뒤 분석하세요.": "The source file changed. Reload it before analysis.",
    "여러 보정 시계열이 있습니다. 사용할 timeseries 산출물을 결과 보기에서 직접 선택하세요.": "Multiple corrected time series are available. Select the intended timeseries product in the results viewer.",
}
EN_KO = {v:k for k,v in KO_EN.items()}

# These templates contain only numeric payloads. Match both languages so that
# restored widgets and statuses created after a language change behave alike.
_NUM = r'([+−-]?[\d,.]+)'
_FORMATS = (
    ('행 {}–{}, 열 {}–{} · {} 격자','Rows {}–{}, columns {}–{} · {} cells'),
    ('{} × {} 격자 · {} 시점','{} × {} cells · {} epochs'),
    ('연속 사면 · 3D · {}개 띠','Continuous slope · 3D · {} strips'),
    ('원본 띠 폭 {}–{} m','Native strip width {}–{} m'),
    ('유효 사면 {} / {}','Valid slopes {} / {}'),
    ('경사각 {}° ~ {}°','Slope angle {}° ~ {}°'),
    ('수평거리 {} m · 고도차 {} m · 실제 연결선 경사각 {}° · 변화 {}° · 횡이동 A {} / B {} m',
     'Horizontal distance {} m · Elevation difference {} m · Measured line angle {}° · Change {}° · Transverse motion A {} / B {} m'),
    ('사면부분 {}','Slope section {}'),
    ('사면부분 {} 선택','Slope section {} selected'),
    ('maskTempCoh (설정 {})','maskTempCoh (setting {})'),
    ('평균 공간 코히런스 표시 마스크 ≥ {} (추가)','Additional mean spatial coherence display mask ≥ {}'),
    ('평균 공간 코히런스 표시 마스크 (추가) ≥ {}','Additional mean spatial coherence display mask ≥ {}'),
    ('시간 + 평균 공간 표시 마스크 (추가) ≥ {}','Temporal and mean spatial coherence display masks ≥ {}'),
)
_NUMERIC = tuple((re.compile(re.escape(ko).replace(r'\{\}',_NUM)),
                  re.compile(re.escape(en).replace(r'\{\}',_NUM)),ko,en)
                 for ko,en in _FORMATS)

for label, english in (('SME2 표층수분','SME2 surface soil moisture'),('GUNW LOS 변위','GUNW LOS displacement')):
    for ko,en in (
        ('원본 제품이 없습니다. 데이터 입력에서 해당 제품을 추가하세요.',
         'has no source products. Add the corresponding product in Data Input.'),
        ('결과를 불러오는 중입니다.','results are loading.'),
        ('분석 결과가 없습니다. 데이터 입력에서 분석을 완료하면 이곳에 표시됩니다.',
         'has no analysis results. Run the analysis in Data Input to display them here.'),
    ):
        KO_EN[f'{label} {ko}']=f'{english} {en}'
        EN_KO[f'{english} {en}']=f'{label} {ko}'

_HINT_KO='Shift + 드래그 · 선택 영역 통계   |   클릭 · 지점 시계열   |   '
_HINT_EN='Shift+drag for area statistics   |   Click for a point time series   |   '

_RESULT_PREFIX = re.compile(r'((?:(?:MintPy|SME2) · )?.+?\.(?:h5|he5|hdf5|tif|tiff)) · (.+)',re.IGNORECASE)

def translate_workspace(value, code):
    if code == 'ja':
        from .analysis_captions import render
        from .ui_messages import reviewed
        if value.startswith('# '):
            label = translate_workspace(value[2:], code)
            return '# ' + label if label else None
        if '\nmintpy.' in value:
            header, lines = value.split('\n', 1)
            label = translate_workspace(header, code)
            return label + '\n' + lines if label else None
        return reviewed(value, code) or render(value, code)
    mapping,reverse=(KO_EN,EN_KO) if code=='en' else (EN_KO,KO_EN)
    if value in mapping:return mapping[value]
    if value in reverse:return value
    if len(value)>8192:return None
    if '\n\n' in value:
        hint,field=value.split('\n\n',1)
        # Spatial parameter help appends the original English field name after
        # the full explanation. Both are presentation, not a user-entered value.
        if hint in KO_EN and re.fullmatch(r'[A-Za-z][A-Za-z0-9 ,.=()/·:;_–°-]+',field):
            return KO_EN[hint] if code=='en' else hint
    filename=_RESULT_PREFIX.fullmatch(value)
    if filename:
        payload,description=filename.groups()
        translated=translate_workspace(description,code)
        if translated is not None:return payload+' · '+translated
    if value.startswith('# '):
        comment=translate_workspace(value[2:],code)
        if comment is not None:return '# '+comment
    if '\nmintpy.' in value:
        help_text,lines=value.split('\n',1)
        translated=translate_workspace(help_text,code)
        if translated is not None:return translated+'\n'+lines
    for ko,en,before,after in _NUMERIC:
        match=ko.fullmatch(value) or en.fullmatch(value)
        if match:return (after if code=='en' else before).format(*match.groups())
    if value=='maskTempCoh (저장된 기준)' or value=='maskTempCoh (saved threshold)':
        return 'maskTempCoh (saved threshold)' if code=='en' else 'maskTempCoh (저장된 기준)'
    for hint in (_HINT_KO,_HINT_EN):
        if value.startswith(hint):
            mask=value[len(hint):]
            return (_HINT_EN if code=='en' else _HINT_KO)+(translate_workspace(mask,code) or mask)
    for suffix in ('원본 · 별도 표시 마스크 미적용','Original · No additional display mask'):
        if value.endswith(' · '+suffix):
            label=value[:-(len(suffix)+3)]
            prefix=translate_workspace(label,code)
            if prefix is not None:return prefix+' · '+translate_workspace(suffix,code)
    # Only join a composite when every label is recognized. Paths and
    # unrecognized scientific payloads are handled by the caller.
    for separator in ('\n',' · '):
        if separator in value:
            parts=value.split(separator)
            labels=[translate_workspace(v,code) if v else '' for v in parts]
            if all(label is not None for label in labels):return separator.join(labels)
    return None

"""Reviewed, reversible text shared by menus, connection indicators and engine status.

Lookups use the entire message. Identifiers, paths, user text and raw logs are not
translated by word substitution. Runtime templates only consume named UI events.
"""
from __future__ import annotations

import re

_INDEX = {'ko': 0, 'en': 1, 'ja': 2}
_TEXT = {}


def _add(ko, en, ja, *aliases):
    row = (ko, en, ja)
    for source in (*row, *aliases):
        _TEXT[source] = row


for _row in (
    ('어두운 모드', 'Dark mode', 'ダーク', '다크 모드', 'ダークモード'),
    ('밝은 모드', 'White mode', 'ライト', '화이트 모드', 'ライトモード'),
    ('다른 이름으로 저장…', 'Save As…', '名前を付けて保存…'),
    ('다른 이름으로 저장', 'Save As', '名前を付けて保存'),
    ('MintPy 산출물', 'MintPy outputs', 'MintPy出力'),
    ('파일 표시 오류', 'File display error', 'ファイル表示エラー'),
    ('자료 목록', 'Assets', 'データ一覧'),
    ('간섭쌍 폴더', 'Interferogram folder', '干渉ペアのフォルダー'),
    ('궤도 방향 · 데이터 체크 후 표시', 'Orbit direction · shown after data check', '軌道方向・データ確認後に表示'),
    ('1  데이터 체크', '1  Data check', '1  データ確認'),
    ('2  MintPy 검증', '2  MintPy validation', '2  MintPy検証'),
    ('3  해석 시작', '3  Start analysis', '3  解析開始'),
    ('대기', 'Waiting', '待機中'),
    ('입력 대기', 'Waiting for input', '入力待ち'),
    ('간섭쌍 폴더를 선택하고 데이터 체크를 실행하세요.', 'Select an interferogram folder and run the data check.', '干渉ペアのフォルダーを選択し、データ確認を実行してください。'),
    ('전체 검사 보고서', 'Full check report', '確認レポート全体'),
    ('검사 중단', 'Stop check', '確認を中止'),
    ('지도에서 영역 선택', 'Select area on map', '地図で範囲を選択'),
    ('선택 영역 지우기', 'Clear selected area', '選択範囲をクリア'),
    ('저장된 구역이 없습니다. 데이터 확인으로 래스터 경계를 불러오세요.', 'No saved area. Check Data to load raster outlines.', '保存済みの範囲がありません。データ確認でラスターの境界を読み込んでください。'),
    ('기준 날짜', 'Reference date', '基準日'),
    ('자동 (잔차 오차 최소)', 'Automatic (lowest residual error)', '自動（残差が最小）'),
    ('마지막 단계', 'Last step', '最終ステップ'),
    ('변위 및 속도 추정', 'Estimate Displacement & Velocity', '変位と速度の推定'),
    ('메모리', 'Memory', 'メモリ'),
    ('추가 설정', 'Additional settings', '追加設定'),
    ('InSAR 입력', 'InSAR input', 'InSAR入力'),
    ('ASC + DESC 결합', 'ASC + DESC combination', 'ASC + DESC 結合'),
    ('분석 중지', 'Stop Analysis', '解析を停止'),
    ('결과 폴더 열기', 'Open Results Folder', '結果フォルダーを開く'),
    ('로그 표시', 'Show Log', 'ログを表示'),
    ('입력 파일 선택', 'Select Input File', 'ファイル選択'),
    ('입력 폴더 선택', 'Select Input Folder', 'フォルダー選択'),
    ('선택 제거', 'Remove selected', '選択解除'),
    ('입력 파일', 'Input Files', '入力ファイル'),
    ('분석 결과', 'Analysis Results', '解析結果'),
    ('2  표층수분 분석 시작', '2  Start soil moisture analysis', '2  表層土壌水分の解析を開始'),
    ('입력 파일을 선택하면 GUNW / SME2를 검사합니다.', 'Select files to detect GUNW / SME2.', '入力ファイルを選択すると、GUNW / SME2を確認します。'),
    ('GUNW 분석용 실제 고도 DEM', 'Actual elevation DEM for GUNW analysis', 'GUNW解析用の標高DEM'),
    ('DEM 수직 기준', 'DEM vertical datum', 'DEMの鉛直基準'),
    ('수직 기준 확인 필요', 'Vertical datum confirmation required', '鉛直基準の確認が必要'),
    ('공식 보정층', 'Official corrections', '公式補正レイヤー'),
    ('이온권', 'Ionosphere', '電離層'),
    ('대류권', 'Troposphere', '対流圏'),
    ('고체지구조석', 'Solid Earth tides', '固体地球潮汐'),
    ('DEM 잔차 추정 · 관측 6개 이상', 'DEM residual estimation · at least 6 acquisitions', 'DEM残差の推定・6回以上の観測が必要'),
    ('LOS 변위(m) · 속도(m/year)', 'LOS displacement (m) · velocity (m/year)', 'LOS変位（m）・速度（m/年）'),
    ('변위 · GUNW', 'Displacement · GUNW', '変位・GUNW'),
    ('표층수분 · SME2', 'Surface moisture · SME2', '表層土壌水分・SME2'),
    ('NISAR 입력', 'NISAR input', 'NISAR入力'),
    ('분석 도구', 'Analysis Tools', '解析ツール'),
    ('Sentinel-1 버스트 또는 전체 SLC로 만든 ASF HyP3 간섭쌍을 사용합니다. ZIP은 먼저 압축을 풀고 폴더를 선택하세요. 원본 SLC SAFE는 자료 검색/처리에서 간섭쌍 생성이 먼저 필요합니다.', 'Use ASF HyP3 interferograms produced from Sentinel-1 bursts or full SLC scenes. Extract each ZIP before choosing its folder. For raw SLC SAFE data, first generate interferograms in Data Research.', 'Sentinel-1のバーストまたはSLCシーン全体からASF HyP3で作成した干渉ペアを使用します。ZIPは解凍してからフォルダーを選択してください。元のSLC SAFEを使う場合は、先にデータ検索・処理で干渉ペアを作成してください。'),
    ('타원체고 DEM (m)', 'Ellipsoidal height DEM (m)', '楕円体高DEM（m）'),
    ('제품 정의의 권장 품질만 분석', 'Use recommended product quality only', '製品定義の推奨品質だけを解析'),
    ('200 m 표층 체적수분율(m³/m³) · 날짜별 통계·변화량\nPROVISIONAL 제품 · 사면 내부 수분량과 구분하세요.', '200 m surface volumetric soil moisture (m³/m³) · statistics and changes by date\nProvisional product. This measures surface moisture only.', '200 mの表層体積含水率（m³/m³）・日別の統計と変化量\n暫定製品です。斜面内部の水分量とは区別してください。'),
    ('DEM 잔차 추정은 관측 6개 이상과 기준선 독립성 검사를 통과해야 실행됩니다.', 'DEM residual estimation requires six or more acquisitions and independent baselines.', 'DEM残差の推定には6回以上の観測と基線の独立性が必要です。'),
    ('관측 6개 이상과 기준선 독립성 검사를 통과해야 실행됩니다.', 'Requires at least six acquisitions and an independent baseline check.', '6回以上の観測と基線の独立性の確認が必要です。'),
    ('V11 전용 저장 위치와 쓰기 권한을 확인합니다.', 'Checking the V11 storage folder and write permissions.', 'V11専用の保存先と書き込み権限を確認しています。'),
    ('패키지와 좌표변환·래스터 입출력을 확인합니다.', 'Checking packages, coordinate transformations and raster I/O.', 'パッケージ、座標変換、ラスター入出力を確認しています。'),
    ('V11 전용 Miniforge의 실행 상태를 확인합니다.', 'Checking that Miniforge for V11 runs correctly.', 'V11専用Miniforgeの動作を確認しています。'),
    ('설치 파일을 다운로드하고 SHA256을 확인합니다.', 'Downloading the installer and checking its SHA256 hash.', 'インストーラーをダウンロードしてSHA256を確認しています。'),
    ('전용 Python 설치 관리자의 파일을 압축 해제합니다.', 'Extracting the dedicated Python installer.', '専用Pythonインストーラーのファイルを展開しています。'),
    ('검증된 145개 패키지를 다운로드하고 설치합니다. 호환 조합을 다시 계산하지 않습니다.', 'Downloading and installing the 145 verified packages with pinned versions.', '検証済みの145パッケージを指定バージョンでダウンロードしてインストールしています。'),
    ('검증된 67개 Python 패키지를 설치하고 파일 해시를 확인합니다. 버전 검색과 소스 빌드를 하지 않습니다.', 'Installing 67 verified Python packages and checking file hashes. Versions are pinned and no source build is needed.', '検証済みのPythonパッケージ67個をインストールし、ハッシュを確認しています。バージョン検索とソースビルドは行いません。'),
    ('패키지·GDAL/PROJ·좌표변환·GeoTIFF·의존성을 검사합니다.', 'Checking packages, GDAL/PROJ, coordinate transformations, GeoTIFF and dependencies.', 'パッケージ、GDAL/PROJ、座標変換、GeoTIFF、依存関係を確認しています。'),
    ('검증된 V11 엔진의 경로를 저장합니다.', 'Saving the path to the verified V11 engine.', '検証済みV11エンジンのパスを保存しています。'),
    ('설치 활동 정보 갱신을 기다리고 있습니다. 현재 진행 여부를 확인할 수 없습니다.', 'Waiting for an installer activity update. Current progress is unknown.', 'インストーラーの活動情報の更新を待っています。現在の進行状況は不明です。'),
    ('원본 · 별도 표시 마스크 미적용', 'Original · No additional display mask', '元データ・追加表示マスクなし'),
    ('현재 보기', 'Current view', '現在の表示'),
    ('현재 보기 · 원본 · 별도 표시 마스크 미적용', 'Current view · Original · No additional display mask', '現在の表示・元データ・追加表示マスクなし'),
    ('시간 마스크', 'Temporal mask', '時間マスク'),
    ('maskTempCoh (저장된 기준)', 'maskTempCoh (saved threshold)', 'maskTempCoh（保存済みのしきい値）'),
    ('역산 수 파일 없음 · 날짜 연결 미확인', 'No inversion counts · date connectivity unknown', '逆解析の観測数なし · 日付の接続未確認'),
    ('V11 저장 위치는 링크/정션일 수 없습니다.', 'The V11 storage folder cannot be a link or junction.', 'V11の保存先にはリンクやジャンクションを使用できません。'),
    ('원본과 V11 저장 위치는 서로 같은 폴더이거나 포함 관계일 수 없습니다.', 'The original folder and V11 storage folder must be distinct. Neither can contain the other.', '元のフォルダーとV11の保存先には、同一のフォルダーや親子関係にあるフォルダーを指定できません。'),
    ('다른 V11 실행 상태를 확인할 수 없습니다. 다른 창을 닫고 다시 시도하세요.', 'Unable to verify other V11 processes. Close other windows and try again.', '他のV11の実行状況を確認できません。他のウィンドウを閉じて再試行してください。'),
    ('다른 V11 창을 닫은 뒤 프로젝트를 삭제하세요.', 'Close the other V11 window before deleting a project.', '他のV11ウィンドウを閉じてからプロジェクトを削除してください。'),
    ('이 프로젝트의 작업을 중단하는 중입니다.', 'Stopping this project’s work.', 'このプロジェクトの処理を停止しています。'),
    ('프로젝트 삭제가 끝난 뒤 전환하거나 닫으세요.', 'Wait for project deletion before switching or closing.', 'プロジェクトの削除が完了してから切り替えるか閉じてください。'),
    ('진행 중인 프로젝트 삭제가 끝날 때까지 기다리세요.', 'Wait for the current project deletion to finish.', '実行中のプロジェクト削除が完了するまでお待ちください。'),
    ('프로젝트 경로를 확인할 수 없습니다.', 'The project path could not be verified.', 'プロジェクトのパスを確認できません。'),
    ('프로젝트 삭제 경로가 일치하지 않습니다.', 'The project deletion paths do not match.', 'プロジェクトの削除先パスが一致しません。'),
    ('삭제(D)', 'Delete (D)', '削除(D)'),
    ('선택한 지점은 역산되지 않았거나 날짜 연결망이 끊겨 침하판과 비교할 수 없습니다.', 'The selected point was not inverted or has a disconnected date network and cannot be compared with the settlement plate.', '選択した地点は逆解析が未実施、または観測日ネットワークが分断されているため、沈下板と比較できません。'),
    ('분석 결과 저장', 'Save analysis result', '解析結果を保存'),
    ('다른 이름으로 저장...', 'Save As...', '名前を付けて保存...'),
    ('파일(&F)', '&File', 'ファイル(&F)'),
    ('편집(&E)', '&Edit', '編集(&E)'),
    ('삽입(&I)', '&Insert', '挿入(&I)'),
    ('보기(&V)', '&View', '表示(&V)'),
    ('프로젝트(&P)', '&Projects', 'プロジェクト(&P)'),
    ('도움말(&H)', '&Help', 'ヘルプ(&H)'),
    ('새 프로젝트…', 'New Project…', '新規プロジェクト…'),
    ('프로젝트 열기…', 'Open Project…', 'プロジェクトを開く…'),
    ('프로젝트 저장', 'Save Project', 'プロジェクトを保存'),
    ('열린 프로젝트 모두 저장', 'Save All Open Projects', '開いているプロジェクトをすべて保存'),
    ('현재 프로젝트 닫기', 'Close Current Project', '現在のプロジェクトを閉じる'),
    ('프로젝트 폴더 열기', 'Open Project Folder', 'プロジェクトフォルダーを開く'),
    ('시작 화면으로', 'Return to Main', 'スタート画面へ戻る'),
    ('종료', 'Exit', '終了'),
    ('실행 취소', 'Undo', '元に戻す'), ('다시 실행', 'Redo', 'やり直す'),
    ('잘라내기', 'Cut', '切り取り'), ('복사', 'Copy', 'コピー'),
    ('붙여넣기', 'Paste', '貼り付け'), ('모두 선택', 'Select All', 'すべて選択'),
    ('입력 자료 폴더…', 'Input Data Folder…', '入力データフォルダー…'),
    ('자료 파일…', 'Data File…', 'データファイル…'), ('결과 파일…', 'Result Files…', '結果ファイル…'),
    ('자료검색', 'Data Research', 'データ検索'), ('데이터 인풋', 'Data Input', 'データ入力'),
    ('MintPy 도구', 'MintPy Tools', 'MintPyツール'), ('결과 보기', 'Results Viewer', '結果表示'),
    ('엔진 및 도움말', 'Engine & Help', 'エンジンとヘルプ'),
    ('프로젝트 자료 및 실행 기록', 'Project Assets & Run History', 'プロジェクト資料と実行履歴'),
    ('Moran 공간분석', 'Moran spatial analysis', 'Moran空間分析'),
    ('결과 화면 확대', 'Expand Result View', '結果表示を拡大'),
    ('처리 로그 표시 전환', 'Show / Hide Processing Log', '処理ログを表示・非表示'),
    ('전체 화면 전환', 'Toggle Full Screen', '全画面表示の切り替え'),
    ('사용 안내서', 'InSAR User Guide', 'InSARユーザーガイド'),
    ('모듈 개발 계획', 'Module Roadmap', 'モジュール開発計画'),
    ('Satellite Studio 정보', 'About Satellite Studio', 'Satellite Studioについて'),
    ('열린 프로젝트', 'OPEN PROJECTS', '開いているプロジェクト'),
    ('열린 프로젝트 없음', 'No open projects', '開いているプロジェクトはありません'),
    ('최근 프로젝트', 'RECENT PROJECTS', '最近のプロジェクト'),
    ('언어', 'Language', '言語'), ('열기', 'Open', '開く'),
    ('저장 폴더 열기', 'Open saved folder', '保存先を開く'),
    ('파일 위치 다시 연결…', 'Relink file…', 'ファイルの場所を再指定…'),
    ('최근 목록에서 제거', 'Remove from Recent', '履歴から削除', 'Recent에서 삭제'),
    ('최근 목록 비우기', 'Clear Recent', '履歴を消去', 'Recent 전체 비우기'),
    ('ASF 계정 확인 중…', 'Verifying ASF account…', 'ASFアカウントを確認中…'),
    ('HyP3 · 로그인 필요', 'HyP3 · Sign in required', 'HyP3・サインインが必要です'),
    ('자동 판별', 'Auto-detect', '自動判定'),
    ('격자 / 관측', 'Grid / obs.', '格子 / 観測'),
    ('검사 전', 'Unchecked', '確認前'),
    ('구조 확인', 'Structure checked', '構造確認済み'),
    ('분석 설정', 'Analysis settings', '解析設定', 'Analysis setup'),
    ('프로젝트를 선택하세요', 'Select a project', 'プロジェクトを選択'),
    ('공간분석 결과를 선택하세요', 'Select a spatial result', '空間解析結果を選択'),
    ('수직변위 (U)', 'Vertical (U)', '鉛直変位（U）'),
    ('동서변위 (E)', 'East–West (E)', '東西変位（E）'),
    ('결합 결과의 유효 영역', 'Valid area of the combined result', '結合結果の有効範囲'),
    ('별도 품질 마스크 미적용', 'No additional quality mask', '追加品質マスクなし'),
    ('초 / 군집', 's / group', '秒/グループ', 's/group'),
    (' 초 / 군집', ' s / group', ' 秒/グループ', ' s/group'),
    (' cm/년', ' cm/year', ' cm/年'),
    ('첫 분석 시작', 'Start your first analysis', '最初の解析を開始'),
    ('다운로드', 'Downloads', 'ダウンロード'),
    ('MintPy · GUNW 변위', 'MintPy · GUNW displacement', 'MintPy・GUNW変位'),
    ('SME2 · 표층수분', 'SME2 · Surface soil moisture', 'SME2・表層土壌水分'),
    ('시계열 (m)', 'Time series (m)', '時系列（m）'),
    ('관측 시각', 'Acquisition time', '観測時刻'),
    ('다중 기하 · 상승 + 하강', 'Multi-Geometry · Ascending + Descending', '複数の観測方向・昇交と降交', 'Multi-Geometry · 상승 + 하강'),
    ('최대 조건수 (선택)', 'Maximum condition number (optional)', '条件数の上限（任意）'),
    ('최종 LOS 시계열과 해당 기하 파일을 선택하세요. 확인된 미역산 칸과 날짜망이 끊긴 칸은 제외합니다.',
     'Select final LOS series and matching geometry. Where available, cells with no inversion or disconnected dates are excluded.',
     '最終LOS時系列と対応する観測幾何ファイルを選択してください。未計算または日付網の分断が確認されたセルを除外します。'),
    ('SME2 권장값 분석에 필요한 품질 플래그가 없거나 정의를 알 수 없습니다. 품질 필터 설정을 확인하세요.',
     'The quality flags required for recommended SME2 data are missing or undefined. Check the quality filter.',
     'SME2推奨値の解析に必要な品質フラグが存在しないか、定義が不明です。品質フィルターを確認してください。'),
    ('HyP3 기본 입력에는 ionStack.h5가 없습니다. 전리층 보정을 끄거나 별도 전리층 자료를 갖춘 MintPy 작업을 사용하세요.',
     'Default HyP3 inputs do not include ionStack.h5. Disable ionospheric correction or use a MintPy run with separate ionospheric data.',
     '標準のHyP3入力にionStack.h5は含まれません。電離層補正を無効にするか、別途電離層データを用意したMintPy処理を使用してください。'),
    ('조건수 상한은 1 이상의 유한한 수로 입력하거나 비워 두세요.',
     'Enter a finite maximum condition number of at least 1, or leave it blank.',
     '条件数の上限には1以上の有限値を入力するか、空欄にしてください。'),
    ('이전 NISAR 기하 파일의 방위각이 90도 어긋났을 수 있습니다. 최신 버전에서 기하 파일을 다시 만드세요.',
     'The azimuth in older NISAR geometry files may be off by 90°. Recreate the geometry file in the latest version.',
     '旧版のNISAR観測幾何ファイルでは方位角が90度ずれている可能性があります。最新版で再作成してください。'),
    ('ASTER 지형 · 독립 기준', 'ASTER terrain · independent reference', 'ASTER地形・独立した参照データ'),
    ('ASTER 검색 / 다운로드', 'Search / download ASTER', 'ASTERの検索・ダウンロード'),
    ('ASTER 고도 보기', 'View ASTER elevation', 'ASTER標高を表示'),
    ('xmin, ymin, xmax, ymax · 기준 좌표계 · 비움 = 공통 범위',
     'xmin, ymin, xmax, ymax · reference CRS · leave blank for common coverage',
     'xmin, ymin, xmax, ymax・基準座標系・空欄の場合は共通範囲'),
    ('데이터 인풋에서 먼저 파일 검사를 완료하세요.', 'Complete the file check in Data Input first.',
     'データ入力で先にファイルの確認を完了してください。', 'Data Input에서 먼저 파일 검사를 완료하세요.'),
    ('자료검색에서 분석 구역을 선택하세요.', 'Select the analysis area in Data Research.',
     'データ検索で解析範囲を選択してください。', 'Data Research에서 분석 구역을 선택하세요.'),
    ('NISAR GUNW 간섭쌍은 LOS 변위 해석, SME2 제품은 표층수분 분석에 사용합니다. 같은 제품·궤도·프레임의 HDF5 파일을 선택하세요.',
     'Use NISAR GUNW interferograms for LOS displacement and SME2 products for surface soil moisture. Select HDF5 files with matching product, orbit and frame.',
     'NISAR GUNW干渉ペアはLOS変位解析に、SME2製品は表層土壌水分解析に使用します。製品・軌道・フレームが同じHDF5ファイルを選択してください。'),
    ('입력 검사가 완료되면 데이터 인풋에서 실행할 수 있습니다.',
     'Run from Data Input after the input check finishes.', '入力確認後にデータ入力から実行できます。',
     '입력 검사가 완료되면 Data Input에서 실행할 수 있습니다.'),
    ('2  MintPy 해석 시작', '2  Start MintPy analysis', '2  MintPy解析を開始'),
    ('AI 에이전트 미연결', 'AI Agent Disconnected', 'AIエージェント未接続'),
    ('AI 에이전트 연결 완료', 'AI Agent Connected', 'AIエージェント接続済み'),
    ('AI 에이전트 연결 사용', 'Enable AI agent control', 'AIエージェント接続を有効にする'),
    ('현재 에이전트 연결 해제', 'Disconnect current agent', '現在のエージェントを切断'),
    ('연결 정보 폴더 열기', 'Open connection information folder', '接続情報フォルダーを開く'),
    ('연결된 에이전트: ', 'Connected agent: ', '接続中のエージェント：'),
    ('\n관찰 모드', '\nObserve mode', '\n観察モード'), ('\n지원 모드', '\nAssist mode', '\n支援モード'),
    ('\n현재 프로그램의 기능만 제어합니다. 마우스·키보드 입력은 점유하지 않습니다.',
     '\nControls only this application; your mouse and keyboard remain available.',
     '\nこのアプリのみを操作します。マウスやキーボードは引き続き使用できます。'),
    ('이 검증 실행에서는 에이전트 연결이 꺼져 있습니다.', 'Agent control is disabled for this verification run.', '検証中のためエージェント接続は無効です。'),
    ('로컬 연결 정보를 만들 수 없습니다. 연결 사용을 다시 눌러 시도하세요.', 'The local endpoint could not be created. Enable the connection to retry.', 'ローカル接続情報を作成できません。接続を再度有効にしてください。'),
    ('메뉴에서 AI 에이전트 연결 사용을 켜세요.', 'Enable agent control from this menu.', 'メニューでAIエージェント接続を有効にしてください。'),
    ('인증된 에이전트 연결을 기다리는 중입니다.', 'Waiting for an authenticated agent connection.', '認証済みエージェントの接続を待っています。'),
    ('Codex 앱을 열 수 없습니다.', 'Could not open Codex.', 'Codexを開けませんでした。'),
    ('엔진이 설치되지 않았습니다. MintPy 엔진을 설치하세요.', 'Engine not installed · Install MintPy Engine to begin', 'エンジンが未インストールです。MintPyエンジンをインストールしてください。'),
    ('사용 가능한 엔진이 없습니다. MintPy 엔진 설치를 실행하세요.', 'No working engine found · Install MintPy Engine to create a V11 engine', '使用可能なエンジンがありません。MintPyエンジンをインストールしてください。'),
    ('MintPy 도구와 옵션을 불러오는 중…', 'Loading MintPy tools and options...', 'MintPyツールとオプションを読み込み中…'),
    ('엔진 연결 실패', 'Engine connection failed', 'エンジン接続に失敗しました'),
    ('MintPy 엔진 설치 준비 중', 'Preparing to install MintPy', 'MintPyのインストールを準備中'),
    ('엔진 설치 실패 · 설치 로그에서 단계와 원인 확인', 'Engine installation failed. Check the installation log for the step and cause.', 'エンジンのインストールに失敗しました。ログで手順と原因を確認してください。'),
    ('설치 경로 확인', 'Checking installation path', 'インストール先を確認中'),
    ('기존 V11 엔진 검증', 'Validating the existing V11 engine', '既存のV11エンジンを検証中'),
    ('전용 Python 설치 관리자 확인', 'Checking the Python installer', '専用Pythonインストーラーを確認中'),
    ('Miniforge 다운로드', 'Downloading Miniforge', 'Miniforgeをダウンロード中'),
    ('Miniforge 설치', 'Installing Miniforge', 'Miniforgeをインストール中'),
    ('고정된 과학계산 패키지 설치', 'Installing pinned scientific packages', '指定バージョンの科学計算パッケージをインストール中'),
    ('고정된 MintPy 패키지 설치', 'Installing pinned MintPy packages', '指定バージョンのMintPyパッケージをインストール中'),
    ('설치 결과 검증', 'Verifying installation', 'インストール結果を検証中'),
    ('엔진 연결 정보 저장', 'Saving engine settings', 'エンジン接続情報を保存中'),
    ('설치 로그 열기', 'Open installation log', 'インストールログを開く'),
    ('V11 엔진 검증', 'V11 engine validation', 'V11エンジン検証'),
):
    _add(*_row)


_NISAR = """NISAR

1. Data Research에서 ASF 검색·다운로드와 OSM 구역 선택
2. Data Input에 같은 제품·궤도·프레임 파일 추가
3. GUNW는 실제 DEM과 MintPy, SME2는 별도 수분 분석
4. Results Viewer에서 자유 이동·확대, 클릭 지점 값, 시계열·CSV

수분: 원본 200 m급 격자를 더 세밀한 관측으로 바꾸지 않습니다.
변위: LOS 방향이며 지표 수직 변위로 자동 변환하지 않습니다.
3D: DEM을 선택하면 지형 위에 표시합니다. DEM이 없으면 측정값 표면이라고 표시합니다."""
_add(_NISAR.replace('Data Research', '자료검색').replace('Data Input', '데이터 인풋').replace('Results Viewer','결과 보기'),
     """NISAR

1. Search ASF, download data and select the area on the map in Data Research.
2. In Data Input, add files for the same product, orbit and frame.
3. Use a DEM and MintPy for GUNW. Process SME2 soil moisture separately.
4. In Results Viewer, pan, zoom, inspect a point and export time series as CSV.

SME2 retains the original resolution of about 200 m.
LOS displacement is not automatically converted to vertical motion.
The 3D view uses the selected DEM or displays a surface of measured values.""",
     """NISAR

1. データ検索でASFを検索し、データを取得して地図上で範囲を選択します。
2. データ入力で製品・軌道・フレームが同じファイルを追加します。
3. GUNWにはDEMとMintPyを使い、SME2の土壌水分は別途解析します。
4. 結果表示で移動・拡大、地点の確認、時系列のCSV出力ができます。

土壌水分は元の約200 mの解像度を保ちます。
LOS変位を鉛直変位に自動変換することはありません。
3Dでは選択したDEMを使用し、DEMがない場合は測定値の表面を表示します。""", _NISAR)

for _ko, _en, _ja in (('SME2 표층수분','SME2 surface soil moisture','SME2表層土壌水分'),
                      ('GUNW LOS 변위','GUNW LOS displacement','GUNW LOS変位')):
    for _k,_e,_j in (
        ('원본 제품이 없습니다. 데이터 입력에서 해당 제품을 추가하세요.',
         'has no source products. Add the corresponding product in Data Input.',
         'の元データがありません。データ入力で製品を追加してください。'),
        ('결과를 불러오는 중입니다.','results are loading.','の結果を読み込み中です。'),
        ('분석 결과가 없습니다. 데이터 입력에서 분석을 완료하면 이곳에 표시됩니다.',
         'has no analysis results. Run the analysis in Data Input to display them here.',
         'の解析結果がありません。データ入力で解析を実行すると、ここに結果が表示されます。'),
    ):
        _add(f'{_ko} {_k}',f'{_en} {_e}',_ja+_j)


_NETWORK = re.compile(
    r'미역산 (?P<missing>\d[\d,]{0,31})칸·날짜망 분리 (?P<disconnected>\d[\d,]{0,31})칸 제외 · 연결 미확인 (?P<unknown>\d[\d,]{0,31})칸$'
)


_RESULT_PREFIXES = (
    ('자료: ', 'Data: ', 'データ：'),
    ('지도: ', 'Map: ', '地図：'),
    ('그림: ', 'Figure: ', '図：'),
    ('보고서: ', 'Report: ', 'レポート：'),
    ('텍스트: ', 'Text: ', 'テキスト：'),
    ('표: ', 'Table: ', '表：'),
    ('결과: ', 'Result: ', '結果：'),
    ('파일 표시 오류: ', 'File display error: ', 'ファイル表示エラー：'),
    ('MintPy 산출물 · ', 'MintPy outputs · ', 'MintPy出力・'),
)


def reviewed(value, code):
    idx = _INDEX.get(code)
    if idx is None:
        return None
    row = _TEXT.get(value)
    if row:
        return row[idx]
    if code == 'ja' and (': ' in value or value.startswith(('MintPy 산출물 · ', 'MintPy outputs · '))):
        # Only replace the field name. Paths, IDs and names are user data.
        for korean, english, japanese in _RESULT_PREFIXES:
            for prefix in (korean, english):
                if value.startswith(prefix):
                    return japanese + value[len(prefix):]
    if value in {'m', 'cm', 'mm', 'km', 'm/yr', 'cm/yr', 'mm/yr', 'm²', '°', 'dB'}:
        return value
    if '\t' in value:
        title, separator, shortcut = value.partition('\t')
        if title in _TEXT:
            return _TEXT[title][idx]+separator+shortcut
    if value.startswith(('Shift + 드래그', 'Shift+drag for area statistics')):
        for source in ('Shift + 드래그 · 선택 영역 통계   |   클릭 · 지점 시계열   |   ',
                       'Shift + 드래그 · 영역 통계  |  클릭 · 지점 선택  |  ',
                       'Shift+drag for area statistics   |   Click for a point time series   |   '):
            if value.startswith(source):
                from .localization import translate
                hint = ('Shift + 드래그 · 선택 영역 통계   |   클릭 · 지점 시계열   |   ',
                        'Shift+drag for area statistics   |   Click for a point time series   |   ',
                        'Shift+ドラッグで範囲の統計   |   クリックで地点の時系列   |   ')[idx]
                return hint + translate(value[len(source):], code)
    if '미역산 ' in value or value.endswith('역산 수 파일 없음 · 날짜 연결 미확인'):
        unavailable = '역산 수 파일 없음 · 날짜 연결 미확인'
        match = _NETWORK.search(value)
        if match or value.endswith(unavailable):
            from .localization import translate
            from satellite_studio_v4.core.network_quality import summary
            count = ({k:int(v.replace(',', '')) for k,v in match.groupdict().items()}
                     if match else {'unavailable':True})
            prefix = value[:match.start()] if match else value[:-len(unavailable)]
            if prefix.endswith(' · '):
                prefix = translate(prefix[:-3], code) + ' · '
            return prefix + summary(count, code)
    if 'maskTempCoh (' in value or '평균 공간 코히런스 표시 마스크 ≥ ' in value:
        pieces = value.split(' · ')
        parts = []
        for label in pieces:
            if label in _TEXT:
                parts.append(_TEXT[label][idx])
            elif match := re.fullmatch(r'maskTempCoh \(설정 (.+)\)', label):
                parts.append((label, f'maskTempCoh (setting {match[1]})', f'maskTempCoh（設定 {match[1]}）')[idx])
            elif match := re.fullmatch(r'평균 공간 코히런스 표시 마스크 ≥ ([\d.e+-]+) \(추가\)', label):
                parts.append((label, f'Additional mean spatial coherence mask ≥ {match[1]}', f'追加平均空間コヒーレンスマスク ≥ {match[1]}')[idx])
            else:
                parts.append(label)
        if parts != pieces:
            return ' · '.join(parts)
    if '설치 프로세스 ' in value or '설치 활동 정보 갱신' in value:
        prefix, separator, hint = value.rpartition('\n')
        if not separator or prefix not in _TEXT:
            prefix, separator, hint = value.partition(' · ')
            if not separator or prefix not in _TEXT:
                prefix, separator, hint = '', '', value
        translated = _TEXT[prefix][idx]+separator if prefix else ''
        if hint in _TEXT:
            return translated+_TEXT[hint][idx]
        if match := re.fullmatch(r'설치 프로세스 CPU 활동 확인 · (\d+)초 동안 새 로그 출력 없음',hint):
            return translated+(hint,f'Installer CPU activity detected · No new output for {match[1]} s',
                               f'インストーラーのCPU動作を確認・{match[1]}秒間ログ出力なし')[idx]
        if match := re.fullmatch(r'설치 프로세스 실행 중 · (\d+)초 동안 새 로그 출력 없음 \(정지로 단정하지 않습니다\)',hint):
            return translated+(hint,f'Installer running · No output for {match[1]} s. This can be normal.',
                               f'インストーラー実行中・{match[1]}秒間ログ出力なし（停止したとは限りません）')[idx]
    if code == 'ja':
        if match := re.fullmatch(r'Select All Shown \(([\d,]+)\)', value):
            return f'表示中の全項目を選択（{match[1]}）'
        if match := re.fullmatch(r'Download Selected Ready Jobs \(([\d,]+)\)', value):
            return f'選択した完了ジョブをダウンロード（{match[1]}）'
        if match := re.fullmatch(r'([\d,]+) / ([\d,]+) files complete and verified\. *', value):
            return f'{match[1]} / {match[2]} ファイルの取得・検証が完了しました。'
        if match := re.fullmatch(r'READY TO VALIDATE · ([\d,]+) pairs · ([\d,]+) acquisition dates', value):
            return f'検証準備完了・ペア{match[1]}件・観測日{match[2]}日'
    if value.startswith('Downloads ('):
        if match := re.fullmatch(r'Downloads \(([0-9,]+) active\)',value):
            return (f'다운로드 (진행 중 {match[1]}건)',value,f'ダウンロード（{match[1]}件進行中）')[idx]
    if value.startswith('MintPy '):
        if match := re.fullmatch(r'MintPy ([\w.+-]+) · ([0-9,]+) tools connected',value):
            return (f'MintPy {match[1]} · 도구 {match[2]}개 연결됨',value,f'MintPy {match[1]}・ツール{match[2]}件に接続済み')[idx]
    if ' · 전체 ' in value:
        if match := re.fullmatch(r'(.+?) · 전체 (\d+)분 (\d+)초 · 현재 단계 (\d+)분 (\d+)초',value):
            stage = _TEXT.get(match[1])
            if stage:
                return (value,
                        f'{stage[1]} · Total {match[2]}:{match[3]} · Step {match[4]}:{match[5]}',
                        f'{stage[2]}・合計{match[2]}分{match[3]}秒・この段階{match[4]}分{match[5]}秒')[idx]
    if value.startswith('엔진 설치·검증 완료'):
        if match := re.fullmatch(r'엔진 설치·검증 완료 · (\d+)분 (\d+)초',value):
            return (value,f'Engine installed and verified · {match[1]}:{match[2]}',
                    f'インストール・検証完了・{match[1]}分{match[2]}秒')[idx]
    return None

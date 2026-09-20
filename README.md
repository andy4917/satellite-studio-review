# Satellite Studio 0.1.0

## English

Satellite Studio is a Windows desktop application for running MintPy-based InSAR workflows and inspecting HDF5 and GeoTIFF results through a graphical interface.

The program keeps the packaged GUI separate from the external MintPy environment. Existing results can be viewed without MintPy, while analysis tools run through the Python executable of a connected MintPy environment.

### Implemented features

#### Guided HyP3 workflow

- Checks preprocessed HyP3 interferogram-pair folders before analysis.
- Verifies companion files, raster dimensions, coordinates, acquisition dates, and input consistency.
- Copies inputs into a separate analysis directory so the original data are not modified.
- Configures coherence threshold, memory budget, analysis extent, reference date, and advanced MintPy settings.
- Runs the MintPy smallbaselineApp workflow in an external process.

#### MintPy tool interface

- Exposes all 70 console entry points detected in MintPy 1.6.4.
- Provides automatically generated option forms for argparse-based tools.
- Includes a separate option form for the legacy multi_transect tool.
- Supports additional arguments and saving/loading tool settings as JSON.
- Records commands, logs, exit status, and job-request JSON files.
- Supports process cancellation and reports incomplete results.

#### Result viewer

- Opens HDF5 and GeoTIFF results without renaming the source files.
- Displays descriptive result labels while preserving original filenames, units, coordinates, and CRS.
- Provides 2D pan and zoom, original-pixel value lookup, date/slice selection, and pixel time-series plots.
- Links velocity maps to matching MintPy time-series files when their shape and coordinates agree.
- Provides an interactive 3D surface view of the current raster values.
- Exports PNG images, selected-pixel time-series CSV files, and original-resolution GeoTIFF files.

### Installation and engine connection

1. Install **SatelliteStudioSetup.exe** and launch Satellite Studio from the desktop shortcut.
2. Open **Engine & Help**.
3. Select the Python executable from an existing MintPy environment and choose **Connect Engine / Reload Tools**.
4. On a new PC, the application can create a separate MintPy environment through **Install MintPy Engine (Online)**. This step requires an internet connection.

The GUI includes its own Python runtime. The MintPy analysis engine remains an external environment and can be updated independently.

### Verified development results

The current development build was tested on Windows 11 x64 with MintPy 1.6.4.

- Core regression tests: 8 passed
- MintPy console tools listed: 70
- Generated argument/option fields: 878
- CLI help executions: 69 successful
- Representative tools executed successfully: info, spatial_average, generate_mask, subset, timeseries2velocity, view, and save_gdal
- Full workflow completed from 405 HyP3 interferogram pairs through time-series inversion, DEM-error correction, and velocity estimation
- Result reader verified with a 149 × 181 pixel dataset and 210 observation dates
- GeoTIFF values, CRS, transform, NoData handling, and original resolution verified
- Installed Windows executable verified with real HDF5 data and an external MintPy engine

These results describe the tested development environment and do not guarantee compatibility with every processor, dataset, correction option, or computer.

### Architecture

- Python 3.12
- PySide6 desktop GUI
- NumPy, h5py, Rasterio, and Matplotlib
- External MintPy engine connected through a separate bridge process
- QProcess-based analysis execution and worker-based file reading
- JSON argument arrays; no shell-based command execution

### Current limitations

- The map is a raster-coordinate viewer, not a web basemap or vector editor.
- The 3D view displays sampled raster values as height. It does not combine DEM terrain, imagery, and displacement.
- Line-of-sight motion is not automatically converted to vertical subsidence.
- Arbitrary HDF5 time axes are not guessed; dates are used only when a compatible date dataset is available.
- Atmospheric, GNSS, TEC, and other external-data corrections require the relevant accounts, files, and tools.
- Scientific validity against field measurements and all possible MintPy option combinations has not been established.
- Moran’s I and other spatial-autocorrelation analyses are not included in version 0.1.0.

---

## 日本語

Satellite Studioは、MintPyを基盤とするInSAR解析を実行し、HDF5およびGeoTIFF形式の結果をGUI上で確認するWindowsデスクトップアプリケーションです。

内蔵GUIと外部MintPy環境を分離した構成です。既存の解析結果はMintPyなしでも表示でき、解析ツールは接続したMintPy環境のPythonを通じて実行されます。

### 実装済み機能

#### HyP3解析ワークフロー

- 前処理済みHyP3干渉ペアフォルダを解析前に検査。
- 関連ファイル、ラスター寸法、座標、観測日、入力整合性を確認。
- 原本を変更しないよう入力データを独立した解析フォルダへコピー。
- コヒーレンス閾値、メモリ設定、解析範囲、基準日、MintPy詳細設定を指定。
- 外部プロセスでMintPy smallbaselineAppワークフローを実行。

#### MintPyツール画面

- MintPy 1.6.4で検出された70個のconsole entry pointを表示。
- argparseベースのツールに対してオプションフォームを自動生成。
- legacy multi_transect用の専用オプションフォームを提供。
- 追加引数およびツール設定のJSON保存・読込に対応。
- コマンド、ログ、終了状態、実行要求JSONを記録。
- プロセスの中止および未完了結果の状態表示に対応。

#### 結果ビューア

- 元ファイル名を変更せずHDF5・GeoTIFF結果を表示。
- 元のファイル名、単位、座標、CRSを保持したまま内容に応じた表示名を付与。
- 2D移動・拡大、元ピクセル値の照会、日付・スライス選択、ピクセル時系列グラフを提供。
- 形状と座標が一致する場合、速度マップとMintPy時系列ファイルを連携。
- 現在のラスター値を高さとして表示するインタラクティブ3D surfaceを提供。
- PNG、選択ピクセルの時系列CSV、元解像度GeoTIFFを出力。

### インストールとエンジン接続

1. **SatelliteStudioSetup.exe**をインストールし、デスクトップのショートカットから起動します。
2. **Engine & Help**を開きます。
3. 既存のMintPy環境にあるPython実行ファイルを選択し、**Connect Engine / Reload Tools**を実行します。
4. 新しいPCでは、**Install MintPy Engine (Online)**から独立したMintPy環境を作成できます。この処理にはインターネット接続が必要です。

GUIには独自のPythonランタイムが含まれています。MintPy解析エンジンは外部環境として分離され、独立して更新できます。

### 開発環境での検証結果

現在の開発版はWindows 11 x64およびMintPy 1.6.4で検証しました。

- コア回帰テスト：8件合格
- 表示されたMintPyコンソールツール：70個
- 自動生成された引数・オプション項目：878個
- CLIヘルプ実行：69件成功
- 代表的な実行確認：info、spatial_average、generate_mask、subset、timeseries2velocity、view、save_gdal
- 405組のHyP3干渉ペアから時系列逆解析、DEM誤差補正、速度推定までの全体処理を完了
- 149 × 181ピクセル、210観測日のデータで結果読込を確認
- GeoTIFFの値、CRS、transform、NoData、元解像度を確認
- インストール済みWindows実行ファイルで実HDF5と外部MintPyエンジンの接続を確認

これらは検証を行った開発環境での結果であり、すべての処理系、データ、補正条件、PCとの互換性を保証するものではありません。

### 技術構成

- Python 3.12
- PySide6デスクトップGUI
- NumPy、h5py、Rasterio、Matplotlib
- 独立したbridgeプロセスによる外部MintPyエンジン接続
- QProcessによる解析実行とworkerによるファイル読込
- JSON配列による引数管理（shell実行は不使用）

### 現在の制限

- 地図画面はラスター座標ビューアであり、Web背景地図やベクター編集機能はありません。
- 3D画面はサンプリングしたラスター値を高さとして表示し、DEM地形・画像・変位を統合するものではありません。
- LOS変位を鉛直沈下量へ自動変換しません。
- 任意のHDF5時間軸は推定せず、互換性のあるdate datasetが存在する場合のみ日付を使用します。
- 大気、GNSS、TECなどの外部データ補正には必要なアカウント、資料、ツールが必要です。
- 現場計測に対する科学的妥当性およびMintPyの全オプション組合せは未検証です。
- Moran’s Iなどの空間自己相関解析はバージョン0.1.0には含まれていません。

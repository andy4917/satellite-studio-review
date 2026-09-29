# Satellite Studio

**InSAR・月面地形・熱データの研究環境 · Prototype 0.5.2**

[English](../README.md) · [한국어](README.ko.md) · [Quick start](QUICKSTART.md)

Satellite Studioは、衛星データの検索・ダウンロード、入力検査、解析、結果の確認をプロジェクト単位で扱うWindowsデスクトップアプリケーションです。外部MintPyエンジンを利用するInSARと、独立したLunar / ODEワークスペースを備えています。

## ワークフロー

**プロジェクト作成 → データ検索・取得 → 入力検査・範囲選択 → 解析 → 結果比較・出力**

| ワークスペース | 主な内容 |
|---|---|
| InSAR | ASF Vertex、native ASF検索、SBAS stack選択、対応するHyP3干渉処理、MintPy validationと解析 |
| InSAR Results | 2Dマップ、ピクセル時系列、DEMを使ったGPU地形表示、PNG・CSV・GeoTIFF出力 |
| Lunar / ODE | 対応するLOLA・SLDEM2015・Diviner GHRM製品の検索、data/label検査、地形・熱解析 |
| Lunar Results & Research | 2D/3D、断面、領域比較、測定値、研究メモ |

Dark mode / White modeに対応し、開始画面では選択したモジュールに応じて背景を切り替えます。提供された画面にはMintPy 1.6.4の70個のツールが表示されています。実際のツール構成は接続したエンジンに依存します。

オフラインVisual Scripting HTMLは、UI・Analysis Engine・Spatial Analysis・MintPyソースをたどる読み取り専用のコードエクスプローラーです。接続は静的importや呼び出し候補であり、実行可能なノード編集や完全な実行トレースではありません。

## 解析上の境界

DEM標高、LOS変位、推定鉛直変位は別の量です。鉛直変位表示は水平変位を0とする仮定に依存し、表示倍率は測定値ではありません。Diviner GHRMは条件付きの静的マップであり、画素ごとの時系列ではありません。

Native Lunar検索は対応する公式PDS/MIT catalogを利用します。ODE検索API全体との同等性は主張しません。クラウド同期、汎用センサ融合、raw thermal calibration、thermal inertia inversionは実装済み機能として扱いません。

## 配布と検証

[開始手順](QUICKSTART.md) · [0.5.2の説明](RELEASE-v0.5.2.md) · [配布状況・チェックサム](DISTRIBUTION.md)

この説明は提供された0.5.2リソースと画面に基づきます。同梱の`RELEASE_VALIDATION.json`は0.3.3の記録です。その結果を0.5.2で新たに実施した試験としては掲載していません。今回のリポジトリ整理では解析アルゴリズムを変更せず、Windows実行ファイルも再ビルドしていません。

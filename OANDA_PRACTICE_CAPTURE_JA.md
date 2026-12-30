# Gold最新足：OANDAデモ専用の読み取り取得

2026-11-28 HST。PR #8 e384622を基準に追加。
現在市場への追従と過去研究を区別し、PC上のMT5に依存しない取得処理を用意する。
この文書の「実装済み」は実接続成功を意味しない。

## 今回の実取得試験

既存の匿名Dukascopy probeでUTC11/27 18:00〜19:00のXAUUSDを1要求。
UTC11/29 07:05にHTTP429、ティック取得0件。再試行・別経路による制限回避なし。
生データhash・価格・勝率・利益率は算出していない。
証拠：research_evidence/local-history-20261101/duka_november_source_probe_20261128.json。
TradingView/OANDA取得用connectorもdirectoryで該当能力を確認できなかった。
関係のないアプリの追加は行っていない。

## 実装した取得器

`orrery_oanda_practice_capture.py`はOANDA公式のfxTrade Practiceホストに固定。
ライブ環境、任意URL、注文、残高照会、口座一覧取得への切替機能はない。
XAU_USDのみ、M5/M15/H4の順に3 GET。各時間足最大500本、各応答4MiB、20秒上限。
新規接続は0.6秒以上空け、毎秒2新規接続の公式上限以内にする。
リトライなし。エラーが出た時点で停止する。

公式仕様：
https://developer.oanda.com/rest-live-v20/development-guide/
https://developer.oanda.com/rest-live-v20/pricing-ep/

固定要求はprice=BA、smooth=false、dailyAlignment=0、alignmentTimezone=UTC。
このH4は明示的なUTC0時基準であり、TradingView/MT5のセッション足との同等性は未確認。
返却されたUTC・実際のgridも検査する。サーバーのcomplete=trueだけを信用せず、
要求時刻を超える終値を拒否。complete=falseは原応答に保持し、確定足ファイルへ含めない。

銘柄/時間足、重複JSONキー、入力件数、UTC、順序、重複、OHLC、Bid/Ask交差、
価格文字列、出来高とcompleteの型を検査。形成中足も時刻/価格の監査対象とする。
足間隔の飛びを記録し、休場と欠損を自動判別したり補間したりしない。
3応答すべて監査後に新しい出力ディレクトリーを作成する。
途中失敗の出力を完全取得と扱わない。既存ディレクトリーは上書きしない。

各時間足の元応答JSON・確定足JSONと各SHA256、最初/最後の足、未確定除外数、
不連続数をreceipt.jsonへ保存する。保存対象のフィールドを限定し、
口座ID・token・認証ヘッダー・口座を含むURL・HTTP例外本文は保存/CLI表示しない。

## 接続時の条件

利用者が用意したOANDAデモのIDとtokenを、接続する実行環境の秘密設定に入れる。
変数名はORRERY_OANDA_PRACTICE_ACCOUNTとORRERY_OANDA_PRACTICE_TOKEN。
値をチャット、GitHub、コマンドライン引数、READMEに貼り付けない。
既存ファイルや認証済みブラウザーから認証情報を探索する処理はない。

秘密設定が用意された環境で実行するコマンド：

```
python orrery_oanda_practice_capture.py --output NEW_CAPTURE_DIR --count 120
```

デフォルトは各120本、最大各500本の単発取得。継続収集、ページ遡及、重複排除、
定期実行、画面への自動読込は今回未実装。新しい取得器を入れたことで
既存の定期タスクから実データ取得が始まったとは報告しない。

今回OANDAデモ認証は未設定・未接続であり、このAPIへの実要求は0件。
新しい確定足の実保存件数も0。模擬応答による検査を実データ取得と数えない。

## 固定研究への混入防止

OANDA Practice APIは元計画のOANDA:XAUUSD via TradingView MCP ZIPとは別経路。
original_halftrend_plan_eligible=false、tradingview_source_equivalence_verified=false。
元HalfTrend計画/40ソースとQ1固定44pinsは維持する。元ZIPを偽造して通さない。
この出力を固定HalfTrendの追加期間検証へ直接投入するアダプターは作っていない。
新しい系列で戦略を試す場合は、別の条件固定と期間分離を先に行う。
口座利益率/純期待値はnull、実行/採用はfalseを維持する。

## 検証

新規13件：デモ専用GET、Gold/BA/UTC、認証不足時の無通信、改変/未来/未確定/
crossed quote/重複JSON拒否、429時1要求停止、出力/例外への秘密情報非表示、
既存出力保持、部分成功を完全取得としないことを模擬応答で確認。

Python全1,525件中1,520成功・5skip・失敗0。既存polling検査も成功。
元HalfTrend40ソース/計画、新Q1固定44pinsは一致。注文・マージ・外部公開なし。

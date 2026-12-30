# 現在市場への追従確認 — 2026-11-28 HST

開発・過去検証の進捗と、現在相場への追従は別の状態である。
基準PR #8の f031315 はCI1320全4ジョブ、Gold probability replay36が成功。
SMA20＋VHF上向きH1の2025Q1追加評価は赤字で採用へ進めない。
現在市場の予測・売買候補・口座利益が算出できたとは扱わない。

## 取得可能性を再確認した結果

2026-11-29 06:43 UTC（HST 11/28 20:43）に公開アーカイブの最新HEADを取得。
kevingtlin/Market-Data-Lab HEAD 9d19afba6e1a1c2f9c4fbe85cb2fcf2778584dc7 は
2026-11-20T01:16:30+08:00のcommit。Gold M1はBid/Ask各204ファイル、
最新掲載名は両方2026_10.csv。2026_11.csvは存在しない。
これはtree一覧の確認であり、10月CSVの内部最終時刻・品質を今回再監査した意味ではない。
一覧全体のSHA256と直近blob一覧をJSONへ保存した。新しい価格行の取得・保存は0件。

https://github.com/kevingtlin/Market-Data-Lab/tree/9d19afba6e1a1c2f9c4fbe85cb2fcf2778584dc7/xauusd

利用可能ツールにTradingView確定足取得connectorは見つからなかった。
OANDA公式candles APIはBearer認証が必要。利用可能な認証済みデモ市場データ接続はなく、
実口座や認証情報を探索して取得せず、APIリクエストを送っていない。
https://developer.oanda.com/rest-live-v20/pricing-ep/

HalfTrend固定計画は時間上すでに進行中だが、新規適合ZIPは未取得。
時計上のcutoffと実際の足数を分け、候補数・期待値・口座利益率はnullを維持。
未来データ・別提供元の日足をM5/M15/H4へ加工して固定検証へ入れない。
不足はOANDA:XAUUSD由来の監査対応8ファイルZIP（5m/15m/4H、確定足UTC）である。
UTC12/1の終了前に取れた範囲は部分研究とし、旧計画・40pinsを変えない。

## 休場と欠損を区別するための一次資料

OANDA Global Markets BVIの祝日ページは11/27の金属早仕舞い14:44 ETを掲載。
HST11/27 09:44、UTC19:44に相当する。ただしユーザーの口座区分や
TradingView配信との同一性を認証したわけではない。
https://www.oanda.com/bvi-en/cfds/holiday-trading-hours/

同区分の通常XAU/USD時間はNY Sun-Fri 18:05〜16:59。
通常週次表からの再開参考はHST11/29 13:05（UTC23:05）だが、
これは確定足取得・市場稼働確認・発注許可ではない。
https://www.oanda.com/bvi-en/cfds/hours-of-operation/

検索に出る異なる配信元の日足終値や予想記事を、現在のOANDA価格へ代用しない。
価格・方向・TP/SLの現在値と予測確率は未算出。

## 実装した改善

認証付きローカル画面へ、確認要求UTC・各時間足の最終確定UTC・暦時間差を追加。
毎リクエストで現在時刻から計算し、サーバーの確認時刻を価格更新時刻にしない。
末尾の実足open＋時間足秒数と宣言close時刻を照合し、不一致・未来・模擬・
STALE入力では経過時間を不明にする。履歴モードは経過0秒でもOFFLINE_ARCHIVE。
欠損・休場の自動判定や市場が新鮮であるとの認定には利用しない。
取得失敗時に時刻表示を消去し、390px表示はCIで検査する。

iPhone外部公開やユーザーPC更新ではない。注文・マージ・有料契約は実施しない。
次は新しい確定足の取得経路を接続し、配信元・UTC・完了フラグ・Bid/Ask・
欠損/祝日を監査して初めて現在相場の候補と予測評価へ進める。

## 検査

Python全1,512件：1,507成功・5skip・失敗0。6件の時刻監査検査を追加。
既存実CSV表示の非MT5性、時刻不一致/未来/模擬/古い足、履歴入力の非変更を確認。
polling/timeout/失敗時消去のJavaScript検査成功。ブラウザー構文検査成功。
元HalfTrend40ソース/計画、新Q1の44pinsは一致。戦略設定は変更なし。

# ゴールド・ドル円 | MT5デモ起動前検査

対象は XAUUSD / USDJPY のみ。同じUTCの過去10分を、既にログイン済みの
Windows MT5デモから読み取り、両銘柄のBid/Askを別フォルダーへ保存する。
次は実端末で取得できるかの確認。収益性テストや28日間の完全性の確認ではない。

Windows Python 3.12、既存のMetaTrader5パッケージ、明示したデモ端末が必要。
このコマンド例の日時は調査用の一例。出力名は既存と重ならないものを使う。

```powershell
py -3.12 orrery_mt5_dual_demo_smoke.py --terminal-path 'C:\Program Files\MetaTrader 5\terminal64.exe' --end-utc 2026-11-17T14:10:00Z --output demo-smoke-001
```

- BROKER報告がDEMO以外、口座や銘柄仕様が変わった場合は停止。
- 空・品質不良などで一銘柄が不成立なら、両銘柄取得完了とは表示しない。
- 銘柄名のサフィックスを推測しない。パスワード・口座番号は出力しない。
- 発注、注文確認、変更、取消、認証情報の入力、ロット変更はしない。
- 実機通過後も、同じ配信元の確定H4/M15/M5、取引費用、
  USDJPYの時点付きUSD換算を別途確認する。OANDA/TradingView固定HalfTrend計画には流用しない。

テスト: `python -m unittest -v test_orrery_mt5_dual_demo_smoke`。
モック8件合格。2026-12-03 UTC時点でWindows実機未実行。

週$5,000は研究目標のみ。仮に$5,000の基準資金で1Rを0.25%の$12.50に
固定するなら、週400Rの費用後損益が必要。これは予測でもロット増額の根拠でもない。
初期の到達条件はデモでの候補検出、個別承認、約定照合、週次の費用後集計を検証できること。

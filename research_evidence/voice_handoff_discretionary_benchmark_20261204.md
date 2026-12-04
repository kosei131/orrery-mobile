# ORRERY FX: voice handoff, net-target benchmark and discretionary comparison

## Scope
- XAUUSD and USDJPY, demo research only. Research aspirations: net $5,000+ per week, roughly 100 resolved trades per week, and 95%+ wins. Research scenario: 1.0 lot, gross winners $200–$300, planned $500 gross stop. Use net outcomes for scoring. Do not adjust existing per-trade, daily or simultaneous-position controls. Keep explicit approval; no orders, real account, or deployment.
- Research scenario only. Use actual contract/tick size, minimum price and volume step, account currency, conversion and fees from the applicable broker demo before simulating broker-accurate USD levels. No universal pip or lot mapping. Verify with [MetaQuotes symbol specifications](https://www.mql5.com/en/docs/python_metatrader5/mt5symbolinfo_py) and [read-only account-currency P/L estimation](https://www.mql5.com/en/docs/python_metatrader5/mt5ordercalcprofit_py). Stop prices do not guarantee maximum realized losses when fills slip or gap.

## Arithmetic check
At 100 resolved trades, $5,000 net is $50 average net per trade. Binary sensitivity only: every win is +W, every loss is −$500, and every closed trade costs c dollars. Weekly net = wins × W − (100−wins) × $500 − 100 × c. When Bid/Ask already includes spread, do not count it again in c. These are modeled per-trade costs, not broker quotes.

| Gross winner | $0 cost | $5 cost | $10 cost | $25 cost |
|---:|---:|---:|---:|---:|
| $200 | 79 wins | 80 wins | 80 wins | 83 wins |
| $250 | 74 wins | 74 wins | 75 wins | 77 wins |
| $300 | 69 wins | 70 wins | 70 wins | 72 wins |

At $250 gross per win, zero cost and 74 wins is $5,500 net; 73 wins is $4,750. 95 wins is $21,250 before costs, not a forecast. Costs, variable losses, time exits, unknown fills and the distribution of the number of trades per week matter. Report realized weekly cash and max drawdown separately from the scenario. Base assessment on every frozen week, including no-trade weeks, never only the best week. Keep the two instruments and different fill-delay assumptions separately attributable. Do not count partial closes as additional independent trades.

## Decision intake and frozen comparison
- Minimal seed: one [MT5 iPhone History → Positions](https://www.metatrader5.com/en/mobile-trading/iphone/help/history) screenshot or chart, plus the reason for one entry or pass. Hide account number, name or balance. A screenshot alone neither reveals why a trade was taken nor provides a missing pass. No need to place a new trade, share credentials or use Windows just to seed the hypothesis.
- For a normal contiguous session collect symbol, timestamp and timezone, direction or pass, and one fact available before decision (for instance, a completed candle at a marked level). Intended entry, stop and target and before-decision chart only when convenient. Keep subsequent actual fills, slippage, commission, swap and fee in a separate outcome record. Use aliases to reconcile partial fills. A single manual session is discovery, not evidence of performance.
- Freeze an observable decision rule from the seed and a mechanical baseline before touching results. Build the same timestamped candidate set from the same price feed for both arms; include winners, losers and skipped candidates, labeled without viewing subsequent candles. First compare take/pass on identical side and exits; any different stop or target gets its own separate arm. Store a stable local candidate ID and do not infer a discretionary pass from missing broker history.
- Before a fresh test, pin exact archive and rules plus no-trade reasons, including quote freshness, fixed 0/15/30/60s approval latency, and conservative treatment of gaps and ambiguous ticks. Designate the 30s arm before outcomes. Run discovery and fresh chronological test periods separately. Report resolved trades and all decision counts, net $ per trade/week, realized losses beyond the planned stop, drawdown, losing streaks, and win-rate interval. Bankroll or trade limits can reduce frequency even with abundant signals.

Status: arithmetic and comparison protocol prepared. No verified manual sample or broker-specific one-lot specification attached; sustained outcomes and manual decision rule not yet verified. No settings changed.

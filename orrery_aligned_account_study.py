"""Compare TradingView plans on the exact catalog observations used for alignment."""
from collections import Counter
from csv import Error as CSVError
from hashlib import sha256
from math import isfinite
from pathlib import Path

from lsr04_tick_archive import _encode
from lsr03_tick_study import load_catalog_ticks
from orrery_account_coverage_study import replay_continuous_window
from orrery_bar_quote_alignment import audit_session
from orrery_tradingview_study import INTERVALS, study


def paired_account_metrics(accounts):
    """Descriptive same-session comparison; never select a strategy automatically.

    Reuse the account engine's cost-adjusted closed-trade statistics. Open
    positions and no-trade arms cannot produce a settled return comparison.
    Sampled equity DD is kept separate from closed-trade R statistics.
    """
    baseline, filtered = accounts['LSR02'], accounts['VHF03']
    for key in ('symbol', 'initial_equity_usd', 'cost_source'):
        if baseline[key] != filtered[key]:
            raise ValueError('Paired account context mismatch: ' + key)
    arms = {}
    for name in ('LSR02', 'VHF03'):
        account = accounts[name]
        stats = account['closed_statistics']
        flat = account['open_position'] is None
        settled = flat and stats['trades'] > 0
        arms[name] = dict(
            closed_trades=stats['trades'], open_positions=int(not flat),
            win_rate=stats['win_rate'], expectancy_r=stats['expectancy_r'],
            profit_factor=stats['profit_factor'],
            settled_net_return_fraction=(account['balance_change_usd'] /
                                         account['initial_equity_usd'] if settled else None),
            max_sampled_equity_drawdown_usd=account['max_sampled_equity_drawdown_usd'])
    comparable = all(a['closed_trades'] > 0 and not a['open_positions'] for a in arms.values())
    keys = ('win_rate', 'expectancy_r', 'profit_factor', 'settled_net_return_fraction',
            'max_sampled_equity_drawdown_usd')
    delta = {key: (arms['VHF03'][key] - arms['LSR02'][key]
                   if comparable and all(arms[name][key] is not None for name in arms) else None)
             for key in keys}
    closed_trade_count_delta = arms['VHF03']['closed_trades'] - arms['LSR02']['closed_trades']
    return dict(arms=arms, vhf_minus_lsr02=delta,
                closed_trade_count_delta=closed_trade_count_delta,
                settled_comparison_available=comparable,
                selection_effect_causal=False, market_edge_verified=False,
                strategy_adopted=False, execution_allowed=False)


def compare(raw_csvs, settings, *, path, expected_catalog_sha256, max_gap_msc,
            price_tolerance, volume_min, volume_max, volume_step, pnl_quote,
            round_trip_cost_per_lot_usd, cost_source, slippage, max_ticks=500000,
            expected_start_s=None, expected_contract_size=None):
    """Run independent, single-session LSR02 and VHF03 model accounts."""
    try:
        report = study(raw_csvs, settings)
    except (ValueError, UnicodeError, CSVError) as error:
        # Preserve invalid input as a blocked session, never a zero-return account.
        # Do not expose CSV cells or local paths through exception messages.
        return dict(status='BLOCKED_STUDY_INPUT_VALIDATION',
                    study_error=type(error).__name__, planning=None, alignment=None,
                    accounts=None, catalog_sha256=expected_catalog_sha256,
                    execution_allowed=False)
    result = dict(planning=report, alignment=None, accounts=None,
                  catalog_sha256=expected_catalog_sha256, execution_allowed=False)
    compiled = report['plans']
    if compiled is None:
        return dict(result, status=report['status'])

    if settings['price_basis'] not in ('BID', 'ASK', 'MID'):
        return dict(result, status='BLOCKED_UNSUPPORTED_PRICE_BASIS',
                    price_basis=settings['price_basis'])

    try:
        loaded = load_catalog_ticks(path, expected_catalog_sha256=expected_catalog_sha256,
                                    bar_source=settings['data_source'], as_of=settings['as_of_s'],
                                    max_ticks=max_ticks)
    except (OSError, ValueError) as error:
        return dict(result, status='BLOCKED_CATALOG_VALIDATION',
                    catalog_error=type(error).__name__)
    if loaded['blocked']:
        return dict(result, status='BLOCKED_GLOBAL_TICK_QUALITY', tick_audit=loaded['audit'])
    if loaded['symbol'] != settings['symbol']:
        return dict(result, status='BLOCKED_CATALOG_SYMBOL_MISMATCH',
                    catalog_symbol=loaded['symbol'])
    if (expected_contract_size is not None
            and loaded['audit']['broker_spec']['trade_contract_size'] != expected_contract_size):
        return dict(result, status='BLOCKED_CATALOG_CONTRACT_MISMATCH')
    start, end = loaded['start_msc'], loaded['end_msc']
    if start % 1000 or end % 1000:
        return dict(result, status='BLOCKED_CATALOG_SUBSECOND_BOUNDARY',
                    actual_start_msc=start, actual_end_msc=end)
    if expected_start_s is not None and start != expected_start_s * 1000:
        return dict(result, status='BLOCKED_CATALOG_START_MISMATCH',
                    actual_start_s=start // 1000)
    ticks = loaded['ticks']
    alignment = audit_session(raw_csvs, settings, ticks, start_s=start // 1000,
                              end_s=end // 1000, max_gap_msc=max_gap_msc,
                              quote_symbol=loaded['symbol'], quote_source=settings['data_source'],
                              price_tolerance=price_tolerance)
    result['alignment'] = alignment
    if not alignment['aligned']:
        return dict(result, status='BLOCKED_BAR_QUOTE_ALIGNMENT')

    # Planning uses every confirmed bar. A bar that straddles the start
    # closes during replay, but was excluded from the full-bar OHLC audit.
    start_s = start // 1000
    crossing = sorted(
        frame for frame, audit in report['audit'].items()
        if audit['first_open_s'] < start_s < audit['last_close_s']
        and (start_s - audit['first_open_s']) % INTERVALS[frame]
    )
    if crossing:
        return dict(result, status='BLOCKED_BAR_CROSSES_SESSION_START',
                    crossing_frames=crossing)

    # Preserve exclusions for plans already known before this catalog began.
    plans = [p for p in compiled['plans'] if start <= p['known_at_msc'] < end]
    selected = [p for p in plans if compiled['groups'][p['id']] == 'VHF_PASS']
    accounts = {}
    for name, subset in (('LSR02', plans), ('VHF03', selected)):
        ids = {p['id'] for p in subset}
        replay = replay_continuous_window(
            ticks, subset, start_msc=start, end_msc=end, max_gap_msc=max_gap_msc,
            symbol=loaded['symbol'], initial_equity=3000, max_quotes=max_ticks,
            volume_min=volume_min, volume_max=volume_max, volume_step=volume_step,
            pnl_quote=pnl_quote, round_trip_cost_per_lot_usd=round_trip_cost_per_lot_usd,
            cost_source=cost_source, slippage=slippage,
            cancellations=[e for e in compiled['cancellations'] if e['id'] in ids])
        if replay['account'] is None:
            return dict(result, status=replay['status'], gap=replay['gap'], blocked_arm=name)
        decisions = replay['account']['decisions']
        decision_ids = [d['id'] for d in decisions]
        if (len(decision_ids) != len(ids) or set(decision_ids) != ids
                or any(d['status'] not in ('RESEARCH_ENTRY', 'SKIP', 'NO_ENTRY')
                       for d in decisions)):
            raise ValueError('Candidate and decision IDs or statuses disagree')
        accounts[name] = replay['account']
    activity = {
        name: dict(entries=sum(d['status'] == 'RESEARCH_ENTRY' for d in account['decisions']),
                   closed_trades=len(account['trades']),
                   open_positions=int(account['open_position'] is not None),
                   decisions_by_status=dict(Counter(d['status'] for d in account['decisions'])),
                   nonentry_reasons=dict(Counter(d['reason'] for d in account['decisions']
                                                if d['status'] != 'RESEARCH_ENTRY')))
        for name, account in accounts.items()
    }
    for account in accounts.values():
        entered = [d['id'] for d in account['decisions'] if d['status'] == 'RESEARCH_ENTRY']
        settled = [trade['id'] for trade in account['trades']]
        if account['open_position'] is not None:
            settled.append(account['open_position']['id'])
        if (len(entered) != len(set(entered)) or len(settled) != len(set(settled))
                or set(entered) != set(settled)):
            raise ValueError('Account entry and disposition IDs disagree')
    return dict(result, status='ALIGNED_SESSION_MODEL_ACCOUNTS', accounts=accounts,
                paired_metrics=paired_account_metrics(accounts),
                account_activity=activity,
                candidate_counts=dict(LSR02=len(plans), VHF03=len(selected)),
                out_of_window_candidates=len(compiled['plans']) - len(plans))


def compare_sessions(sessions, settings, **account_inputs):
    """Run a predeclared sequence of independent session comparisons.

    An absent dataset stays in the result. No balances, drawdowns, positions
    or risk stops are combined across independently initialized accounts.
    """
    if not isinstance(sessions, (list, tuple)) or not 1 <= len(sessions) <= 200:
        raise ValueError('Declare 1–200 ordered sessions')
    previous_end = 0
    required = {'start_s', 'end_s', 'raw_csvs', 'path', 'catalog_sha256'}
    for session in sessions:
        if not isinstance(session, dict) or session.keys() != required:
            raise ValueError('Exact session inputs required')
        start, end = session['start_s'], session['end_s']
        if type(start) is not int or type(end) is not int or not previous_end <= start < end:
            raise ValueError('Ordered, non-overlapping UTC sessions required')
        previous_end = end

    rows = []
    for session in sessions:
        start, end = session['start_s'], session['end_s']
        digest = session['catalog_sha256']
        missing = []
        raw_csvs = session['raw_csvs']
        if raw_csvs is None:
            missing.extend(INTERVALS)
        elif isinstance(raw_csvs, dict):
            missing.extend(frame for frame in INTERVALS if raw_csvs.get(frame) is None)
        missing.extend(key for key in ('path', 'catalog_sha256') if session[key] is None)
        if missing:
            result = dict(status='BLOCKED_MISSING_SESSION_INPUT', accounts=None,
                          missing_inputs=missing)
        else:
            result = compare(session['raw_csvs'], dict(settings, as_of_s=end),
                             path=session['path'], expected_catalog_sha256=digest,
                             expected_start_s=start, **account_inputs)
        rows.append(dict(start_s=start, end_s=end, catalog_sha256=digest, result=result))
    completed = sum(row['result']['accounts'] is not None for row in rows)
    open_arms = Counter()
    zero_candidate_arms = Counter()
    sessions_without_candidates = 0
    sessions_with_open_positions = 0
    for row in rows:
        accounts = row['result']['accounts']
        if accounts is None:
            continue
        names = [name for name, account in accounts.items()
                 if account['open_position'] is not None]
        row['open_position_arms'] = names
        sessions_with_open_positions += bool(names)
        open_arms.update(names)
        counts = row['result']['candidate_counts']
        empty = [name for name, count in counts.items() if count == 0]
        row['zero_candidate_arms'] = empty
        sessions_without_candidates += all(count == 0 for count in counts.values())
        zero_candidate_arms.update(empty)
    declared_seconds = sum(row['end_s'] - row['start_s'] for row in rows)
    calendar_span_seconds = rows[-1]['end_s'] - rows[0]['start_s']
    replayed_seconds = sum(row['end_s'] - row['start_s'] for row in rows
                           if row['result']['accounts'] is not None)
    blocked_seconds_by_status = Counter()
    missing_seconds_by_input = Counter()
    for row in rows:
        if row['result']['accounts'] is None:
            duration = row['end_s'] - row['start_s']
            blocked_seconds_by_status[row['result']['status']] += duration
            for input_name in row['result'].get('missing_inputs', ()):
                missing_seconds_by_input[input_name] += duration
    risk_day_boundary_s = 10 * 3600
    same_risk_day_starts = [
        current['start_s'] for previous, current in zip(rows, rows[1:])
        if (previous['end_s'] - 1 - risk_day_boundary_s) // 86400
        == (current['start_s'] - risk_day_boundary_s) // 86400
    ]
    return dict(sessions=rows, completed_sessions=completed,
                blocked_seconds_by_status=dict(blocked_seconds_by_status),
                missing_session_seconds_by_input=dict(missing_seconds_by_input),
                declared_session_seconds=declared_seconds,
                same_risk_day_session_starts_s=same_risk_day_starts,
                session_calendar_span_seconds=calendar_span_seconds,
                undeclared_between_sessions_seconds=calendar_span_seconds - declared_seconds,
                replayed_session_seconds=replayed_seconds,
                blocked_session_seconds=declared_seconds - replayed_seconds,
                replayed_session_fraction=replayed_seconds / declared_seconds,
                sessions_without_candidates=sessions_without_candidates,
                zero_candidate_sessions_by_arm=dict(zero_candidate_arms),
                sessions_with_open_positions=sessions_with_open_positions,
                open_positions_by_arm=dict(open_arms),
                blocked_sessions=len(rows) - completed,
                blocked_by_status=dict(Counter(
                    row['result']['status'] for row in rows if row['result']['accounts'] is None)),
                combined_accounts=None,
                execution_allowed=False)


def session_plan_sha256(sessions, settings, *, development_end_s,
                        valuation_source, **account_assumptions):
    """Fingerprint a protocol before holdout inputs are available."""
    if type(development_end_s) is not int or development_end_s < 0:
        raise ValueError('Declare the exclusive end of the development period')
    if not isinstance(valuation_source, str) or not valuation_source.strip():
        raise ValueError('Declare historical USD valuation source and version')
    windows = []
    previous_end = development_end_s
    for session in sessions:
        start, end = session['start_s'], session['end_s']
        if type(start) is not int or type(end) is not int or not previous_end <= start < end:
            raise ValueError('Holdout sessions must be ordered and follow development')
        windows.append([start, end])
        previous_end = end
    if not 1 <= len(windows) <= 200:
        raise ValueError('Declare 1–200 holdout sessions')
    # The replay derives its as-of timestamp from each declared window.
    config = {key: value for key, value in settings.items() if key != 'as_of_s'}
    protocol = dict(version=1, development_end_s=development_end_s, windows=windows,
                    settings=config, valuation_source=valuation_source,
                    account_assumptions=account_assumptions)
    return sha256(_encode(protocol)).hexdigest()


def holdout_data_sha256(sessions):
    """Fingerprint available inputs and missing slots in a received batch."""
    manifest = []
    for row in sessions:
        raw = row['raw_csvs']
        csv_hashes = None
        if raw is not None:
            if not isinstance(raw, dict) or raw.keys() - INTERVALS.keys() or any(
                    value is not None and not isinstance(value, bytes) for value in raw.values()):
                raise ValueError('Confirmed H4, M15 and M5 inputs must be CSV bytes or absent')
            csv_hashes = {
                frame: sha256(raw[frame]).hexdigest() if raw.get(frame) is not None else None
                for frame in INTERVALS
            }
        manifest.append(dict(start_s=row['start_s'], end_s=row['end_s'],
                             csv_sha256=csv_hashes, catalog_sha256=row['catalog_sha256'],
                             catalog_supplied=row['path'] is not None))
    return sha256(_encode(manifest)).hexdigest()


def account_pipeline_sha256():
    """Fingerprint repository modules used by the aligned account replay."""
    root = Path(__file__).resolve().parent
    names = ('orrery_aligned_account_study.py', 'orrery_tradingview_study.py',
             'orrery_bar_quote_alignment.py', 'orrery_account_coverage_study.py',
             'lsr02.py', 'lsr02_regime.py', 'lsr02_replay.py', 'lsr02_risk_plan.py',
             'lsr02_sequence.py', 'lsr02_structure.py',
             'lsr03_account_replay.py', 'lsr03_account_study.py', 'lsr03_adapter.py',
             'lsr03_tick_study.py', 'lsr03_vhf.py',
             'lsr04_account_gate.py', 'lsr04_broker_sizing.py', 'lsr04_tick_archive.py',
             'lsr04_tick_catalog.py', 'lsr04_tick_fills.py', 'lsr04_tick_quality.py')
    return sha256(_encode({name: sha256((root / name).read_bytes()).hexdigest()
                           for name in names})).hexdigest()


def compare_holdout(sessions, settings, *, expected_plan_sha256,
                    development_end_s, valuation_source, pnl_quote,
                    expected_data_sha256=None, expected_pipeline_sha256=None,
                    observed_through_s=None,
                    **account_assumptions):
    """Replay only the declared protocol, using the separately supplied data."""
    if observed_through_s is not None:
        if type(observed_through_s) is not int or observed_through_s < 0:
            raise ValueError('Explicit observed-through UTC seconds required')
        if any(row['end_s'] > observed_through_s for row in sessions):
            raise ValueError('Declared sessions extend beyond observed-through cutoff')
    digest = session_plan_sha256(sessions, settings, development_end_s=development_end_s,
                                valuation_source=valuation_source, **account_assumptions)
    if digest != expected_plan_sha256:
        raise ValueError('Holdout protocol SHA256 mismatch')
    pipeline_digest = account_pipeline_sha256()
    if expected_pipeline_sha256 is not None and pipeline_digest != expected_pipeline_sha256:
        raise ValueError('Holdout pipeline SHA256 mismatch')
    data_digest = holdout_data_sha256(sessions)
    if expected_data_sha256 is not None and data_digest != expected_data_sha256:
        raise ValueError('Holdout data SHA256 mismatch')
    result = compare_sessions(sessions, settings, pnl_quote=pnl_quote, **account_assumptions)
    return dict(result, plan_sha256=digest, data_sha256=data_digest,
                all_sessions_replayed=result['blocked_sessions'] == 0,
                all_positions_closed=(result['blocked_sessions'] == 0
                                      and result['sessions_with_open_positions'] == 0),
                six_month_backtest_complete=False, market_edge_verified=False,
                pipeline_sha256=pipeline_digest,
                observed_through_s=observed_through_s,
                observation_cutoff_checked=observed_through_s is not None,
                pipeline_pin_checked=expected_pipeline_sha256 is not None,
                data_pin_checked=expected_data_sha256 is not None,
                development_end_s=development_end_s,
                valuation_source=valuation_source)


def xauusd_valuation_source(spec):
    """Validate and fingerprint an effective-dated linear USD contract record."""
    fields = {'source', 'start_s', 'end_s', 'contract_size'}
    if not isinstance(spec, dict) or spec.keys() != fields:
        raise ValueError('Exact XAUUSD contract evidence required')
    start, end, size = spec['start_s'], spec['end_s'], spec['contract_size']
    if (type(start) is not int or type(end) is not int or not 0 <= start < end
            or type(size) not in (int, float) or not isfinite(size) or size <= 0
            or not isinstance(spec['source'], str) or not spec['source'].strip()):
        raise ValueError('Effective UTC interval, positive contract size and source required')
    return 'XAUUSD_LINEAR_USD_V1:' + sha256(_encode(spec)).hexdigest()


def xauusd_cost_assumptions(spec):
    """Convert a dated fee record and a declared slippage model to replay inputs."""
    fields = {'fee_source', 'slippage_source', 'start_s', 'end_s',
              'round_trip_cost_per_lot_usd', 'slippage'}
    if not isinstance(spec, dict) or spec.keys() != fields:
        raise ValueError('Exact XAUUSD cost record required')
    start, end = spec['start_s'], spec['end_s']
    if type(start) is not int or type(end) is not int or not 0 <= start < end:
        raise ValueError('Effective UTC cost interval required')
    for key in ('fee_source', 'slippage_source'):
        if not isinstance(spec[key], str) or not spec[key].strip():
            raise ValueError('Fee and slippage sources required')
    for key in ('round_trip_cost_per_lot_usd', 'slippage'):
        value = spec[key]
        if type(value) not in (int, float) or not isfinite(value) or value < 0:
            raise ValueError('Explicit finite nonnegative fee and slippage required')
    return dict(cost_source='XAUUSD_COST_V1:' + sha256(_encode(spec)).hexdigest(),
                round_trip_cost_per_lot_usd=spec['round_trip_cost_per_lot_usd'],
                slippage=spec['slippage'])


def compare_xauusd_holdout(sessions, settings, *, contract_spec, expected_plan_sha256,
                           development_end_s, cost_spec=None, expected_pipeline_sha256=None,
                           observed_through_s=None,
                           **account_assumptions):
    """Use one pinned linear USD contract for the full declared holdout."""
    spec = dict(contract_spec)
    source = xauusd_valuation_source(spec)
    if settings['symbol'] != 'XAUUSD':
        raise ValueError('Linear USD valuation here is limited to XAUUSD')
    if any(not spec['start_s'] <= row['start_s'] < row['end_s'] <= spec['end_s']
           for row in sessions):
        raise ValueError('XAUUSD contract evidence must cover all declared sessions')
    if cost_spec is not None:
        cost_inputs = xauusd_cost_assumptions(cost_spec)
        if cost_inputs.keys() & account_assumptions.keys():
            raise ValueError('Replay inputs cannot override the pinned cost record')
        if any(not cost_spec['start_s'] <= row['start_s'] < row['end_s'] <= cost_spec['end_s']
               for row in sessions):
            raise ValueError('XAUUSD cost record must cover all declared sessions')
        account_assumptions.update(cost_inputs)
    size = spec['contract_size']

    def pnl_quote(symbol, side, lots, entry, exit_price, at):
        if symbol != 'XAUUSD' or side not in ('BUY', 'SELL'):
            raise ValueError('XAUUSD and a known side required')
        direction = 1 if side == 'BUY' else -1
        return direction * (exit_price - entry) * lots * size

    result = compare_holdout(
        sessions, settings, expected_plan_sha256=expected_plan_sha256,
        development_end_s=development_end_s, valuation_source=source,
        pnl_quote=pnl_quote, expected_contract_size=size,
        expected_pipeline_sha256=expected_pipeline_sha256,
        observed_through_s=observed_through_s, **account_assumptions)
    return dict(result, contract_spec=spec, cost_spec=None if cost_spec is None else dict(cost_spec),
                broker_spec_authenticity_verified=False, cost_source_authenticity_verified=False)

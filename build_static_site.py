#!/usr/bin/env python3
"""
build_static_site.py — Genera la versione statica completa per GitHub Pages di
📊 QuantumTrack (Trade Republic Portfolio Intelligence), replicando fedelmente
layout, tema Scuro/Chiaro, 5 KPI card, 5 Tab interattivi, grafici Plotly (PMC + 1Y,
Controvalore vs Investito, 4 Benchmark Base 100, Stacked Area, Asset Allocation,
Rendita Passiva e Registro Transazioni filtrabile con export CSV).
Anonimizza automaticamente IBAN e dati personali nei bonifici prima della pubblicazione.
"""

import json
import math
import re
from datetime import datetime
from pathlib import Path
import pandas as pd
import yfinance as yf

WORKSPACE = Path("/Users/giuseppedepascali/Library/CloudStorage/GoogleDrive-depgiuseppe84@gmail.com/Il mio Drive/AI_CODE/TradeRepublic")
CSV_PATH = WORKSPACE / "latest_trade_republic_export.csv"
LABEL_PATH = WORKSPACE / "latest_export_label.txt"
OUT_HTML = WORKSPACE / "index.html"
OUT_JSON = WORKSPACE / "portfolio_data.json"

TICKER_MAP = {
    'IE00BMC38736': {'ticker': 'VVSM.DE', 'currency': 'EUR', 'label': 'VanEck Semiconductor UCITS ETF'},
    'IE00B53SZB19': {'ticker': 'SXRV.DE', 'currency': 'EUR', 'label': 'iShares NASDAQ 100 UCITS ETF'},
    'IE000U9ODG19': {'ticker': '5J50.DE',  'currency': 'EUR', 'label': 'iShares Global Aerospace & Defence'},
    'IE00B4L5Y983': {'ticker': 'EUNL.DE', 'currency': 'EUR', 'label': 'iShares Core MSCI World ETF'},
    'IE00BKM4GZ66': {'ticker': 'IS3N.DE', 'currency': 'EUR', 'label': 'iShares Core MSCI EM IMI ETF'},
    'SOL':          {'ticker': 'SOL-EUR', 'currency': 'EUR', 'label': 'Solana (SOL)'},
    'US67066G1040': {'ticker': 'NVDA',    'currency': 'USD', 'label': 'NVIDIA Corp'},
    'US08975B1098': {'ticker': 'BBAI',    'currency': 'USD', 'label': 'BigBear.ai Holdings'},
    'NL0010273215': {'ticker': 'ASML',    'currency': 'USD', 'label': 'ASML Holding NV'},
    'DE000FD8FU17': {'ticker': None,      'currency': 'EUR', 'label': 'Best Turbo auf Gold (Scaduto)'},
}

BENCHMARK_MAP = {
    "MSCI World (URTH)": "URTH",
    "NASDAQ-100 (^NDX)": "^NDX",
    "S&P 500 (^GSPC)": "^GSPC",
    "Semiconductor Sector (SMH)": "SMH",
}

ASSET_LOGOS = {
    'IE00BMC38736': 'https://www.google.com/s2/favicons?domain=vaneck.com&sz=128',
    'IE00B53SZB19': 'https://www.google.com/s2/favicons?domain=ishares.com&sz=128',
    'IE000U9ODG19': 'https://www.google.com/s2/favicons?domain=ishares.com&sz=128',
    'IE00B4L5Y983': 'https://www.google.com/s2/favicons?domain=ishares.com&sz=128',
    'IE00BKM4GZ66': 'https://www.google.com/s2/favicons?domain=ishares.com&sz=128',
    'SOL':          'https://www.google.com/s2/favicons?domain=solana.com&sz=128',
    'US67066G1040': 'https://www.google.com/s2/favicons?domain=nvidia.com&sz=128',
    'US08975B1098': 'https://www.google.com/s2/favicons?domain=bigbear.ai&sz=128',
    'NL0010273215': 'https://www.google.com/s2/favicons?domain=asml.com&sz=128',
    'DE000FD8FU17': 'https://www.google.com/s2/favicons?domain=gold.org&sz=128',
}


def safe_float(val, default=0.0):
    try:
        v = float(val)
        return default if (math.isnan(v) or math.isinf(v)) else v
    except Exception:
        return default


def sanitize_text(txt: str) -> str:
    if not txt or txt == 'nan':
        return '-'
    # Oscura eventuali IBAN o riferimenti carta/nome personale
    s = re.sub(r'\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b', 'IT**MASKED**', str(txt))
    s = re.sub(r'DE PASCALI GIUSEPPE', 'Titolare Conto', s, flags=re.IGNORECASE)
    s = re.sub(r'\*{4}\d{4}', '****XXXX', s)
    return s


def fetch_quotes_and_histories(active_symbols, start_date):
    eur_usd = 1.08
    try:
        p = yf.Ticker("EURUSD=X").fast_info.last_price
        if p and p > 0:
            eur_usd = float(p)
    except Exception:
        pass

    quotes = {}
    histories = {}
    for sym in active_symbols:
        info = TICKER_MAP.get(sym)
        if not info or not info['ticker']:
            quotes[sym] = {'price': 0.0, 'change_pct': 0.0}
            histories[sym] = {'dates': [], 'closes': []}
            continue

        candidates = ['5J50.DE', 'DFND.MI', 'DFND.PA'] if sym == 'IE000U9ODG19' else [info['ticker']]
        live_p, chg_pct = 0.0, 0.0
        hist_dates, hist_closes = [], []

        for cand in candidates:
            try:
                tk = yf.Ticker(cand)
                raw = tk.fast_info.last_price
                prev = tk.fast_info.previous_close or raw
                if raw and raw > 0:
                    live_p = (raw / eur_usd) if (info['currency'] == 'USD' and cand == info['ticker']) else raw
                    chg_pct = ((raw - prev) / prev * 100.0) if (prev and prev > 0) else 0.0
                hist = tk.history(period="1y", interval="1d")
                if hist is not None and not hist.empty:
                    closes = hist['Close']
                    if info['currency'] == 'USD' and cand == info['ticker']:
                        closes = closes / eur_usd
                    idx_naive = hist.index.tz_localize(None) if hist.index.tz is not None else hist.index
                    hist_dates = [d.strftime('%Y-%m-%d') for d in idx_naive]
                    hist_closes = [round(float(v), 4) for v in closes]
                    if live_p <= 0 and len(hist_closes) > 0:
                        live_p = hist_closes[-1]
                    break
            except Exception:
                pass

        quotes[sym] = {'price': round(float(live_p), 4), 'change_pct': round(float(chg_pct), 2)}
        histories[sym] = {'dates': hist_dates, 'closes': hist_closes}

    benchmarks = {}
    for label, bsym in BENCHMARK_MAP.items():
        try:
            hist = yf.Ticker(bsym).history(start=start_date, interval="1d")
            if hist is not None and not hist.empty:
                idx_naive = hist.index.tz_localize(None) if hist.index.tz is not None else hist.index
                base = float(hist['Close'].iloc[0])
                norm = [round((float(v) / base) * 100.0, 2) for v in hist['Close']]
                benchmarks[label] = {
                    'dates': [d.strftime('%Y-%m-%d') for d in idx_naive],
                    'values': norm,
                }
            else:
                benchmarks[label] = {'dates': [], 'values': []}
        except Exception:
            benchmarks[label] = {'dates': [], 'values': []}

    return quotes, histories, benchmarks, round(eur_usd, 4)


def build_data():
    df = pd.read_csv(CSV_PATH)
    df['datetime'] = pd.to_datetime(df['datetime'], utc=True)
    df['date_dt'] = pd.to_datetime(df['date'])
    df = df.sort_values('datetime').reset_index(drop=True)

    for col in ['shares', 'price', 'amount', 'fee', 'tax']:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0.0)

    filename_label = LABEL_PATH.read_text(encoding='utf-8').strip() if LABEL_PATH.exists() else CSV_PATH.name

    # Exact same portfolio engine as app.py
    holdings = {}
    realized_pnl = 0.0
    total_deposits = 0.0
    total_withdrawals = 0.0
    total_dividends = 0.0
    total_interest = 0.0
    total_fees = 0.0
    total_taxes = 0.0
    total_buy_cash = 0.0
    total_sell_cash = 0.0

    # Cumulative cost per asset over time (for Tab 2 stacked chart)
    asset_costs = {}
    cum_records = []
    buy_cum_dates = []
    buy_cum_vals = []
    running_buys = 0.0

    for _, row in df.iterrows():
        t_type = str(row['type']).strip()
        amt = float(row['amount'])
        fee = abs(float(row['fee']))
        tax = abs(float(row['tax']))
        total_fees += fee
        total_taxes += tax

        dt_local = row['datetime'].tz_convert('Europe/Berlin').tz_localize(None)
        dt_iso = dt_local.strftime('%Y-%m-%d %H:%M')
        dt_fmt = dt_local.strftime('%d/%m/%Y %H:%M')

        if t_type in ['CUSTOMER_INPAYMENT', 'TRANSFER_INBOUND', 'TRANSFER_INSTANT_INBOUND']:
            total_deposits += amt
        elif t_type in ['TRANSFER_OUTBOUND', 'PAYOUT']:
            total_withdrawals += abs(amt)
        elif t_type == 'INTEREST_PAYMENT':
            total_interest += amt
        elif t_type == 'DIVIDEND':
            total_dividends += amt
        elif t_type == 'BUY':
            sym = str(row['symbol']).strip()
            shares = float(row['shares'])
            price = float(row['price'])
            buy_cost = abs(amt)
            total_buy_cash += buy_cost
            running_buys += buy_cost
            buy_cum_dates.append(dt_iso)
            buy_cum_vals.append(round(running_buys, 2))

            is_pac = 'Savings plan' in str(row.get('description', ''))
            name = str(row['name']) if pd.notna(row['name']) and str(row['name']).strip() else sym
            asset_class = str(row['asset_class']) if pd.notna(row['asset_class']) and str(row['asset_class']).strip() else 'OTHER'

            if sym not in holdings:
                holdings[sym] = {
                    'symbol': sym,
                    'name': name,
                    'asset_class': asset_class,
                    'shares': 0.0,
                    'total_cost': 0.0,
                    'spot_fees': 0.0,
                    'spot_count': 0,
                    'pac_count': 0,
                    'buy_events': [],
                }
            holdings[sym]['shares'] += shares
            holdings[sym]['total_cost'] += buy_cost
            if is_pac:
                holdings[sym]['pac_count'] += 1
            else:
                holdings[sym]['spot_count'] += 1
                holdings[sym]['spot_fees'] += fee

            current_pmc = holdings[sym]['total_cost'] / holdings[sym]['shares'] if holdings[sym]['shares'] > 0 else 0.0
            holdings[sym]['buy_events'].append({
                'date_iso': dt_iso,
                'date_fmt': dt_fmt,
                'shares': round(shares, 6),
                'price': round(price, 4),
                'amount': round(buy_cost, 2),
                'fee': round(fee, 2),
                'is_pac': is_pac,
                'pmc_after': round(current_pmc, 4),
                'cum_shares': round(holdings[sym]['shares'], 6),
                'cum_invested': round(holdings[sym]['total_cost'], 2),
            })

            if sym not in asset_costs:
                asset_costs[sym] = {'name': name, 'shares': 0.0, 'total_cost': 0.0}
            asset_costs[sym]['shares'] += shares
            asset_costs[sym]['total_cost'] += buy_cost
            snap = {'dt': dt_iso}
            for d in asset_costs.values():
                snap[d['name']] = round(d['total_cost'], 2)
            cum_records.append(snap)

        elif t_type == 'SELL':
            sym = str(row['symbol']).strip()
            sell_shares = abs(float(row['shares']))
            total_sell_cash += amt
            if sym in holdings and holdings[sym]['shares'] > 0:
                avg_cost = holdings[sym]['total_cost'] / holdings[sym]['shares']
                cost_basis = avg_cost * sell_shares
                realized_pnl += (amt - cost_basis - fee)
                holdings[sym]['shares'] -= sell_shares
                holdings[sym]['total_cost'] -= cost_basis
                if holdings[sym]['shares'] <= 1e-5:
                    holdings[sym]['shares'] = 0.0
                    holdings[sym]['total_cost'] = 0.0
            if sym in asset_costs and asset_costs[sym]['shares'] > 0:
                avg_c = asset_costs[sym]['total_cost'] / asset_costs[sym]['shares']
                cb = avg_c * min(sell_shares, asset_costs[sym]['shares'])
                asset_costs[sym]['shares'] -= sell_shares
                asset_costs[sym]['total_cost'] = max(0.0, asset_costs[sym]['total_cost'] - cb)
                snap = {'dt': dt_iso}
                for d in asset_costs.values():
                    snap[d['name']] = round(d['total_cost'], 2)
                cum_records.append(snap)

        elif t_type == 'WARRANT_EXERCISE':
            sym = str(row['symbol']).strip()
            if sym in holdings:
                holdings[sym]['shares'] = 0.0
                holdings[sym]['total_cost'] = 0.0
            if sym in asset_costs:
                asset_costs[sym]['shares'] = 0.0
                asset_costs[sym]['total_cost'] = 0.0
                snap = {'dt': dt_iso}
                for d in asset_costs.values():
                    snap[d['name']] = round(d['total_cost'], 2)
                cum_records.append(snap)

    uninvested_cash = total_deposits + total_dividends + total_interest + total_sell_cash - total_buy_cash - total_withdrawals

    active_syms = [s for s, d in holdings.items() if d['shares'] > 0.0001]
    min_date_str = df['datetime'].min().strftime('%Y-%m-%d')
    quotes, histories, benchmarks, eur_usd = fetch_quotes_and_histories(active_syms, min_date_str)

    active_holdings = []
    total_market_value = 0.0
    total_invested_capital = 0.0

    for sym in active_syms:
        data = holdings[sym]
        shares = data['shares']
        total_cost = data['total_cost']
        pmc = total_cost / shares
        total_invested_capital += total_cost

        q = quotes.get(sym, {})
        live_price = q.get('price', 0.0)
        if not live_price or live_price <= 0:
            live_price = data['buy_events'][-1]['price'] if data['buy_events'] else pmc

        market_val = shares * live_price
        total_market_value += market_val
        unrealized_pnl = market_val - total_cost
        unrealized_pnl_pct = (unrealized_pnl / total_cost * 100.0) if total_cost > 0 else 0.0

        # Build Chart 2 (Invested vs Market Value over time)
        hist = histories.get(sym, {'dates': [], 'closes': []})
        ev_list = data['buy_events']
        ci_dates, ci_vals, mv_vals = [], [], []
        if hist['dates'] and ev_list:
            first_buy_day = ev_list[0]['date_iso'][:10]
            ev_daily = {}
            for ev in ev_list:
                ev_daily[ev['date_iso'][:10]] = (ev['cum_shares'], ev['cum_invested'])
            ev_days_sorted = sorted(ev_daily.keys())
            cur_sh, cur_inv = 0.0, 0.0
            e_idx = 0
            for d_str, close_p in zip(hist['dates'], hist['closes']):
                if d_str < first_buy_day:
                    continue
                while e_idx < len(ev_days_sorted) and ev_days_sorted[e_idx] <= d_str:
                    cur_sh, cur_inv = ev_daily[ev_days_sorted[e_idx]]
                    e_idx += 1
                if cur_sh > 0:
                    ci_dates.append(d_str)
                    ci_vals.append(round(cur_inv, 2))
                    mv_vals.append(round(cur_sh * close_p, 2))
            today_str = datetime.now().strftime('%Y-%m-%d')
            if not ci_dates or ci_dates[-1] < today_str:
                ci_dates.append(today_str)
                ci_vals.append(round(total_cost, 2))
                mv_vals.append(round(market_val, 2))
        else:
            for ev in ev_list:
                ci_dates.append(ev['date_iso'])
                ci_vals.append(ev['cum_invested'])
                mv_vals.append(round(ev['cum_shares'] * ev['price'], 2))

        active_holdings.append({
            'symbol': sym,
            'name': data['name'],
            'asset_class': data['asset_class'],
            'logo': ASSET_LOGOS.get(sym, 'https://www.google.com/s2/favicons?domain=traderepublic.com&sz=128'),
            'shares': round(shares, 6),
            'pmc': round(pmc, 4),
            'live_price': round(live_price, 4),
            'total_cost': round(total_cost, 2),
            'market_value': round(market_val, 2),
            'unrealized_pnl': round(unrealized_pnl, 2),
            'unrealized_pnl_pct': round(unrealized_pnl_pct, 2),
            'change_24h': q.get('change_pct', 0.0),
            'spot_fees': round(data['spot_fees'], 2),
            'spot_count': data['spot_count'],
            'pac_count': data['pac_count'],
            'buy_events': ev_list,
            'history': hist,
            'value_curve': {'dates': ci_dates, 'invested': ci_vals, 'market_val': mv_vals},
        })

    active_holdings.sort(key=lambda x: x['market_value'], reverse=True)
    for h in active_holdings:
        h['weight'] = round((h['market_value'] / total_market_value * 100.0), 2) if total_market_value > 0 else 0.0

    total_latent_pnl = total_market_value - total_invested_capital
    total_latent_pnl_pct = (total_latent_pnl / total_invested_capital * 100.0) if total_invested_capital > 0 else 0.0
    tr_pnl = total_latent_pnl + realized_pnl
    net_cash_profit = tr_pnl + total_dividends + total_interest - total_fees - total_taxes
    total_spot_fees = sum(d.get('spot_fees', 0.0) for d in holdings.values())
    total_spot_orders = sum(d.get('spot_count', 0) for d in holdings.values())

    # Stacked cumulative asset dataframe -> compact dict
    snap_df = pd.DataFrame(cum_records).fillna(0.0)
    stacked_dates = []
    stacked_series = {}
    if not snap_df.empty:
        snap_df = snap_df.drop_duplicates(subset=['dt'], keep='last').reset_index(drop=True)
        latest_vals = snap_df.iloc[-1].drop('dt')
        sorted_assets = latest_vals.sort_values(ascending=False).index.tolist()
        stacked_dates = snap_df['dt'].tolist()
        for a in sorted_assets:
            if snap_df[a].max() > 0:
                stacked_series[a] = [round(float(v), 2) for v in snap_df[a].tolist()]

    # Passive income (Tab 4)
    df_passive = df[df['type'].isin(['INTEREST_PAYMENT', 'DIVIDEND'])].copy()
    passive_monthly = {}
    passive_rows = []
    for _, r in df_passive.iloc[::-1].iterrows():
        tipo = 'Interessi Trade Republic' if r['type'] == 'INTEREST_PAYMENT' else 'Dividendi'
        mese = r['date_dt'].strftime('%Y-%m')
        passive_monthly.setdefault(mese, {'Interessi Trade Republic': 0.0, 'Dividendi': 0.0})
        passive_monthly[mese][tipo] += float(r['amount'])
        passive_rows.append({
            'date': r['date_dt'].strftime('%d/%m/%Y'),
            'type': tipo,
            'name': sanitize_text(str(r.get('name', '-'))),
            'amount': round(float(r['amount']), 2),
        })
    pm_months = sorted(passive_monthly.keys())

    # Full sanitized transactions log (Tab 5)
    transactions = []
    for _, r in df.iloc[::-1].iterrows():
        dt_local = r['datetime'].tz_convert('Europe/Berlin').tz_localize(None)
        transactions.append({
            'date': dt_local.strftime('%d/%m/%Y %H:%M'),
            'type': str(r['type']).strip(),
            'name': sanitize_text(str(r['name']) if pd.notna(r['name']) else '-'),
            'symbol': str(r['symbol']).strip() if pd.notna(r['symbol']) else '-',
            'shares': round(float(r['shares']), 6),
            'price': round(float(r['price']), 4),
            'amount': round(float(r['amount']), 2),
            'fee': round(float(r['fee']), 2),
            'description': sanitize_text(str(r['description']) if pd.notna(r['description']) else '-'),
        })

    return {
        'generated_at': datetime.now().strftime('%d/%m/%Y %H:%M'),
        'filename_label': filename_label,
        'eur_usd': eur_usd,
        'kpis': {
            'total_market_value': round(total_market_value, 2),
            'uninvested_cash': round(uninvested_cash, 2),
            'total_latent_pnl': round(total_latent_pnl, 2),
            'total_latent_pnl_pct': round(total_latent_pnl_pct, 2),
            'realized_pnl': round(realized_pnl, 2),
            'total_dividends': round(total_dividends, 2),
            'total_interest': round(total_interest, 2),
            'tr_pnl': round(tr_pnl, 2),
            'net_cash_profit': round(net_cash_profit, 2),
            'total_fees': round(total_fees, 2),
            'total_spot_fees': round(total_spot_fees, 2),
            'total_spot_orders': int(total_spot_orders),
        },
        'holdings': active_holdings,
        'benchmarks': benchmarks,
        'stacked': {'dates': stacked_dates, 'series': stacked_series},
        'buys_total': {'dates': buy_cum_dates, 'values': buy_cum_vals},
        'passive': {
            'months': pm_months,
            'interest': [round(passive_monthly[m]['Interessi Trade Republic'], 2) for m in pm_months],
            'dividends': [round(passive_monthly[m]['Dividendi'], 2) for m in pm_months],
            'rows': passive_rows,
        },
        'transactions': transactions,
        'transaction_types': sorted(df['type'].dropna().astype(str).unique().tolist()),
    }


def render_html(data: dict) -> str:
    data_json = json.dumps(data, ensure_ascii=False)
    k = data['kpis']

    lat_cls = 'badge-pos' if k['total_latent_pnl'] >= 0 else 'badge-neg'
    lat_sign = '+' if k['total_latent_pnl'] >= 0 else ''
    r_cls = 'badge-pos' if k['realized_pnl'] >= 0 else 'badge-neg'
    r_sign = '+' if k['realized_pnl'] >= 0 else ''
    tr_cls = 'badge-pos' if k['tr_pnl'] >= 0 else 'badge-neg'
    tr_sign = '+' if k['tr_pnl'] >= 0 else ''

    return f"""<!DOCTYPE html>
<html lang="it" data-theme="dark">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>QuantumTrack • Trade Republic Portfolio Tracker</title>
  <link rel="icon" href="data:image/svg+xml,<svg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 100 100%22><text y=%22.9em%22 font-size=%2290%22>📈</text></svg>">
  <script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
  <style>
    :root[data-theme="dark"] {{
      --bg-app: #0d1117;
      --bg-sidebar: #161b22;
      --text-primary: #f0f6fc;
      --text-secondary: #8b949e;
      --card-bg: linear-gradient(135deg, rgba(22, 27, 34, 0.95) 0%, rgba(28, 33, 40, 0.98) 100%);
      --card-solid: #161b22;
      --card-border: #30363d;
      --card-shadow: 0 8px 24px rgba(0, 0, 0, 0.4);
      --input-bg: #21262d;
      --btn-bg: #21262d;
      --btn-hover: #30363d;
      --primary-grad: linear-gradient(135deg, #1f6feb 0%, #238636 100%);
      --primary-border: #388bfd;
      --badge-pos-bg: rgba(63, 185, 80, 0.18);
      --badge-pos-color: #3fb950;
      --badge-neg-bg: rgba(248, 81, 73, 0.18);
      --badge-neg-color: #f85149;
      --badge-neutral-bg: rgba(88, 166, 255, 0.18);
      --badge-neutral-color: #58a6ff;
      --tab-active: #58a6ff;
      --tab-active-bg: rgba(88, 166, 255, 0.08);
      --code-bg: #21262d;
      --code-color: #7ee787;
      --info-bg: rgba(255,255,255,0.05);
      --success-bg: rgba(46, 160, 67, 0.15);
      --success-border: rgba(63, 185, 80, 0.4);
      --success-color: #7ee787;
    }}
    :root[data-theme="light"] {{
      --bg-app: #f6f8fa;
      --bg-sidebar: #ffffff;
      --text-primary: #1f2328;
      --text-secondary: #57606a;
      --card-bg: #ffffff;
      --card-solid: #ffffff;
      --card-border: #d0d7de;
      --card-shadow: 0 2px 10px rgba(140, 149, 159, 0.12);
      --input-bg: #ffffff;
      --btn-bg: #ffffff;
      --btn-hover: #f1f5f9;
      --primary-grad: linear-gradient(135deg, #0969da 0%, #1a7f37 100%);
      --primary-border: #0969da;
      --badge-pos-bg: rgba(26, 127, 55, 0.12);
      --badge-pos-color: #1a7f37;
      --badge-neg-bg: rgba(207, 34, 46, 0.12);
      --badge-neg-color: #cf222e;
      --badge-neutral-bg: rgba(9, 105, 218, 0.10);
      --badge-neutral-color: #0969da;
      --tab-active: #0969da;
      --tab-active-bg: rgba(9, 105, 218, 0.06);
      --code-bg: #eaeef2;
      --code-color: #0969da;
      --info-bg: rgba(0,0,0,0.03);
      --success-bg: rgba(26, 127, 55, 0.1);
      --success-border: rgba(26, 127, 55, 0.35);
      --success-color: #1a7f37;
    }}

    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: "Source Sans Pro", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background-color: var(--bg-app);
      color: var(--text-primary);
      display: flex;
      min-height: 100vh;
    }}

    /* Sidebar identical to Streamlit QuantumTrack */
    .sidebar {{
      width: 280px;
      min-width: 280px;
      background-color: var(--bg-sidebar);
      border-right: 1px solid var(--card-border);
      padding: 24px 20px;
      display: flex;
      flex-direction: column;
      gap: 14px;
      position: sticky;
      top: 0;
      height: 100vh;
      overflow-y: auto;
    }}
    .sidebar h2 {{ font-size: 1.5rem; font-weight: 700; display: flex; align-items: center; gap: 8px; }}
    .caption {{ font-size: 0.85rem; color: var(--text-secondary); line-height: 1.4; }}
    .divider {{ border: none; border-top: 1px solid var(--card-border); margin: 4px 0; }}

    .radio-group {{ display: flex; flex-direction: column; gap: 8px; margin-top: 6px; }}
    .radio-opt {{
      display: flex; align-items: center; gap: 8px; font-size: 0.92rem; cursor: pointer;
      padding: 6px 10px; border-radius: 8px; border: 1px solid transparent;
    }}
    .radio-opt:hover {{ background: var(--tab-active-bg); }}
    .radio-opt input {{ accent-color: var(--tab-active); cursor: pointer; }}

    .status-box {{
      background: var(--success-bg);
      border: 1px solid var(--success-border);
      color: var(--success-color);
      padding: 10px 12px;
      border-radius: 8px;
      font-size: 0.85rem;
      line-height: 1.4;
    }}
    code {{
      background-color: var(--code-bg);
      color: var(--code-color);
      border: 1px solid var(--card-border);
      padding: 2px 6px;
      border-radius: 5px;
      font-size: 0.88em;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    }}

    /* Main Content */
    .main {{
      flex: 1;
      padding: 28px 36px 48px;
      max-width: 100%;
      overflow-x: hidden;
    }}
    .main h2.page-title {{ font-size: 1.75rem; font-weight: 700; margin-bottom: 4px; }}
    .subtext {{ color: var(--text-secondary); font-size: 0.95rem; margin-bottom: 20px; }}

    /* 5 KPI Cards */
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(5, minmax(0, 1fr));
      gap: 14px;
      margin-bottom: 26px;
    }}
    .kpi-card {{
      background: var(--card-bg);
      border: 1px solid var(--card-border);
      border-radius: 12px;
      padding: 18px 18px;
      box-shadow: var(--card-shadow);
    }}
    .kpi-label {{
      font-size: 0.76rem;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      color: var(--text-secondary);
      font-weight: 600;
      margin-bottom: 8px;
    }}
    .kpi-value {{
      font-size: 1.65rem;
      font-weight: 700;
      color: var(--text-primary);
      margin-bottom: 6px;
      line-height: 1.2;
      font-variant-numeric: tabular-nums;
    }}
    .kpi-sub {{ font-size: 0.82rem; font-weight: 500; }}

    .badge-pos {{ color: var(--badge-pos-color); background: var(--badge-pos-bg); padding: 3px 8px; border-radius: 6px; font-weight: 600; display: inline-block; }}
    .badge-neg {{ color: var(--badge-neg-color); background: var(--badge-neg-bg); padding: 3px 8px; border-radius: 6px; font-weight: 600; display: inline-block; }}
    .badge-neutral {{ color: var(--badge-neutral-color); background: var(--badge-neutral-bg); padding: 3px 8px; border-radius: 6px; font-weight: 600; display: inline-block; }}

    /* Tabs */
    .tabs-bar {{
      display: flex;
      gap: 8px;
      border-bottom: 1px solid var(--card-border);
      margin-bottom: 22px;
      overflow-x: auto;
    }}
    .tab-btn {{
      background: transparent;
      border: none;
      border-bottom: 2px solid transparent;
      border-radius: 8px 8px 0 0;
      padding: 10px 16px;
      font-size: 0.92rem;
      font-weight: 600;
      color: var(--text-secondary);
      cursor: pointer;
      white-space: nowrap;
      transition: all 0.15s;
    }}
    .tab-btn:hover {{ color: var(--text-primary); background: var(--tab-active-bg); }}
    .tab-btn.active {{
      color: var(--tab-active);
      border-bottom-color: var(--tab-active);
      background: var(--tab-active-bg);
    }}
    .tab-pane {{ display: none; }}
    .tab-pane.active {{ display: block; }}

    /* Tab 1: 2-Column Resource Selector + Detail */
    .pmc-layout {{
      display: grid;
      grid-template-columns: 310px 1fr;
      gap: 24px;
      align-items: start;
    }}
    .asset-list {{ display: flex; flex-direction: column; gap: 10px; }}
    .asset-row {{ display: flex; align-items: center; gap: 10px; }}
    .asset-logo {{
      width: 34px; height: 34px; border-radius: 6px; background: #fff; padding: 2px;
      border: 1px solid var(--card-border); flex-shrink: 0;
    }}
    .asset-btn {{
      flex: 1;
      background: var(--btn-bg);
      color: var(--text-primary);
      border: 1px solid var(--card-border);
      border-radius: 8px;
      padding: 9px 12px;
      text-align: left;
      cursor: pointer;
      box-shadow: var(--card-shadow);
      transition: all 0.15s;
    }}
    .asset-btn:hover {{ background: var(--btn-hover); border-color: var(--tab-active); }}
    .asset-btn.selected {{
      background: var(--primary-grad);
      color: #ffffff;
      border-color: var(--primary-border);
    }}
    .asset-btn .a-name {{ font-weight: 600; font-size: 0.9rem; display: block; }}
    .asset-btn .a-meta {{ font-size: 0.8rem; opacity: 0.9; margin-top: 2px; display: block; }}

    .detail-header {{ display: flex; align-items: center; gap: 14px; margin-bottom: 16px; }}
    .detail-header img {{
      width: 44px; height: 44px; border-radius: 9px; border: 1px solid var(--card-border);
      background: #fff; padding: 3px; box-shadow: var(--card-shadow);
    }}
    .metrics-6 {{
      display: grid;
      grid-template-columns: repeat(6, minmax(0, 1fr));
      gap: 10px;
      margin-bottom: 18px;
    }}
    .metrics-4 {{
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 14px;
      margin-bottom: 20px;
    }}
    .metric-box {{
      background: var(--card-bg);
      border: 1px solid var(--card-border);
      border-radius: 10px;
      padding: 12px 14px;
      box-shadow: var(--card-shadow);
    }}
    .metric-label {{ font-size: 0.78rem; color: var(--text-secondary); font-weight: 600; margin-bottom: 4px; }}
    .metric-val {{ font-size: 1.25rem; font-weight: 700; font-variant-numeric: tabular-nums; }}
    .metric-delta {{ font-size: 0.78rem; margin-top: 3px; font-weight: 600; }}

    .chart-box {{
      background: var(--card-solid);
      border: 1px solid var(--card-border);
      border-radius: 12px;
      padding: 10px;
      margin-bottom: 18px;
    }}
    .two-col {{ display: grid; grid-template-columns: 1fr 1fr; gap: 18px; margin-bottom: 20px; }}

    /* Expander & Tables */
    details.expander {{
      background: var(--card-solid);
      border: 1px solid var(--card-border);
      border-radius: 10px;
      padding: 12px 16px;
      margin-top: 8px;
    }}
    details.expander summary {{ cursor: pointer; font-weight: 600; font-size: 0.94rem; }}
    .table-wrap {{ overflow-x: auto; margin-top: 12px; border: 1px solid var(--card-border); border-radius: 8px; background: var(--card-solid); }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.86rem; }}
    th {{
      text-align: left; padding: 10px 12px; color: var(--text-secondary);
      border-bottom: 1px solid var(--card-border); font-weight: 600; white-space: nowrap;
    }}
    td {{
      padding: 9px 12px; border-bottom: 1px solid var(--card-border);
      white-space: nowrap; font-variant-numeric: tabular-nums;
    }}
    tr:last-child td {{ border-bottom: none; }}

    /* Controls */
    select, input[type="text"] {{
      background: var(--input-bg);
      color: var(--text-primary);
      border: 1px solid var(--card-border);
      border-radius: 8px;
      padding: 9px 12px;
      font-size: 0.9rem;
      outline: none;
    }}
    select:focus, input[type="text"]:focus {{ border-color: var(--tab-active); }}
    .bench-row {{ display: grid; grid-template-columns: 280px 1fr; gap: 16px; align-items: end; margin-bottom: 16px; }}
    .info-box {{
      padding: 10px 14px; border-radius: 8px; background: var(--info-bg);
      border: 1px solid var(--card-border); font-size: 0.86rem; color: var(--text-secondary);
    }}
    .mode-radios {{ display: flex; flex-wrap: wrap; gap: 16px; margin: 12px 0 16px; }}
    .filter-chips {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }}
    .chip {{
      padding: 5px 10px; border-radius: 999px; font-size: 0.8rem; font-weight: 600;
      border: 1px solid var(--card-border); background: var(--btn-bg); color: var(--text-secondary); cursor: pointer;
    }}
    .chip.active {{ background: var(--tab-active-bg); color: var(--tab-active); border-color: var(--tab-active); }}
    .dl-btn {{
      margin-top: 14px; padding: 9px 16px; border-radius: 8px; border: 1px solid var(--card-border);
      background: var(--btn-bg); color: var(--text-primary); font-weight: 600; cursor: pointer;
    }}
    .dl-btn:hover {{ border-color: var(--tab-active); color: var(--tab-active); }}

    @media (max-width: 1180px) {{
      .kpi-grid {{ grid-template-columns: repeat(2, 1fr); }}
      .metrics-6 {{ grid-template-columns: repeat(3, 1fr); }}
      .pmc-layout {{ grid-template-columns: 1fr; }}
    }}
    @media (max-width: 820px) {{
      body {{ flex-direction: column; }}
      .sidebar {{ width: 100%; height: auto; position: static; border-right: none; border-bottom: 1px solid var(--card-border); }}
      .main {{ padding: 18px 16px 36px; }}
      .kpi-grid, .two-col, .metrics-4, .bench-row {{ grid-template-columns: 1fr; }}
      .metrics-6 {{ grid-template-columns: repeat(2, 1fr); }}
    }}
  </style>
</head>
<body>
  <!-- SIDEBAR -->
  <aside class="sidebar">
    <div>
      <h2>📊 QuantumTrack</h2>
      <div class="caption">Trade Republic Portfolio Intelligence</div>
    </div>
    <hr class="divider" />
    <div>
      <div style="font-size:0.88rem;font-weight:600;margin-bottom:4px;">🎨 Tema Interfaccia</div>
      <div class="radio-group">
        <label class="radio-opt"><input type="radio" name="theme" value="dark" checked onchange="setTheme('dark')" /> 🌙 Scuro (Dark)</label>
        <label class="radio-opt"><input type="radio" name="theme" value="light" onchange="setTheme('light')" /> ☀️ Chiaro (Light)</label>
      </div>
    </div>
    <hr class="divider" />
    <div class="status-box">
      File attivo: <code>{data['filename_label']}</code><br/>
      <span style="font-size:0.78rem;opacity:0.9;">Aggiornato: {data['generated_at']}</span>
    </div>
    <hr class="divider" />
    <div class="caption">
      Feed quotazioni continue via Tradegate / LSX / US Live.<br/>
      Cambio EUR/USD: <b>{data['eur_usd']}</b><br/>
      Modalità GitHub Pages (IBAN e dati personali oscurati).
    </div>
  </aside>

  <!-- MAIN CONTENT -->
  <main class="main">
    <h2 class="page-title">📊 Dashboard Portafoglio Trade Republic</h2>
    <p class="subtext">Prezzi allineati in tempo reale continuo con Lang &amp; Schwarz / Tradegate.</p>

    <!-- 5 KPI CARDS -->
    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">Valore Titoli (Investimenti)</div>
        <div class="kpi-value">{k['total_market_value']:,.2f} €</div>
        <div class="kpi-sub"><span class="badge-neutral">Liquidità: {k['uninvested_cash']:,.2f} €</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">P&amp;L Latente (Non Realizzato)</div>
        <div class="kpi-value">{lat_sign}{k['total_latent_pnl']:,.2f} €</div>
        <div class="kpi-sub"><span class="{lat_cls}">{lat_sign}{k['total_latent_pnl_pct']:.2f}%</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">P&amp;L Realizzato</div>
        <div class="kpi-value">{r_sign}{k['realized_pnl']:,.2f} €</div>
        <div class="kpi-sub"><span class="{r_cls}">Chiusure: Solana</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Rendita Passiva Incassata</div>
        <div class="kpi-value">{(k['total_dividends'] + k['total_interest']):,.2f} €</div>
        <div class="kpi-sub"><span class="badge-neutral">Div: {k['total_dividends']:.2f}€ | Int: {k['total_interest']:.2f}€</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">P&amp;L Portafoglio (Trade Republic)</div>
        <div class="kpi-value">{tr_sign}{k['tr_pnl']:,.2f} €</div>
        <div class="kpi-sub"><span class="{tr_cls}">Netto cassa: {k['net_cash_profit']:+,.2f}€ (Comm. Spot: -{k['total_spot_fees']:.2f}€)</span></div>
      </div>
    </div>

    <!-- TABS NAVIGATION -->
    <div class="tabs-bar">
      <button class="tab-btn active" onclick="openTab('tab1', this)">📈 Analisi PMC &amp; Piani di Accumulo (PAC)</button>
      <button class="tab-btn" onclick="openTab('tab2', this)">🌐 Andamento &amp; Benchmark Live</button>
      <button class="tab-btn" onclick="openTab('tab3', this)">🥧 Asset Allocation &amp; Pesi</button>
      <button class="tab-btn" onclick="openTab('tab4', this)">💰 Rendita Passiva &amp; Interessi</button>
      <button class="tab-btn" onclick="openTab('tab5', this)">📋 Registro Transazioni Trade Republic</button>
    </div>

    <!-- TAB 1: ANALISI PMC -->
    <section id="tab1" class="tab-pane active">
      <h3 style="margin-bottom:4px;">🎯 Analisi PMC &amp; Storico Acquisti</h3>
      <p class="subtext">Seleziona una risorsa dalla colonna a sinistra per analizzare il Prezzo Medio di Carico e l'effetto PAC.</p>
      <div class="pmc-layout">
        <div>
          <h4 style="margin-bottom:12px;">📂 Risorse in Portafoglio</h4>
          <div id="assetList" class="asset-list"></div>
        </div>
        <div>
          <div id="assetDetailHeader" class="detail-header"></div>
          <div id="assetMetrics" class="metrics-6"></div>
          <div class="chart-box"><div id="chartPmc" style="height:390px;"></div></div>
          <div class="chart-box"><div id="chartVal" style="height:340px;"></div></div>
          <details class="expander" id="eventsExpander">
            <summary id="eventsSummary">Storico esecuzioni PAC e acquisti</summary>
            <div class="table-wrap"><table id="eventsTable"><thead><tr>
              <th>Data</th><th>Tipo Ordine</th><th>Quote</th><th>Prezzo Eseguito (€)</th>
              <th>Controvalore (€)</th><th>Capitale Cumulativo (€)</th><th>Commissione (€)</th><th>Nuovo PMC (€)</th>
            </tr></thead><tbody></tbody></table></div>
          </details>
        </div>
      </div>
    </section>

    <!-- TAB 2: BENCHMARK & CUMULATIVO -->
    <section id="tab2" class="tab-pane">
      <h3 style="margin-bottom:4px;">🌐 Confronto Performance Portafoglio vs Benchmark</h3>
      <p class="subtext">Confronta la crescita percentuale rispetto ai principali indici mondiali e di settore (Base 100).</p>
      <div class="bench-row">
        <div>
          <label style="display:block;font-size:0.84rem;color:var(--text-secondary);margin-bottom:6px;">Scegli Benchmark di Mercato</label>
          <select id="benchmarkSelect" style="width:100%;" onchange="renderTab2()">
            <option value="MSCI World (URTH)">MSCI World (URTH)</option>
            <option value="NASDAQ-100 (^NDX)">NASDAQ-100 (^NDX)</option>
            <option value="S&P 500 (^GSPC)">S&amp;P 500 (^GSPC)</option>
            <option value="Semiconductor Sector (SMH)">Semiconductor Sector (SMH)</option>
          </select>
        </div>
        <div id="benchDescBox" class="info-box"></div>
      </div>
      <div class="chart-box"><div id="chartBench" style="height:430px;"></div></div>
      <hr class="divider" style="margin:22px 0;" />
      <h3 style="margin-bottom:4px;">📊 Evoluzione del Valore Cumulativo per Singolo Asset</h3>
      <p class="subtext" style="margin-bottom:8px;">Progressione temporale del capitale investito per ciascun asset in portafoglio.</p>
      <div class="mode-radios">
        <label class="radio-opt"><input type="radio" name="capMode" value="stacked" checked onchange="renderCumChart()" /> Area Cumulativa Impilata (Stacked)</label>
        <label class="radio-opt"><input type="radio" name="capMode" value="lines" onchange="renderCumChart()" /> Confronto Linee Singoli Asset</label>
        <label class="radio-opt"><input type="radio" name="capMode" value="total" onchange="renderCumChart()" /> Totale Portafoglio Aggregato</label>
      </div>
      <div class="chart-box"><div id="chartCum" style="height:420px;"></div></div>
    </section>

    <!-- TAB 3: ASSET ALLOCATION -->
    <section id="tab3" class="tab-pane">
      <h3 style="margin-bottom:14px;">🥧 Ripartizione del Portafoglio &amp; Pesi</h3>
      <div class="two-col">
        <div class="chart-box" style="margin:0;"><div id="chartPieClass" style="height:380px;"></div></div>
        <div class="chart-box" style="margin:0;"><div id="chartPieInst" style="height:380px;"></div></div>
      </div>
      <h4 style="margin-bottom:8px;">Riepilogo Dettagliato delle Posizioni Aperte</h4>
      <div class="table-wrap"><table id="holdingsTable"><thead><tr>
        <th>Strumento</th><th>Simbolo / ISIN</th><th>Classe</th><th>Peso (%)</th><th>Quote</th>
        <th>PMC (€)</th><th>Prezzo Live (€)</th><th>Totale Investito</th><th>Controvalore Attuale</th>
        <th>Commissioni Spot</th><th>P&amp;L Latente (€)</th><th>P&amp;L Latente (%)</th>
      </tr></thead><tbody></tbody></table></div>
    </section>

    <!-- TAB 4: RENDITA PASSIVA -->
    <section id="tab4" class="tab-pane">
      <h3 style="margin-bottom:14px;">💰 Flussi di Rendita Passiva &amp; Liquidità</h3>
      <div class="metrics-4">
        <div class="metric-box"><div class="metric-label">Interessi Liquidità Trade Republic</div><div class="metric-val">{k['total_interest']:.2f} €</div><div class="metric-delta" style="color:var(--text-secondary);">Accreditati su conto</div></div>
        <div class="metric-box"><div class="metric-label">Dividendi Azionari Ricevuti</div><div class="metric-val">{k['total_dividends']:.2f} €</div><div class="metric-delta" style="color:var(--text-secondary);">NVIDIA, ASML, ecc.</div></div>
        <div class="metric-box"><div class="metric-label">Rendita Passiva Totale</div><div class="metric-val">{(k['total_interest'] + k['total_dividends']):.2f} €</div><div class="metric-delta" style="color:var(--badge-pos-color);">Cash generato</div></div>
        <div class="metric-box"><div class="metric-label">Commissioni Pagate (TR)</div><div class="metric-val">-{k['total_fees']:.2f} €</div><div class="metric-delta" style="color:var(--text-secondary);">Spot: -{k['total_spot_fees']:.2f}€ ({k['total_spot_orders']} ordini)</div></div>
      </div>
      <div class="chart-box"><div id="chartPassive" style="height:380px;"></div></div>
      <div class="table-wrap"><table id="passiveTable"><thead><tr><th>Data</th><th>Tipo</th><th>Descrizione</th><th>Importo (€)</th></tr></thead><tbody></tbody></table></div>
    </section>

    <!-- TAB 5: REGISTRO TRANSAZIONI -->
    <section id="tab5" class="tab-pane">
      <h3 style="margin-bottom:12px;">📋 Registro Completo delle Operazioni</h3>
      <div id="typeChips" class="filter-chips"></div>
      <input type="text" id="txSearch" placeholder="Cerca per strumento, descrizione o ISIN..." style="width:100%;max-width:460px;margin-bottom:10px;" oninput="renderTransactions()" />
      <div class="table-wrap" style="max-height:520px;overflow-y:auto;"><table id="txTable"><thead><tr>
        <th>Data</th><th>Tipo</th><th>Strumento</th><th>Simbolo / ISIN</th><th>Quote</th>
        <th>Prezzo (€)</th><th>Importo (€)</th><th>Commissioni (€)</th><th>Descrizione</th>
      </tr></thead><tbody></tbody></table></div>
      <button class="dl-btn" onclick="downloadFilteredCsv()">Scarica Dati Filtrati in CSV 📥</button>
    </section>
  </main>

  <script>
    const DATA = {data_json};
    let currentTheme = 'dark';
    let selectedSymbol = DATA.holdings.length ? DATA.holdings[0].symbol : null;
    let activeTypes = new Set(DATA.transaction_types);

    const PLOTLY_CFG = {{ scrollZoom: true, displayModeBar: true, displaylogo: false, responsive: true }};
    const BENCH_DESC = {{
      "MSCI World (URTH)": "🌍 <b>Azionario Globale:</b> Oltre 1.500 società dei 23 Paesi sviluppati mondiali.",
      "NASDAQ-100 (^NDX)": "💻 <b>Tech &amp; Growth:</b> Le 100 maggiori società tecnologiche (ottimo per ASML, Nvidia, chip).",
      "S&P 500 (^GSPC)": "🇺🇸 <b>Wall Street:</b> Le 500 maggiori aziende quotate negli Stati Uniti.",
      "Semiconductor Sector (SMH)": "⚡ <b>Semiconduttori:</b> Indice puro dei semiconduttori globali (VanEck Semiconductor)."
    }};

    function themeColors() {{
      const d = currentTheme === 'dark';
      return {{
        isDark: d,
        text: d ? '#f0f6fc' : '#1f2328',
        sec: d ? '#8b949e' : '#57606a',
        plotBg: d ? 'rgba(22, 27, 34, 0.6)' : '#ffffff',
        grid: d ? '#30363d' : '#e1e4e8',
        lineMarket: d ? '#8b949e' : '#57606a',
        linePmc: d ? '#58a6ff' : '#0969da',
        pac: d ? '#3fb950' : '#1a7f37',
        man: d ? '#bc8cff' : '#8250df',
        bench: d ? '#d29922' : '#9a6700',
        capLine: d ? '#238636' : '#1a7f37',
        capFill: d ? 'rgba(35, 134, 54, 0.25)' : 'rgba(26, 127, 55, 0.15)',
        hoverBg: d ? '#1c2128' : '#ffffff',
        palette: d
          ? ['#388bfd','#2ea043','#f0883e','#a371f7','#f778ba','#56d4dd','#d29922','#bc8cff','#58a6ff','#3fb950']
          : ['#0969da','#1a7f37','#bc4c00','#8250df','#bf3989','#1f883d','#9a6700','#6e40c9','#0550ae','#116329']
      }};
    }}

    const fmtEur = (n) => Number(n).toLocaleString('it-IT', {{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}) + ' €';
    const fmtSignEur = (n) => (n >= 0 ? '+' : '') + fmtEur(n);
    const fmtPct = (n) => (n >= 0 ? '+' : '') + Number(n).toFixed(2) + '%';

    function setTheme(mode) {{
      currentTheme = mode;
      document.documentElement.setAttribute('data-theme', mode);
      renderAllCharts();
    }}

    function openTab(tabId, btn) {{
      document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      document.getElementById(tabId).classList.add('active');
      btn.classList.add('active');
      setTimeout(() => {{
        renderAllCharts();
        window.dispatchEvent(new Event('resize'));
      }}, 30);
    }}

    function renderAssetList() {{
      const box = document.getElementById('assetList');
      box.innerHTML = '';
      DATA.holdings.forEach(h => {{
        const row = document.createElement('div');
        row.className = 'asset-row';
        row.innerHTML = `
          <img class="asset-logo" src="${{h.logo}}" alt="">
          <button class="asset-btn ${{h.symbol === selectedSymbol ? 'selected' : ''}}" onclick="selectAsset('${{h.symbol}}')">
            <span class="a-name">${{h.name}}</span>
            <span class="a-meta">${{fmtEur(h.market_value)}} | ${{fmtPct(h.unrealized_pnl_pct)}}</span>
          </button>
        `;
        box.appendChild(row);
      }});
    }}

    function selectAsset(sym) {{
      selectedSymbol = sym;
      renderAssetList();
      renderTab1Detail();
    }}

    function renderTab1Detail() {{
      const h = DATA.holdings.find(x => x.symbol === selectedSymbol);
      if (!h) return;
      const c = themeColors();
      const distPmc = h.pmc > 0 ? ((h.live_price - h.pmc) / h.pmc) * 100 : 0;

      document.getElementById('assetDetailHeader').innerHTML = `
        <img src="${{h.logo}}" alt="">
        <div>
          <h3 style="font-size:1.35rem;margin-bottom:2px;">${{h.name}}</h3>
          <span class="caption"><code>${{h.symbol}}</code> • ${{h.asset_class}}</span>
        </div>
      `;

      const spotLbl = h.spot_count > 0 ? `${{h.spot_count}} ordini spot` : '0€ (Solo PAC)';
      document.getElementById('assetMetrics').innerHTML = `
        <div class="metric-box"><div class="metric-label">Valore Totale (€)</div><div class="metric-val">${{fmtEur(h.market_value)}}</div><div class="metric-delta" style="color:var(--text-secondary);">Investiti: ${{fmtEur(h.total_cost)}}</div></div>
        <div class="metric-box"><div class="metric-label">Quote Detenute</div><div class="metric-val">${{h.shares.toFixed(4)}}</div></div>
        <div class="metric-box"><div class="metric-label">Prezzo Medio (PMC)</div><div class="metric-val">${{fmtEur(h.pmc)}}</div><div class="metric-delta" style="color:${{distPmc>=0?c.pac:'#f85149'}};">Dist: ${{fmtPct(distPmc)}}</div></div>
        <div class="metric-box"><div class="metric-label">Prezzo Attuale Live</div><div class="metric-val">${{fmtEur(h.live_price)}}</div><div class="metric-delta" style="color:${{h.change_24h>=0?c.pac:'#f85149'}};">${{fmtPct(h.change_24h)}} (24h)</div></div>
        <div class="metric-box"><div class="metric-label">P&amp;L Strumento</div><div class="metric-val">${{fmtSignEur(h.unrealized_pnl)}}</div><div class="metric-delta" style="color:${{h.unrealized_pnl>=0?c.pac:'#f85149'}};">${{fmtPct(h.unrealized_pnl_pct)}}</div></div>
        <div class="metric-box"><div class="metric-label">Commissioni Spot</div><div class="metric-val">${{fmtEur(h.spot_fees)}}</div><div class="metric-delta" style="color:var(--text-secondary);">${{spotLbl}}</div></div>
      `;

      // Chart 1: Market Price + PMC + PAC + Spot
      const traces1 = [];
      if (h.history && h.history.dates.length) {{
        traces1.push({{
          x: h.history.dates, y: h.history.closes, mode: 'lines', name: 'Prezzo Storico Mercato (€)',
          line: {{ color: c.lineMarket, width: 1.5, dash: 'dot' }}, opacity: 0.75,
          hovertemplate: 'Prezzo Mercato: %{{y:.2f}} €<extra></extra>'
        }});
      }}
      traces1.push({{
        x: h.buy_events.map(e => e.date_iso), y: h.buy_events.map(e => e.pmc_after),
        mode: 'lines+markers', line: {{ color: c.linePmc, width: 3, shape: 'hv' }},
        marker: {{ size: 6, color: c.linePmc }}, name: 'Evoluzione PMC (€)',
        hovertemplate: 'PMC: %{{y:.2f}} €<extra></extra>'
      }});

      const pac = h.buy_events.filter(e => e.is_pac);
      const man = h.buy_events.filter(e => !e.is_pac);
      if (pac.length) {{
        traces1.push({{
          x: pac.map(e => e.date_iso), y: pac.map(e => e.price), mode: 'markers', name: 'Esecuzione PAC (0€ Fee)',
          marker: {{ symbol: 'triangle-up', size: 12, color: c.pac, line: {{ width: 1.5, color: '#fff' }} }},
          customdata: pac.map(e => [e.date_fmt, e.shares.toFixed(4), e.price.toFixed(2)+' €', e.amount.toFixed(2)+' €', e.pmc_after.toFixed(2)+' €', fmtEur(e.cum_invested)]),
          hovertemplate: '<b>🟢 Esecuzione PAC (0€ Fee)</b><br>📅 %{{customdata[0]}}<br>📦 Quote: <b>%{{customdata[1]}}</b><br>💶 Prezzo: <b>%{{customdata[2]}}</b><br>💰 Ordine: <b>%{{customdata[3]}}</b><br>📈 Cumulato: <b>%{{customdata[5]}}</b><br>🎯 Nuovo PMC: <b>%{{customdata[4]}}</b><extra></extra>'
        }});
      }}
      if (man.length) {{
        traces1.push({{
          x: man.map(e => e.date_iso), y: man.map(e => e.price), mode: 'markers', name: 'Acquisto Spot (1€ Fee)',
          marker: {{ symbol: 'circle', size: 12, color: c.man, line: {{ width: 1.5, color: '#fff' }} }},
          customdata: man.map(e => [e.date_fmt, e.shares.toFixed(4), e.price.toFixed(2)+' €', e.amount.toFixed(2)+' €', e.pmc_after.toFixed(2)+' €', fmtEur(e.cum_invested)]),
          hovertemplate: '<b>🟣 Acquisto Spot (Manuale)</b><br>📅 %{{customdata[0]}}<br>📦 Quote: <b>%{{customdata[1]}}</b><br>💶 Prezzo: <b>%{{customdata[2]}}</b><br>💰 Ordine: <b>%{{customdata[3]}}</b><br>📈 Cumulato: <b>%{{customdata[5]}}</b><br>🎯 Nuovo PMC: <b>%{{customdata[4]}}</b><extra></extra>'
        }});
      }}

      const refColor = h.live_price >= h.pmc ? c.pac : '#cf222e';
      Plotly.newPlot('chartPmc', traces1, {{
        paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: c.plotBg, font: {{ color: c.text }},
        title: {{ text: `1. Prezzo di Mercato, PMC & Acquisti • ${{h.name}}`, font: {{ color: c.text, size: 14 }} }},
        xaxis: {{ title: 'Data', gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        yaxis: {{ title: 'Prezzo Unitario (€)', gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        shapes: [{{ type: 'line', xref: 'paper', x0: 0, x1: 1, y0: h.live_price, y1: h.live_price, line: {{ color: refColor, dash: 'dash', width: 1.8 }} }}],
        annotations: [{{ xref: 'paper', x: 1, y: h.live_price, text: `Live: ${{h.live_price.toFixed(2)}} €`, showarrow: false, xanchor: 'right', yanchor: 'top', font: {{ color: c.text, size: 11 }} }}],
        hovermode: 'closest', margin: {{ l: 55, r: 20, t: 48, b: 36 }},
        legend: {{ orientation: 'h', y: 1.08, x: 1, xanchor: 'right', font: {{ color: c.text, size: 11 }} }}
      }}, PLOTLY_CFG);

      // Chart 2: Invested vs Market Value
      Plotly.newPlot('chartVal', [
        {{
          x: h.value_curve.dates, y: h.value_curve.invested, mode: 'lines', line: {{ color: c.bench, width: 2, shape: 'hv' }},
          name: 'Capitale Investito Totale (€)', hovertemplate: 'Capitale Investito: %{{y:,.2f}} €<extra></extra>'
        }},
        {{
          x: h.value_curve.dates, y: h.value_curve.market_val, mode: 'lines', line: {{ color: c.pac, width: 2.5 }},
          name: 'Controvalore Totale nel Tempo (€)', hovertemplate: 'Controvalore Totale: %{{y:,.2f}} €<extra></extra>'
        }}
      ], {{
        paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: c.plotBg, font: {{ color: c.text }},
        title: {{ text: `2. Evoluzione Valore Totale: Capitale Investito vs Controvalore di Mercato • ${{h.name}}`, font: {{ color: c.text, size: 14 }} }},
        xaxis: {{ title: 'Data', gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        yaxis: {{ title: 'Valore (€)', gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        hovermode: 'x unified', hoverlabel: {{ bgcolor: c.hoverBg, font: {{ color: c.text }} }},
        margin: {{ l: 55, r: 20, t: 48, b: 36 }},
        legend: {{ orientation: 'h', y: 1.08, x: 1, xanchor: 'right', font: {{ color: c.text, size: 11 }} }}
      }}, PLOTLY_CFG);

      // Events table
      document.getElementById('eventsSummary').textContent = `Storico esecuzioni PAC e acquisti (${{h.buy_events.length}} ordini • Commissioni Spot: ${{h.spot_fees.toFixed(2)}} €)`;
      const tb = document.querySelector('#eventsTable tbody');
      tb.innerHTML = '';
      [...h.buy_events].reverse().forEach(ev => {{
        const tr = document.createElement('tr');
        const feeTxt = ev.fee > 0 ? ev.fee.toFixed(2)+' €' : (ev.is_pac ? '0,00 €' : '1,00 €');
        tr.innerHTML = `<td>${{ev.date_fmt}}</td><td>${{ev.is_pac ? 'PAC Ricorrente (0€ Fee)' : 'Acquisto Spot (1€ Fee)'}}</td><td>${{ev.shares.toFixed(4)}}</td><td>${{ev.price.toFixed(2)}} €</td><td>${{ev.amount.toFixed(2)}} €</td><td>${{fmtEur(ev.cum_invested)}}</td><td>${{feeTxt}}</td><td>${{ev.pmc_after.toFixed(2)}} €</td>`;
        tb.appendChild(tr);
      }});
    }}

    function renderTab2() {{
      const c = themeColors();
      const bKey = document.getElementById('benchmarkSelect').value;
      document.getElementById('benchDescBox').innerHTML = BENCH_DESC[bKey] || '';
      const b = DATA.benchmarks[bKey] || {{ dates: [], values: [] }};

      Plotly.newPlot('chartBench', [{{
        x: b.dates, y: b.values, mode: 'lines', name: `Benchmark: ${{bKey}}`, line: {{ color: c.bench, width: 2.2 }}
      }}], {{
        paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: c.plotBg, font: {{ color: c.text }},
        title: {{ text: `Andamento Storico Normalizzato vs ${{bKey}}`, font: {{ color: c.text, size: 14 }} }},
        xaxis: {{ title: 'Data', gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        yaxis: {{ title: 'Rendimento Base 100', gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        hovermode: 'x unified', margin: {{ l: 55, r: 20, t: 48, b: 36 }}
      }}, PLOTLY_CFG);

      renderCumChart();
    }}

    function renderCumChart() {{
      const c = themeColors();
      const mode = document.querySelector('input[name="capMode"]:checked').value;
      const traces = [];
      let title = '';

      if (mode === 'stacked') {{
        Object.entries(DATA.stacked.series).forEach(([name, vals], i) => {{
          traces.push({{
            x: DATA.stacked.dates, y: vals, name, mode: 'lines', stackgroup: 'one',
            line: {{ width: 1.5, color: c.palette[i % c.palette.length] }},
            hovertemplate: '%{{y:,.2f}} €'
          }});
        }});
        title = 'Evoluzione Cumulativa del Capitale per Singolo Asset (Area Impilata - €)';
      }} else if (mode === 'lines') {{
        Object.entries(DATA.stacked.series).forEach(([name, vals], i) => {{
          traces.push({{
            x: DATA.stacked.dates, y: vals, name, mode: 'lines',
            line: {{ width: 2, color: c.palette[i % c.palette.length] }},
            hovertemplate: '%{{y:,.2f}} €'
          }});
        }});
        title = 'Confronto Temporale del Capitale Investito per Singolo Asset (€)';
      }} else {{
        traces.push({{
          x: DATA.buys_total.dates, y: DATA.buys_total.values, name: 'Totale Portafoglio',
          mode: 'lines', fill: 'tozeroy', line: {{ color: c.capLine, width: 2 }}, fillcolor: c.capFill,
          hovertemplate: '%{{y:,.2f}} €'
        }});
        title = 'Evoluzione del Capitale Totale Investito nel Tempo (€)';
      }}

      Plotly.newPlot('chartCum', traces, {{
        paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: c.plotBg, font: {{ color: c.text }},
        title: {{ text: title, font: {{ color: c.text, size: 14 }} }},
        xaxis: {{ title: 'Data', gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        yaxis: {{ title: 'Capitale Investito (€)', gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        hovermode: 'x unified', hoverlabel: {{ bgcolor: c.hoverBg, font: {{ color: c.text }} }},
        margin: {{ l: 55, r: 20, t: 48, b: 36 }}
      }}, PLOTLY_CFG);
    }}

    function renderTab3() {{
      const c = themeColors();
      const byClass = {{}};
      DATA.holdings.forEach(h => {{ byClass[h.asset_class] = (byClass[h.asset_class] || 0) + h.market_value; }});

      Plotly.newPlot('chartPieClass', [{{
        labels: Object.keys(byClass), values: Object.values(byClass), type: 'pie', hole: 0.55,
        textposition: 'inside', textinfo: 'percent+label', marker: {{ colors: c.palette }}
      }}], {{
        paper_bgcolor: 'rgba(0,0,0,0)', font: {{ color: c.text }},
        title: {{ text: 'Esposizione per Asset Class', font: {{ color: c.text, size: 14 }} }},
        margin: {{ l: 16, r: 16, t: 44, b: 16 }}
      }}, PLOTLY_CFG);

      Plotly.newPlot('chartPieInst', [{{
        labels: DATA.holdings.map(h => h.name), values: DATA.holdings.map(h => h.market_value), type: 'pie', hole: 0.55,
        textposition: 'inside', textinfo: 'percent+label', marker: {{ colors: c.palette }}
      }}], {{
        paper_bgcolor: 'rgba(0,0,0,0)', font: {{ color: c.text }},
        title: {{ text: 'Esposizione per Singolo Strumento', font: {{ color: c.text, size: 14 }} }},
        margin: {{ l: 16, r: 16, t: 44, b: 16 }}
      }}, PLOTLY_CFG);

      const tb = document.querySelector('#holdingsTable tbody');
      tb.innerHTML = '';
      DATA.holdings.forEach(h => {{
        const tr = document.createElement('tr');
        const col = h.unrealized_pnl >= 0 ? c.pac : '#f85149';
        tr.innerHTML = `
          <td><b>${{h.name}}</b></td><td><code>${{h.symbol}}</code></td><td>${{h.asset_class}}</td>
          <td>${{h.weight.toFixed(2)}}%</td><td>${{h.shares.toFixed(4)}}</td><td>${{fmtEur(h.pmc)}}</td>
          <td>${{fmtEur(h.live_price)}}</td><td>${{fmtEur(h.total_cost)}}</td><td><b>${{fmtEur(h.market_value)}}</b></td>
          <td>${{fmtEur(h.spot_fees)}}</td><td style="color:${{col}};font-weight:700;">${{fmtSignEur(h.unrealized_pnl)}}</td>
          <td style="color:${{col}};font-weight:700;">${{fmtPct(h.unrealized_pnl_pct)}}</td>
        `;
        tb.appendChild(tr);
      }});
    }}

    function renderTab4() {{
      const c = themeColors();
      Plotly.newPlot('chartPassive', [
        {{ x: DATA.passive.months, y: DATA.passive.interest, name: 'Interessi Trade Republic', type: 'bar', marker: {{ color: c.linePmc }} }},
        {{ x: DATA.passive.months, y: DATA.passive.dividends, name: 'Dividendi', type: 'bar', marker: {{ color: c.pac }} }}
      ], {{
        barmode: 'stack', paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: c.plotBg, font: {{ color: c.text }},
        title: {{ text: 'Entrate da Rendita Passiva per Mese (€)', font: {{ color: c.text, size: 14 }} }},
        xaxis: {{ gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        yaxis: {{ title: 'Importo Netto Accreditato (€)', gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        margin: {{ l: 55, r: 20, t: 48, b: 36 }}
      }}, PLOTLY_CFG);

      const tb = document.querySelector('#passiveTable tbody');
      tb.innerHTML = '';
      DATA.passive.rows.forEach(r => {{
        const tr = document.createElement('tr');
        tr.innerHTML = `<td>${{r.date}}</td><td>${{r.type}}</td><td>${{r.name}}</td><td><b>${{r.amount.toFixed(2)}} €</b></td>`;
        tb.appendChild(tr);
      }});
    }}

    function initTypeChips() {{
      const box = document.getElementById('typeChips');
      box.innerHTML = '';
      DATA.transaction_types.forEach(t => {{
        const btn = document.createElement('button');
        btn.className = 'chip active';
        btn.textContent = t;
        btn.onclick = () => {{
          if (activeTypes.has(t)) {{ activeTypes.delete(t); btn.classList.remove('active'); }}
          else {{ activeTypes.add(t); btn.classList.add('active'); }}
          renderTransactions();
        }};
        box.appendChild(btn);
      }});
    }}

    function getFilteredTx() {{
      const q = (document.getElementById('txSearch').value || '').toLowerCase();
      return DATA.transactions.filter(tx =>
        activeTypes.has(tx.type) &&
        (!q || `${{tx.name}} ${{tx.symbol}} ${{tx.description}} ${{tx.date}}`.toLowerCase().includes(q))
      );
    }}

    function renderTransactions() {{
      const tb = document.querySelector('#txTable tbody');
      tb.innerHTML = '';
      getFilteredTx().forEach(tx => {{
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td>${{tx.date}}</td><td><b>${{tx.type}}</b></td><td>${{tx.name}}</td><td>${{tx.symbol}}</td>
          <td>${{tx.shares !== 0 ? tx.shares.toFixed(4) : '-'}}</td>
          <td>${{tx.price !== 0 ? fmtEur(tx.price) : '-'}}</td>
          <td><b>${{fmtEur(tx.amount)}}</b></td>
          <td>${{tx.fee !== 0 ? fmtEur(tx.fee) : '-'}}</td>
          <td style="max-width:340px;overflow:hidden;text-overflow:ellipsis;">${{tx.description}}</td>
        `;
        tb.appendChild(tr);
      }});
    }}

    function downloadFilteredCsv() {{
      const rows = getFilteredTx();
      const headers = ['Data','Tipo','Strumento','Simbolo/ISIN','Quote','Prezzo','Importo','Commissioni','Descrizione'];
      const lines = [headers.join(',')].concat(rows.map(r =>
        [r.date, r.type, r.name, r.symbol, r.shares, r.price, r.amount, r.fee, r.description]
          .map(v => `"${{String(v).replace(/"/g, '""')}}"`).join(',')
      ));
      const blob = new Blob([lines.join('\\n')], {{ type: 'text/csv;charset=utf-8;' }});
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = 'TradeRepublic_Transazioni_Filtrate.csv';
      a.click();
    }}

    function renderAllCharts() {{
      renderTab1Detail();
      renderTab2();
      renderTab3();
      renderTab4();
    }}

    window.addEventListener('DOMContentLoaded', () => {{
      renderAssetList();
      initTypeChips();
      renderTransactions();
      renderAllCharts();
    }});
  </script>
</body>
</html>
"""


def main():
    data = build_data()
    OUT_JSON.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    OUT_HTML.write_text(render_html(data), encoding='utf-8')
    k = data['kpis']
    print(f"✅ QuantumTrack statico generato! Titoli: {k['total_market_value']} € | Latente: {k['total_latent_pnl']} € ({k['total_latent_pnl_pct']}%) | Realizzato: {k['realized_pnl']} € | TR P&L: {k['tr_pnl']} €")


if __name__ == '__main__':
    main()

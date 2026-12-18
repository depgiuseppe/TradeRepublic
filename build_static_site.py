#!/usr/bin/env python3
"""
build_static_site.py — Genera il sito web statico QuantumTrack (index.html + data.json)
pronto per GitHub Pages a partire da latest_trade_republic_export.csv + quotazioni live yfinance.
Anonimizza automaticamente IBAN e dati personali prima della pubblicazione.
"""

import json
import math
from datetime import datetime
from pathlib import Path
import pandas as pd
import numpy as np
import yfinance as yf

WORKSPACE = Path("/Users/giuseppedepascali/Library/CloudStorage/GoogleDrive-depgiuseppe84@gmail.com/Il mio Drive/AI_CODE/TradeRepublic")
CSV_PATH = WORKSPACE / "latest_trade_republic_export.csv"
OUT_HTML = WORKSPACE / "index.html"
OUT_JSON = WORKSPACE / "portfolio_data.json"

TICKER_MAP = {
    'IE00BMC38736': {'ticker': 'VVSM.DE', 'currency': 'EUR', 'label': 'VanEck Semiconductor UCITS ETF', 'logo': 'https://www.google.com/s2/favicons?domain=vaneck.com&sz=128'},
    'IE00B53SZB19': {'ticker': 'SXRV.DE', 'currency': 'EUR', 'label': 'iShares NASDAQ 100 UCITS ETF', 'logo': 'https://www.google.com/s2/favicons?domain=ishares.com&sz=128'},
    'IE000U9ODG19': {'ticker': '5J50.DE',  'currency': 'EUR', 'label': 'iShares Global Aerospace & Defence', 'logo': 'https://www.google.com/s2/favicons?domain=ishares.com&sz=128'},
    'IE00B4L5Y983': {'ticker': 'EUNL.DE', 'currency': 'EUR', 'label': 'iShares Core MSCI World ETF', 'logo': 'https://www.google.com/s2/favicons?domain=ishares.com&sz=128'},
    'IE00BKM4GZ66': {'ticker': 'IS3N.DE', 'currency': 'EUR', 'label': 'iShares Core MSCI EM IMI ETF', 'logo': 'https://www.google.com/s2/favicons?domain=ishares.com&sz=128'},
    'SOL':          {'ticker': 'SOL-EUR', 'currency': 'EUR', 'label': 'Solana (SOL)', 'logo': 'https://www.google.com/s2/favicons?domain=solana.com&sz=128'},
    'US67066G1040': {'ticker': 'NVDA',    'currency': 'USD', 'label': 'NVIDIA Corp', 'logo': 'https://www.google.com/s2/favicons?domain=nvidia.com&sz=128'},
    'US08975B1098': {'ticker': 'BBAI',    'currency': 'USD', 'label': 'BigBear.ai Holdings', 'logo': 'https://www.google.com/s2/favicons?domain=bigbear.ai&sz=128'},
    'NL0010273215': {'ticker': 'ASML',    'currency': 'USD', 'label': 'ASML Holding NV', 'logo': 'https://www.google.com/s2/favicons?domain=asml.com&sz=128'},
    'DE000FD8FU17': {'ticker': None,      'currency': 'EUR', 'label': 'Best Turbo auf Gold (Scaduto)', 'logo': 'https://www.google.com/s2/favicons?domain=gold.org&sz=128'},
}


def safe_float(val, default=0.0):
    try:
        v = float(val)
        return default if (math.isnan(v) or math.isinf(v)) else v
    except Exception:
        return default


def fetch_live_quotes():
    eur_usd = 1.08
    try:
        p = yf.Ticker("EURUSD=X").fast_info.last_price
        if p and p > 0:
            eur_usd = float(p)
    except Exception:
        pass

    quotes = {}
    for sym_key, info in TICKER_MAP.items():
        tk = info['ticker']
        if not tk:
            quotes[sym_key] = {'price': 0.0, 'change_pct': 0.0}
            continue
        try:
            t = yf.Ticker(tk)
            raw = t.fast_info.last_price
            prev = t.fast_info.previous_close or raw
            chg = ((raw - prev) / prev * 100.0) if (raw and prev and prev > 0) else 0.0
            price_eur = (raw / eur_usd) if (info['currency'] == 'USD' and raw) else raw
            quotes[sym_key] = {
                'price': round(float(price_eur), 4) if price_eur else 0.0,
                'change_pct': round(float(chg), 2),
            }
        except Exception:
            quotes[sym_key] = {'price': 0.0, 'change_pct': 0.0}
    return quotes, round(eur_usd, 4)


def build_portfolio():
    df = pd.read_csv(CSV_PATH)
    df['datetime_dt'] = pd.to_datetime(df['datetime'], errors='coerce')
    df = df.sort_values('datetime_dt').reset_index(drop=True)

    quotes, eur_usd = fetch_live_quotes()

    # Aggregate positions
    holdings = {}
    total_deposits = 0.0
    total_withdrawals = 0.0
    total_interest = 0.0
    total_dividends = 0.0
    total_fees = 0.0
    total_taxes = 0.0
    cash_balance = 0.0

    # Monthly investments for chart
    monthly_invested = {}
    cum_timeline = []
    running_invested = 0.0

    for _, row in df.iterrows():
        t_type = str(row.get('type', '')).upper()
        sym = str(row.get('symbol', '')).strip()
        if sym == 'nan':
            sym = ''
        name = str(row.get('name', '')).strip()
        if name == 'nan':
            name = sym or t_type
        shares = safe_float(row.get('shares', 0.0))
        price = safe_float(row.get('price', 0.0))
        amount = safe_float(row.get('amount', 0.0))
        fee = safe_float(row.get('fee', 0.0))
        tax = safe_float(row.get('tax', 0.0))
        date_str = str(row.get('date', ''))[:10]
        month_str = date_str[:7] if len(date_str) >= 7 else 'Unknown'

        cash_balance += amount + fee + tax
        total_fees += abs(fee)
        total_taxes += abs(tax)

        if t_type in ('CUSTOMER_INPAYMENT', 'TRANSFER_INBOUND'):
            total_deposits += max(0.0, amount)
        elif t_type in ('TRANSFER_OUTBOUND', 'PAYOUT'):
            total_withdrawals += abs(amount)
        elif t_type == 'INTEREST_PAYMENT':
            total_interest += amount
        elif t_type == 'DIVIDEND':
            total_dividends += amount

        if sym and t_type in ('BUY', 'SELL', 'SAVINGS_PLAN'):
            if sym not in holdings:
                meta = TICKER_MAP.get(sym, {})
                holdings[sym] = {
                    'symbol': sym,
                    'name': meta.get('label', name),
                    'ticker': meta.get('ticker', sym),
                    'logo': meta.get('logo', ''),
                    'asset_class': str(row.get('asset_class', 'ASSET')),
                    'shares': 0.0,
                    'cost_basis': 0.0,
                    'realized_pl': 0.0,
                    'buys_count': 0,
                    'last_trade_price': price,
                }
            h = holdings[sym]
            if price > 0:
                h['last_trade_price'] = price

            if t_type in ('BUY', 'SAVINGS_PLAN'):
                cost = abs(amount)
                h['shares'] += shares
                h['cost_basis'] += cost
                h['buys_count'] += 1
                running_invested += cost
                monthly_invested[month_str] = monthly_invested.get(month_str, 0.0) + cost
            elif t_type == 'SELL':
                proceeds = abs(amount)
                if h['shares'] > 0:
                    avg_cost = h['cost_basis'] / h['shares']
                    sold_cost = avg_cost * min(shares, h['shares'])
                    h['realized_pl'] += (proceeds - sold_cost)
                    h['cost_basis'] = max(0.0, h['cost_basis'] - sold_cost)
                    h['shares'] = max(0.0, h['shares'] - shares)
                    running_invested = max(0.0, running_invested - sold_cost)

            cum_timeline.append({'date': date_str, 'invested': round(running_invested, 2)})

    # Build active positions list
    positions = []
    total_market_value = 0.0
    total_cost_basis = 0.0
    total_realized = 0.0

    for sym, h in holdings.items():
        total_realized += h['realized_pl']
        if h['shares'] <= 1e-7:
            continue
        q = quotes.get(sym, {'price': 0.0, 'change_pct': 0.0})
        live_price = q['price'] if q['price'] > 0 else h['last_trade_price']
        mkt_val = h['shares'] * live_price
        avg_buy = h['cost_basis'] / h['shares'] if h['shares'] > 0 else 0.0
        unrealized = mkt_val - h['cost_basis']
        unrealized_pct = (unrealized / h['cost_basis'] * 100.0) if h['cost_basis'] > 0 else 0.0

        total_market_value += mkt_val
        total_cost_basis += h['cost_basis']

        positions.append({
            'symbol': sym,
            'name': h['name'],
            'ticker': h['ticker'] or sym,
            'logo': h['logo'],
            'asset_class': h['asset_class'],
            'shares': round(h['shares'], 6),
            'avg_price': round(avg_buy, 4),
            'live_price': round(live_price, 4),
            'day_change_pct': q['change_pct'],
            'cost_basis': round(h['cost_basis'], 2),
            'market_value': round(mkt_val, 2),
            'unrealized_pl': round(unrealized, 2),
            'unrealized_pct': round(unrealized_pct, 2),
            'buys_count': h['buys_count'],
        })

    positions.sort(key=lambda x: x['market_value'], reverse=True)
    for p in positions:
        p['weight_pct'] = round((p['market_value'] / total_market_value * 100.0), 2) if total_market_value > 0 else 0.0

    total_unrealized = total_market_value - total_cost_basis
    total_unrealized_pct = (total_unrealized / total_cost_basis * 100.0) if total_cost_basis > 0 else 0.0

    # Collapse cumulative invested by date (last value per day)
    daily_invested = {}
    for pt in cum_timeline:
        daily_invested[pt['date']] = pt['invested']
    timeline_dates = sorted(daily_invested.keys())
    timeline_vals = [daily_invested[d] for d in timeline_dates]

    # Recent 60 trading/income operations (sanitized, no personal names or IBANs)
    recent_ops = []
    for _, row in df.tail(60).iloc[::-1].iterrows():
        t_type = str(row.get('type', '')).upper()
        sym = str(row.get('symbol', '')).strip()
        if sym == 'nan':
            sym = ''
        meta = TICKER_MAP.get(sym, {})
        raw_name = str(row.get('name', '')).strip()
        if t_type in ('TRANSFER_INBOUND', 'TRANSFER_OUTBOUND', 'CUSTOMER_INPAYMENT', 'PAYOUT'):
            display_name = 'Deposito / Bonifico' if t_type in ('TRANSFER_INBOUND', 'CUSTOMER_INPAYMENT') else 'Prelievo'
        elif t_type == 'INTEREST_PAYMENT':
            display_name = 'Interessi Liquidità'
        else:
            display_name = meta.get('label', raw_name if raw_name != 'nan' else t_type)

        recent_ops.append({
            'date': str(row.get('date', ''))[:10],
            'type': t_type,
            'asset': display_name,
            'symbol': sym,
            'shares': round(safe_float(row.get('shares', 0.0)), 6),
            'price': round(safe_float(row.get('price', 0.0)), 4),
            'amount': round(safe_float(row.get('amount', 0.0)), 2),
        })

    monthly_sorted = sorted(monthly_invested.items())

    data = {
        'generated_at': datetime.now().strftime('%d/%m/%Y %H:%M'),
        'eur_usd': eur_usd,
        'total_operations': int(len(df)),
        'last_operation_date': str(df['date'].iloc[-1])[:10] if len(df) else '',
        'kpis': {
            'market_value': round(total_market_value, 2),
            'cost_basis': round(total_cost_basis, 2),
            'unrealized_pl': round(total_unrealized, 2),
            'unrealized_pct': round(total_unrealized_pct, 2),
            'realized_pl': round(total_realized, 2),
            'total_deposits': round(total_deposits, 2),
            'cash_balance': round(max(0.0, cash_balance), 2),
            'interest_and_dividends': round(total_interest + total_dividends, 2),
            'fees_and_taxes': round(total_fees + total_taxes, 2),
            'total_net_worth': round(total_market_value + max(0.0, cash_balance), 2),
        },
        'positions': positions,
        'timeline': {'dates': timeline_dates, 'invested': timeline_vals},
        'monthly': {'months': [m for m, _ in monthly_sorted], 'amounts': [round(v, 2) for _, v in monthly_sorted]},
        'recent_ops': recent_ops,
    }
    return data


def render_html(data: dict) -> str:
    data_json = json.dumps(data, ensure_ascii=False)
    k = data['kpis']
    pl_sign = '+' if k['unrealized_pl'] >= 0 else ''
    pl_class = 'pos' if k['unrealized_pl'] >= 0 else 'neg'

    return f"""<!DOCTYPE html>
<html lang="it">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>QuantumTrack • Trade Republic Portfolio Tracker</title>
  <script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
  <style>
    :root {{
      --bg: #070b14;
      --panel: #0f172a;
      --card: #162033;
      --border: #24324a;
      --accent: #38bdf8;
      --accent2: #818cf8;
      --green: #10b981;
      --red: #f43f5e;
      --text: #f1f5f9;
      --muted: #94a3b8;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Segoe UI", Roboto, sans-serif;
      background: radial-gradient(circle at top right, #111c36 0%, var(--bg) 55%);
      color: var(--text);
      min-height: 100vh;
      padding: 20px;
    }}
    .container {{ max-width: 1380px; margin: 0 auto; }}
    header {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      padding: 18px 22px;
      background: rgba(15, 23, 42, 0.85);
      border: 1px solid var(--border);
      border-radius: 16px;
      backdrop-filter: blur(12px);
      margin-bottom: 20px;
    }}
    .brand {{ display: flex; align-items: center; gap: 12px; }}
    .brand h1 {{ font-size: 21px; font-weight: 800; letter-spacing: 0.3px; }}
    .brand span {{
      font-size: 11px;
      background: rgba(56, 189, 248, 0.15);
      color: var(--accent);
      border: 1px solid rgba(56, 189, 248, 0.35);
      padding: 3px 10px;
      border-radius: 999px;
      font-weight: 600;
    }}
    .meta {{ font-size: 12px; color: var(--muted); text-align: right; }}
    .meta strong {{ color: var(--text); }}

    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 14px;
      margin-bottom: 20px;
    }}
    .kpi-card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 16px 18px;
      display: flex;
      flex-direction: column;
      gap: 6px;
    }}
    .kpi-label {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.8px; color: var(--muted); font-weight: 600; }}
    .kpi-val {{ font-size: 24px; font-weight: 800; font-variant-numeric: tabular-nums; }}
    .kpi-sub {{ font-size: 12px; color: var(--muted); }}
    .pos {{ color: var(--green); }}
    .neg {{ color: var(--red); }}

    .charts-grid {{
      display: grid;
      grid-template-columns: 1.5fr 1fr;
      gap: 16px;
      margin-bottom: 20px;
    }}
    @media (max-width: 960px) {{
      .charts-grid {{ grid-template-columns: 1fr; }}
    }}
    .panel {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 18px;
      margin-bottom: 20px;
    }}
    .panel h2 {{
      font-size: 14px;
      text-transform: uppercase;
      letter-spacing: 0.7px;
      color: var(--accent);
      margin-bottom: 14px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }}
    .table-wrap {{ overflow-x: auto; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
    th {{
      text-align: left;
      padding: 10px 12px;
      color: var(--muted);
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 0.5px;
      border-bottom: 1px solid var(--border);
    }}
    td {{
      padding: 11px 12px;
      border-bottom: 1px solid rgba(36, 50, 74, 0.6);
      font-variant-numeric: tabular-nums;
      white-space: nowrap;
    }}
    tr:hover td {{ background: rgba(56, 189, 248, 0.05); }}
    .asset-cell {{ display: flex; align-items: center; gap: 10px; font-weight: 600; }}
    .asset-cell img {{ width: 22px; height: 22px; border-radius: 6px; background: #fff; padding: 2px; }}
    .pill {{
      display: inline-block;
      padding: 2px 8px;
      border-radius: 6px;
      font-size: 11px;
      font-weight: 700;
    }}
    .pill-buy {{ background: rgba(16, 185, 129, 0.16); color: var(--green); }}
    .pill-sell {{ background: rgba(244, 63, 94, 0.16); color: var(--red); }}
    .pill-other {{ background: rgba(148, 163, 184, 0.16); color: #cbd5e1; }}
    .filter-bar {{ display: flex; gap: 10px; margin-bottom: 12px; flex-wrap: wrap; }}
    .filter-bar input {{
      background: #0b1120;
      border: 1px solid var(--border);
      color: var(--text);
      padding: 8px 12px;
      border-radius: 8px;
      font-size: 13px;
      min-width: 240px;
      outline: none;
    }}
    .filter-bar input:focus {{ border-color: var(--accent); }}
    footer {{ text-align: center; color: var(--muted); font-size: 12px; padding: 14px 0 24px; }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div class="brand">
        <span style="font-size:24px;background:none;border:none;padding:0;">📈</span>
        <div>
          <h1>QuantumTrack • Trade Republic</h1>
        </div>
        <span>GitHub Pages Live</span>
      </div>
      <div class="meta">
        Aggiornato al <strong>{data['generated_at']}</strong> · Ultima operazione: <strong>{data['last_operation_date']}</strong><br/>
        Totale operazioni: <strong>{data['total_operations']}</strong> · Cambio EUR/USD: <strong>{data['eur_usd']}</strong>
      </div>
    </header>

    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">Valore Portafoglio (Titoli)</div>
        <div class="kpi-val">{k['market_value']:,.2f} €</div>
        <div class="kpi-sub">Costo medio totale: {k['cost_basis']:,.2f} €</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Profitto / Perdita Latente</div>
        <div class="kpi-val {pl_class}">{pl_sign}{k['unrealized_pl']:,.2f} €</div>
        <div class="kpi-sub {pl_class}">{pl_sign}{k['unrealized_pct']:.2f}% sul capitale investito</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Patrimonio Totale (Titoli + Cash)</div>
        <div class="kpi-val">{k['total_net_worth']:,.2f} €</div>
        <div class="kpi-sub">Liquidità stimata: {k['cash_balance']:,.2f} €</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Depositi Netti / Interessi</div>
        <div class="kpi-val">{k['total_deposits']:,.2f} €</div>
        <div class="kpi-sub">Interessi/Div: +{k['interest_and_dividends']:.2f} € · Fee: {k['fees_and_taxes']:.2f} €</div>
      </div>
    </div>

    <div class="charts-grid">
      <div class="panel" style="margin-bottom:0;">
        <h2><span>📊 Capitale Investito Cumulativo (PAC & Acquisti)</span></h2>
        <div id="chartTimeline" style="height:320px;"></div>
      </div>
      <div class="panel" style="margin-bottom:0;">
        <h2><span>🍩 Allocazione Portafoglio</span></h2>
        <div id="chartAlloc" style="height:320px;"></div>
      </div>
    </div>

    <div class="charts-grid" style="margin-top:20px;">
      <div class="panel" style="margin-bottom:0;">
        <h2><span>📅 Acquisti Mensili (€)</span></h2>
        <div id="chartMonthly" style="height:290px;"></div>
      </div>
      <div class="panel" style="margin-bottom:0;">
        <h2><span>🎯 Rendimento % per Asset</span></h2>
        <div id="chartPerf" style="height:290px;"></div>
      </div>
    </div>

    <div class="panel" style="margin-top:20px;">
      <h2><span>💼 Posizioni Attive in Portafoglio</span><span style="font-size:11px;color:var(--muted);">Prezzi in EUR via Yahoo Finance</span></h2>
      <div class="table-wrap">
        <table id="positionsTable">
          <thead>
            <tr>
              <th>Asset</th>
              <th>Ticker</th>
              <th>Quote</th>
              <th>PMC (€)</th>
              <th>Prezzo Live (€)</th>
              <th>Oggi</th>
              <th>Investito (€)</th>
              <th>Valore (€)</th>
              <th>P/L (€)</th>
              <th>P/L (%)</th>
              <th>Peso</th>
            </tr>
          </thead>
          <tbody></tbody>
        </table>
      </div>
    </div>

    <div class="panel">
      <h2><span>🧾 Ultime 60 Operazioni</span></h2>
      <div class="filter-bar">
        <input type="text" id="opSearch" placeholder="🔍 Filtra per titolo, data o tipo (es. NVIDIA, BUY, 2026-12)..." oninput="renderOps()" />
      </div>
      <div class="table-wrap">
        <table id="opsTable">
          <thead>
            <tr>
              <th>Data</th>
              <th>Tipo</th>
              <th>Asset / Descrizione</th>
              <th>Quote</th>
              <th>Prezzo (€)</th>
              <th>Importo (€)</th>
            </tr>
          </thead>
          <tbody></tbody>
        </table>
      </div>
    </div>

    <footer>QuantumTrack • Generato automaticamente dal tuo export Trade Republic · Dati personali e IBAN rimossi per la pubblicazione pubblica.</footer>
  </div>

  <script>
    const DATA = {data_json};

    const fmtEur = (n) => Number(n).toLocaleString('it-IT', {{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}) + ' €';
    const fmtPct = (n) => (n >= 0 ? '+' : '') + Number(n).toFixed(2) + '%';

    // 1. Positions Table
    const posTbody = document.querySelector('#positionsTable tbody');
    DATA.positions.forEach(p => {{
      const plCls = p.unrealized_pl >= 0 ? 'pos' : 'neg';
      const dayCls = p.day_change_pct >= 0 ? 'pos' : 'neg';
      const tr = document.createElement('tr');
      tr.innerHTML = `
        <td><div class="asset-cell">${{p.logo ? `<img src="${{p.logo}}" alt="">` : ''}}<span>${{p.name}}</span></div></td>
        <td style="color:var(--muted);font-family:monospace;">${{p.ticker}}</td>
        <td>${{p.shares.toFixed(4)}}</td>
        <td>${{fmtEur(p.avg_price)}}</td>
        <td><b>${{fmtEur(p.live_price)}}</b></td>
        <td class="${{dayCls}}">${{fmtPct(p.day_change_pct)}}</td>
        <td>${{fmtEur(p.cost_basis)}}</td>
        <td><b>${{fmtEur(p.market_value)}}</b></td>
        <td class="${{plCls}}"><b>${{(p.unrealized_pl>=0?'+':'') + fmtEur(p.unrealized_pl)}}</b></td>
        <td class="${{plCls}}"><b>${{fmtPct(p.unrealized_pct)}}</b></td>
        <td>${{p.weight_pct.toFixed(1)}}%</td>
      `;
      posTbody.appendChild(tr);
    }});

    // 2. Recent Ops Table
    function renderOps() {{
      const q = (document.getElementById('opSearch').value || '').toLowerCase();
      const tbody = document.querySelector('#opsTable tbody');
      tbody.innerHTML = '';
      DATA.recent_ops
        .filter(op => !q || `${{op.date}} ${{op.type}} ${{op.asset}} ${{op.symbol}}`.toLowerCase().includes(q))
        .forEach(op => {{
          const pillCls = op.type === 'BUY' ? 'pill-buy' : (op.type === 'SELL' ? 'pill-sell' : 'pill-other');
          const tr = document.createElement('tr');
          tr.innerHTML = `
            <td style="font-family:monospace;color:var(--muted);">${{op.date}}</td>
            <td><span class="pill ${{pillCls}}">${{op.type}}</span></td>
            <td><b>${{op.asset}}</b></td>
            <td>${{op.shares > 0 ? op.shares.toFixed(4) : '—'}}</td>
            <td>${{op.price > 0 ? fmtEur(op.price) : '—'}}</td>
            <td style="font-weight:700;">${{fmtEur(Math.abs(op.amount))}}</td>
          `;
          tbody.appendChild(tr);
        }});
    }}
    renderOps();

    // 3. Plotly Charts
    const darkLayout = {{
      paper_bgcolor: 'rgba(0,0,0,0)',
      plot_bgcolor: 'rgba(0,0,0,0)',
      font: {{ color: '#cbd5e1', family: '-apple-system, sans-serif', size: 11 }},
      margin: {{ t: 10, r: 16, b: 36, l: 50 }},
      xaxis: {{ gridcolor: 'rgba(36,50,74,0.5)' }},
      yaxis: {{ gridcolor: 'rgba(36,50,74,0.5)' }}
    }};

    Plotly.newPlot('chartTimeline', [{{
      x: DATA.timeline.dates,
      y: DATA.timeline.invested,
      type: 'scatter',
      mode: 'lines',
      fill: 'tozeroy',
      line: {{ color: '#38bdf8', width: 2.5 }},
      fillcolor: 'rgba(56,189,248,0.14)',
      name: 'Investito (€)'
    }}], darkLayout, {{ responsive: true, displayModeBar: false }});

    Plotly.newPlot('chartAlloc', [{{
      labels: DATA.positions.map(p => p.name.length > 22 ? p.name.slice(0,22)+'…' : p.name),
      values: DATA.positions.map(p => p.market_value),
      type: 'pie',
      hole: 0.52,
      textinfo: 'percent',
      marker: {{ colors: ['#38bdf8','#818cf8','#10b981','#f59e0b','#f43f5e','#22d3ee','#a78bfa','#fb7185','#34d399'] }}
    }}], {{
      paper_bgcolor: 'rgba(0,0,0,0)',
      font: {{ color: '#cbd5e1', size: 11 }},
      margin: {{ t: 10, r: 10, b: 10, l: 10 }},
      legend: {{ orientation: 'v', font: {{ size: 10 }} }}
    }}, {{ responsive: true, displayModeBar: false }});

    Plotly.newPlot('chartMonthly', [{{
      x: DATA.monthly.months,
      y: DATA.monthly.amounts,
      type: 'bar',
      marker: {{ color: '#818cf8' }}
    }}], darkLayout, {{ responsive: true, displayModeBar: false }});

    const sortedPerf = [...DATA.positions].sort((a, b) => a.unrealized_pct - b.unrealized_pct);
    Plotly.newPlot('chartPerf', [{{
      y: sortedPerf.map(p => p.ticker),
      x: sortedPerf.map(p => p.unrealized_pct),
      type: 'bar',
      orientation: 'h',
      marker: {{ color: sortedPerf.map(p => p.unrealized_pct >= 0 ? '#10b981' : '#f43f5e') }}
    }}], {{
      ...darkLayout,
      margin: {{ t: 10, r: 20, b: 36, l: 70 }}
    }}, {{ responsive: true, displayModeBar: false }});
  </script>
</body>
</html>
"""


def main():
    data = build_portfolio()
    OUT_JSON.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    OUT_HTML.write_text(render_html(data), encoding='utf-8')
    print(f"✅ Generati {OUT_HTML.name} e {OUT_JSON.name} | Valore: {data['kpis']['market_value']} € | P/L: {data['kpis']['unrealized_pl']} € ({data['kpis']['unrealized_pct']}%)")


if __name__ == '__main__':
    main()

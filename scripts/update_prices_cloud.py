#!/usr/bin/env python3
"""
scripts/update_prices_cloud.py — Aggiornamento automatico quotidiano (Cloud / GitHub Actions)
delle quotazioni di mercato e dei benchmark (MSCI World, S&P 500, NASDAQ-100, SMH)
usando esclusivamente endpoint pubblici gratuiti Yahoo Finance (nessuna API key a pagamento),
con retry automatici e fallback sicuro all'ultimo prezzo noto in caso di errore di un ticker.

Al termine rigenera `portfolio_data.json`, `index.html` e gli asset PWA tramite `build_static_site.py`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from analytics import (
    compute_fiscal_summary,
    compute_portfolio_benchmark_series,
    safe_float,
)

PORTFOLIO_JSON = ROOT_DIR / "portfolio_data.json"
BUILD_SCRIPT = ROOT_DIR / "build_static_site.py"

USER_AGENTS = [
    "Mozilla/5.0",
    "curl/8.4.0",
    "Mozilla/5.0 (X11; Linux x86_64)",
]

TICKER_MAP = {
    "IE00BMC38736": {"tickers": ["VVSM.DE", "SMH.MI"], "currency": "EUR", "label": "VanEck Semiconductor UCITS ETF"},
    "IE00B53SZB19": {"tickers": ["SXRV.DE", "CSNDX.MI"], "currency": "EUR", "label": "iShares NASDAQ 100 UCITS ETF"},
    "IE000U9ODG19": {"tickers": ["5J50.DE", "DFND.MI", "DFND.PA"], "currency": "EUR", "label": "iShares Global Aerospace & Defence"},
    "IE00B4L5Y983": {"tickers": ["EUNL.DE", "SWDA.MI"], "currency": "EUR", "label": "iShares Core MSCI World ETF"},
    "IE00BKM4GZ66": {"tickers": ["IS3N.DE", "EIMI.MI"], "currency": "EUR", "label": "iShares Core MSCI EM IMI ETF"},
    "SOL":          {"tickers": ["SOL-EUR"], "currency": "EUR", "label": "Solana (SOL)"},
    "US67066G1040": {"tickers": ["NVDA"], "currency": "USD", "label": "NVIDIA Corp"},
    "US08975B1098": {"tickers": ["BBAI"], "currency": "USD", "label": "BigBear.ai Holdings"},
    "NL0010273215": {"tickers": ["ASML.AS", "ASML"], "currency": "AUTO", "label": "ASML Holding NV"},
    "LU0290358497": {"tickers": ["XEON.DE", "XEON.MI"], "currency": "EUR", "label": "Xtrackers II EUR Overnight Rate Swap"},
    "DE000FD8FU17": {"tickers": [], "currency": "EUR", "label": "Best Turbo auf Gold (Scaduto)"},
}

BENCHMARK_CANDIDATES = {
    "MSCI World (URTH)": ["URTH", "SWDA.MI", "EUNL.DE"],
    "S&P 500 (^GSPC)": ["^GSPC", "CSSPX.MI", "SPY"],
    "NASDAQ-100 (^NDX)": ["^NDX", "QQQ", "SXRV.DE"],
    "Semiconductor Sector (SMH)": ["SMH", "VVSM.DE"],
}


def fetch_yahoo_chart(
    ticker: str,
    range_str: str = "1y",
    interval: str = "1d",
    retries: int = 3,
    timeout: int = 12,
) -> Optional[dict]:
    """
    Scarica dati OHLCV e metadata live dall'endpoint pubblico gratuito Yahoo Finance v8.
    Restituisce un dizionario normalizzato oppure None in caso di errore dopo tutti i tentativi.
    """
    encoded = urllib.parse.quote(ticker, safe="")
    hosts = ["query1.finance.yahoo.com", "query2.finance.yahoo.com"]

    for attempt in range(retries):
        host = hosts[attempt % len(hosts)]
        url = (
            f"https://{host}/v8/finance/chart/{encoded}"
            f"?range={range_str}&interval={interval}&includePrePost=false"
        )
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENTS[attempt % len(USER_AGENTS)],
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status != 200:
                    raise urllib.error.HTTPError(url, resp.status, "Non-200", resp.headers, None)
                payload = json.loads(resp.read().decode("utf-8"))
            results = (payload.get("chart") or {}).get("result") or []
            if not results:
                raise ValueError(f"Nessun risultato Yahoo per {ticker}")
            res = results[0]
            meta = res.get("meta") or {}
            timestamps = res.get("timestamp") or []
            quote_arr = ((res.get("indicators") or {}).get("quote") or [{}])[0]
            raw_closes = quote_arr.get("close") or []

            dates: List[str] = []
            closes: List[float] = []
            seen_dates = {}
            for ts, cl in zip(timestamps, raw_closes):
                if ts is None or cl is None:
                    continue
                val = safe_float(cl, -1.0)
                if val <= 0:
                    continue
                d_str = datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")
                seen_dates[d_str] = val

            for d_str in sorted(seen_dates.keys()):
                dates.append(d_str)
                closes.append(seen_dates[d_str])

            live_price = safe_float(meta.get("regularMarketPrice"), 0.0)
            if live_price <= 0 and closes:
                live_price = closes[-1]

            prev_close = safe_float(meta.get("previousClose"), 0.0)
            if prev_close <= 0:
                prev_close = safe_float(meta.get("chartPreviousClose"), 0.0)
            if prev_close <= 0 and len(closes) >= 2:
                prev_close = closes[-2]
            if prev_close <= 0:
                prev_close = live_price

            change_pct = ((live_price - prev_close) / prev_close * 100.0) if prev_close > 0 else 0.0
            currency = str(meta.get("currency") or "EUR").upper()

            if live_price <= 0 and not closes:
                raise ValueError(f"Prezzi vuoti per {ticker}")

            return {
                "ticker": ticker,
                "currency": currency,
                "price": live_price,
                "prev_close": prev_close,
                "change_pct": change_pct,
                "dates": dates,
                "closes": closes,
            }
        except Exception:
            if attempt < retries - 1:
                time.sleep(0.8 * (attempt + 1))
            continue
    return None


def fetch_eur_usd(fallback: float = 1.08) -> float:
    res = fetch_yahoo_chart("EURUSD=X", range_str="5d", interval="1d", retries=3)
    if res and res["price"] > 0.5:
        return round(float(res["price"]), 4)
    return round(float(fallback if fallback > 0.5 else 1.08), 4)


def fetch_quotes_and_benchmarks_free(
    active_symbols: List[str],
    start_date: str,
    prev_quotes: Optional[Dict[str, dict]] = None,
    prev_histories: Optional[Dict[str, dict]] = None,
    prev_benchmarks: Optional[Dict[str, dict]] = None,
    prev_eur_usd: float = 1.08,
) -> Tuple[dict, dict, dict, float, dict]:
    """
    Scarica quotazioni, storici 1Y e benchmark via Yahoo Finance pubblico gratuito.
    Mantiene fallback sicuro agli ultimi valori noti se un singolo ticker non risponde.
    """
    prev_quotes = prev_quotes or {}
    prev_histories = prev_histories or {}
    prev_benchmarks = prev_benchmarks or {}

    eur_usd = fetch_eur_usd(fallback=prev_eur_usd)
    quotes: Dict[str, dict] = {}
    histories: Dict[str, dict] = {}
    status_report = {"updated": [], "fallback": [], "benchmarks_updated": [], "benchmarks_fallback": []}

    for sym in active_symbols:
        info = TICKER_MAP.get(sym)
        # Se il simbolo non è mappato proviamo direttamente il simbolo stesso
        candidates = info["tickers"] if info else [sym]
        expected_ccy = info["currency"] if info else "AUTO"

        fetched = None
        for cand in candidates:
            fetched = fetch_yahoo_chart(cand, range_str="1y", interval="1d", retries=3)
            time.sleep(0.15)
            if fetched and fetched["price"] > 0:
                break

        if fetched and fetched["price"] > 0:
            actual_ccy = fetched["currency"]
            need_fx = (expected_ccy == "USD") or (expected_ccy == "AUTO" and actual_ccy == "USD")
            fx = eur_usd if need_fx else 1.0
            live_eur = fetched["price"] / fx
            closes_eur = [round(v / fx, 4) for v in fetched["closes"]]
            quotes[sym] = {
                "price": round(live_eur, 4),
                "change_pct": round(float(fetched["change_pct"]), 2),
                "ticker_used": fetched["ticker"],
            }
            histories[sym] = {
                "dates": fetched["dates"],
                "closes": closes_eur,
            }
            status_report["updated"].append(f"{sym} ({fetched['ticker']}: {live_eur:.2f} €)")
        else:
            # Graceful fallback to last known price & history
            pq = prev_quotes.get(sym) or {}
            ph = prev_histories.get(sym) or {"dates": [], "closes": []}
            quotes[sym] = {
                "price": round(safe_float(pq.get("price"), 0.0), 4),
                "change_pct": round(safe_float(pq.get("change_pct"), 0.0), 2),
                "ticker_used": pq.get("ticker_used", "fallback"),
            }
            histories[sym] = ph
            status_report["fallback"].append(sym)

    # Benchmarks (MSCI World, S&P 500, NASDAQ-100, SMH)
    benchmarks: Dict[str, dict] = {}
    # Calcola range sufficiente rispetto a start_date (1y o 2y)
    bench_range = "2y"
    try:
        sd = datetime.strptime(start_date[:10], "%Y-%m-%d")
        days_span = (datetime.now() - sd).days
        if days_span <= 340:
            bench_range = "1y"
        elif days_span <= 700:
            bench_range = "2y"
        else:
            bench_range = "5y"
    except Exception:
        bench_range = "2y"

    for label, cands in BENCHMARK_CANDIDATES.items():
        bfetched = None
        for cand in cands:
            bfetched = fetch_yahoo_chart(cand, range_str=bench_range, interval="1d", retries=3)
            time.sleep(0.15)
            if bfetched and bfetched["dates"] and bfetched["closes"]:
                break
        if bfetched and bfetched["dates"]:
            # Filtra da start_date se disponibile
            f_dates, f_closes = [], []
            for d, cl in zip(bfetched["dates"], bfetched["closes"]):
                if not start_date or d >= start_date[:10]:
                    f_dates.append(d)
                    f_closes.append(cl)
            if not f_dates:
                f_dates, f_closes = bfetched["dates"], bfetched["closes"]
            base = f_closes[0]
            norm_vals = [round((v / base) * 100.0, 2) for v in f_closes] if base > 0 else []
            benchmarks[label] = {
                "dates": f_dates,
                "values": norm_vals,
                "return_pct": round(norm_vals[-1] - 100.0, 2) if norm_vals else 0.0,
                "ticker_used": bfetched["ticker"],
            }
            status_report["benchmarks_updated"].append(f"{label} ({bfetched['ticker']})")
        else:
            pb = prev_benchmarks.get(label) or {"dates": [], "values": [], "return_pct": 0.0}
            benchmarks[label] = pb
            status_report["benchmarks_fallback"].append(label)

    return quotes, histories, benchmarks, eur_usd, status_report


def rebuild_value_curve(ev_list: List[dict], hist: dict, total_cost: float, market_val: float) -> dict:
    ci_dates, ci_vals, mv_vals = [], [], []
    if hist.get("dates") and ev_list:
        first_buy_day = str(ev_list[0]["date_iso"])[:10]
        ev_daily = {}
        for ev in ev_list:
            ev_daily[str(ev["date_iso"])[:10]] = (
                safe_float(ev["cum_shares"]),
                safe_float(ev["cum_invested"]),
            )
        ev_days_sorted = sorted(ev_daily.keys())
        cur_sh, cur_inv = 0.0, 0.0
        e_idx = 0
        for d_str, close_p in zip(hist["dates"], hist["closes"]):
            if d_str < first_buy_day:
                continue
            while e_idx < len(ev_days_sorted) and ev_days_sorted[e_idx] <= d_str:
                cur_sh, cur_inv = ev_daily[ev_days_sorted[e_idx]]
                e_idx += 1
            if cur_sh > 0:
                ci_dates.append(d_str)
                ci_vals.append(round(cur_inv, 2))
                mv_vals.append(round(cur_sh * close_p, 2))
        today_str = datetime.now().strftime("%Y-%m-%d")
        if not ci_dates or ci_dates[-1] < today_str:
            ci_dates.append(today_str)
            ci_vals.append(round(total_cost, 2))
            mv_vals.append(round(market_val, 2))
    else:
        for ev in ev_list:
            ci_dates.append(ev["date_iso"])
            ci_vals.append(ev["cum_invested"])
            mv_vals.append(round(safe_float(ev["cum_shares"]) * safe_float(ev["price"]), 2))
    return {"dates": ci_dates, "invested": ci_vals, "market_val": mv_vals}


def refresh_portfolio_json(json_path: Path = PORTFOLIO_JSON, dry_run: bool = False) -> dict:
    if not json_path.exists():
        raise FileNotFoundError(f"File non trovato: {json_path}")

    data = json.loads(json_path.read_text(encoding="utf-8"))
    holdings = data.get("holdings") or []
    active_syms = [h["symbol"] for h in holdings]

    prev_quotes = {
        h["symbol"]: {"price": h.get("live_price", 0.0), "change_pct": h.get("change_24h", 0.0)}
        for h in holdings
    }
    prev_histories = {h["symbol"]: h.get("history") or {"dates": [], "closes": []} for h in holdings}
    prev_benchmarks = data.get("benchmarks") or {}
    prev_eur_usd = safe_float(data.get("eur_usd"), 1.08)

    # Determina data di inizio portafoglio
    buy_dates = [
        str(ev["date_iso"])[:10]
        for h in holdings
        for ev in (h.get("buy_events") or [])
        if ev.get("date_iso")
    ]
    start_date = min(buy_dates) if buy_dates else "2026-01-01"

    quotes, histories, benchmarks, eur_usd, report = fetch_quotes_and_benchmarks_free(
        active_symbols=active_syms,
        start_date=start_date,
        prev_quotes=prev_quotes,
        prev_histories=prev_histories,
        prev_benchmarks=prev_benchmarks,
        prev_eur_usd=prev_eur_usd,
    )

    total_market_value = 0.0
    total_invested_capital = 0.0

    for h in holdings:
        sym = h["symbol"]
        shares = safe_float(h.get("shares"))
        total_cost = safe_float(h.get("total_cost"))
        pmc = (total_cost / shares) if shares > 0 else safe_float(h.get("pmc"))
        total_invested_capital += total_cost

        q = quotes.get(sym, {})
        live_price = safe_float(q.get("price"), 0.0)
        if live_price <= 0:
            live_price = safe_float(h.get("live_price"), pmc)

        market_val = shares * live_price
        total_market_value += market_val
        unrealized_pnl = market_val - total_cost
        unrealized_pnl_pct = (unrealized_pnl / total_cost * 100.0) if total_cost > 0 else 0.0

        hist = histories.get(sym) or h.get("history") or {"dates": [], "closes": []}
        ev_list = h.get("buy_events") or []

        h["live_price"] = round(live_price, 4)
        h["change_24h"] = round(safe_float(q.get("change_pct"), 0.0), 2)
        h["market_value"] = round(market_val, 2)
        h["unrealized_pnl"] = round(unrealized_pnl, 2)
        h["unrealized_pnl_pct"] = round(unrealized_pnl_pct, 2)
        h["history"] = hist
        h["value_curve"] = rebuild_value_curve(ev_list, hist, total_cost, market_val)

    holdings.sort(key=lambda x: x["market_value"], reverse=True)
    for h in holdings:
        h["weight"] = (
            round(h["market_value"] / total_market_value * 100.0, 2)
            if total_market_value > 0
            else 0.0
        )

    k = data.get("kpis") or {}
    realized_pnl = safe_float(k.get("realized_pnl"))
    total_dividends = safe_float(k.get("total_dividends"))
    total_interest = safe_float(k.get("total_interest"))
    total_fees = safe_float(k.get("total_fees"))
    total_taxes = safe_float(k.get("total_taxes"), 0.0)

    # Se total_taxes non era salvato nel vecchio JSON, ricaviamolo dal delta precedente o da fiscal
    if "total_taxes" not in k:
        prev_fiscal = data.get("fiscal") or {}
        if prev_fiscal:
            total_taxes = safe_float(prev_fiscal.get("total_passive_tax")) + safe_float(
                prev_fiscal.get("stamp_duty_paid")
            )
        else:
            # Ricava da net_cash_profit = tr_pnl + div + int - fees - taxes
            old_tr = safe_float(k.get("tr_pnl"))
            old_net = safe_float(k.get("net_cash_profit"))
            inferred = old_tr + total_dividends + total_interest - total_fees - old_net
            total_taxes = max(0.0, round(inferred, 2))

    total_latent_pnl = total_market_value - total_invested_capital
    total_latent_pnl_pct = (
        (total_latent_pnl / total_invested_capital * 100.0)
        if total_invested_capital > 0
        else 0.0
    )
    tr_pnl = total_latent_pnl + realized_pnl
    net_cash_profit = tr_pnl + total_dividends + total_interest - total_fees - total_taxes

    k["total_market_value"] = round(total_market_value, 2)
    k["total_invested_capital"] = round(total_invested_capital, 2)
    k["total_latent_pnl"] = round(total_latent_pnl, 2)
    k["total_latent_pnl_pct"] = round(total_latent_pnl_pct, 2)
    k["tr_pnl"] = round(tr_pnl, 2)
    k["net_cash_profit"] = round(net_cash_profit, 2)
    k["total_taxes"] = round(total_taxes, 2)

    # Ricostruisci serie normalizzata portafoglio vs benchmark
    portfolio_perf, aligned_benchmarks = compute_portfolio_benchmark_series(holdings, benchmarks)

    # Ricalcola riepilogo fiscale mantenendo closed_events e passive_events esistenti
    existing_fiscal = data.get("fiscal") or {}
    closed_events = data.get("closed_events") or existing_fiscal.get("closed_operations") or []
    passive_events = data.get("passive_events") or []
    stamp_duty = safe_float(existing_fiscal.get("stamp_duty_paid"), 0.0)
    fiscal = compute_fiscal_summary(
        holdings=holdings,
        closed_events=closed_events,
        passive_events=passive_events,
        stamp_duty_paid=stamp_duty,
    )

    data["holdings"] = holdings
    data["kpis"] = k
    data["eur_usd"] = eur_usd
    data["benchmarks"] = aligned_benchmarks
    data["portfolio_perf"] = portfolio_perf
    data["fiscal"] = fiscal
    data["generated_at"] = datetime.now().strftime("%d/%m/%Y %H:%M")
    data["generated_at_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    data["price_source"] = "Yahoo Finance Cloud Auto-Update"
    data["update_report"] = report

    if not dry_run:
        json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    return data


def main() -> int:
    parser = argparse.ArgumentParser(description="Aggiorna quotazioni di mercato e rigenera QuantumTrack.")
    parser.add_argument("--dry-run", action="store_true", help="Scarica i prezzi ma non sovrascrive i file.")
    parser.add_argument("--skip-build", action="store_true", help="Aggiorna solo portfolio_data.json senza eseguire build_static_site.py.")
    args = parser.parse_args()

    print("🔄 Avvio aggiornamento quotazioni Cloud (Yahoo Finance Public API)...")
    data = refresh_portfolio_json(PORTFOLIO_JSON, dry_run=args.dry_run)
    rep = data.get("update_report") or {}
    k = data["kpis"]
    print(f"💱 EUR/USD: {data['eur_usd']}")
    print(f"✅ Titoli aggiornati ({len(rep.get('updated', []))}): {', '.join(rep.get('updated', [])) or 'nessuno'}")
    if rep.get("fallback"):
        print(f"⚠️ Fallback ultimo prezzo noto ({len(rep['fallback'])}): {', '.join(rep['fallback'])}")
    print(f"🌐 Benchmark aggiornati ({len(rep.get('benchmarks_updated', []))}): {', '.join(rep.get('benchmarks_updated', [])) or 'nessuno'}")
    print(
        f"📊 Portafoglio: {k['total_market_value']:.2f} € | Latente: {k['total_latent_pnl']:+.2f} € "
        f"({k['total_latent_pnl_pct']:+.2f}%) | TWR: {data['portfolio_perf']['total_twr_pct']:+.2f}%"
    )

    if not args.dry_run and not args.skip_build and BUILD_SCRIPT.exists():
        print("🏗️  Rigenerazione index.html e asset PWA tramite build_static_site.py --from-json...")
        subprocess.run([sys.executable, str(BUILD_SCRIPT), "--from-json"], check=True)

    print("✅ Aggiornamento Cloud completato!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

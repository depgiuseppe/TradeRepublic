#!/usr/bin/env python3
"""
tests/test_traderepublic_analytics.py — Test suite di verifica per QuantumTrack:
  - Classificazione fiscale italiana (12.5% White-List vs 26% Ordinaria + override utente)
  - Calcolo P&L lordo/netto fiscale, Zainetto Fiscale e Calendario Dividendi Netti
  - Algoritmo Ribilanciamento Smart buy-only (senza vendite, somma esatta al centesimo)
  - Serie storica normalizzata TWR Base 100 & allineamento benchmark
  - Verifica end-to-end dell'output HTML/PWA e sintassi JS (node --check)
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from analytics import (
    classify_italian_tax,
    compute_fiscal_summary,
    compute_portfolio_benchmark_series,
    compute_smart_rebalance,
)
import build_static_site


def test_tax_classification_whitelist_12_5():
    # XEON Overnight ETF -> 12.5%
    xeon = classify_italian_tax("LU0290358497", "Xtrackers II EUR Overnight Rate Swap", "FUND")
    assert xeon["rate"] == 0.125
    assert xeon["rate_pct"] == 12.5
    assert xeon["is_whitelist"] is True

    # BTP Italiano -> 12.5%
    btp = classify_italian_tax("IT0005560948", "BTP Valore 2028", "BOND")
    assert btp["rate"] == 0.125
    assert btp["is_whitelist"] is True

    # US Treasury Bond ETF -> 12.5%
    treasury = classify_italian_tax("IE00B1FZS798", "iShares USD Treasury Bond 7-10yr", "FUND")
    assert treasury["rate"] == 0.125
    assert treasury["is_whitelist"] is True


def test_tax_classification_ordinary_26_and_overrides():
    # Azione singola -> 26%
    nvda = classify_italian_tax("US67066G1040", "NVIDIA", "STOCK")
    assert nvda["rate"] == 0.26
    assert nvda["rate_pct"] == 26.0
    assert nvda["is_whitelist"] is False

    # ETF azionario MSCI World -> 26%
    msci = classify_italian_tax("IE00B4L5Y983", "Core MSCI World USD (Acc)", "FUND")
    assert msci["rate"] == 0.26
    assert msci["is_whitelist"] is False

    # Crypto -> 26%
    sol = classify_italian_tax("SOL", "Solana", "CRYPTO")
    assert sol["rate"] == 0.26

    # Corporate bond ETF non-governativo -> 26%
    corp = classify_italian_tax("IE00B3F81R35", "iShares Core EUR Corp Bond", "FUND")
    assert corp["rate"] == 0.26

    # Override utente (es. forza un fondo a 12.5%)
    custom = classify_italian_tax("IE00B4L5Y983", "Core MSCI World", "FUND", overrides={"IE00B4L5Y983": 0.125})
    assert custom["rate"] == 0.125
    assert custom["is_whitelist"] is True


def test_fiscal_summary_gross_net_zainetto_and_dividends():
    holdings = [
        {"symbol": "LU0290358497", "name": "XEON", "asset_class": "FUND", "market_value": 1100.0, "total_cost": 1000.0, "unrealized_pnl": 100.0},
        {"symbol": "US67066G1040", "name": "NVIDIA", "asset_class": "STOCK", "market_value": 1200.0, "total_cost": 1000.0, "unrealized_pnl": 200.0},
        {"symbol": "NL0010273215", "name": "ASML", "asset_class": "STOCK", "market_value": 900.0, "total_cost": 1000.0, "unrealized_pnl": -100.0},
    ]
    closed_events = [
        {"date": "03/08/2026", "year": 2026, "symbol": "SOL", "name": "Solana", "type": "SELL", "pnl": -50.0},
    ]
    passive_events = [
        {"date": "26/06/2026", "ym": "2026-06", "kind": "DIVIDEND", "symbol": "US67066G1040", "name": "NVIDIA", "gross": 10.0, "tax": 3.71},
        {"date": "01/06/2026", "ym": "2026-06", "kind": "INTEREST", "symbol": "-", "name": "Interessi", "gross": 5.0, "tax": 1.30},
    ]

    summary = compute_fiscal_summary(holdings, closed_events, passive_events, stamp_duty_paid=1.80)

    # Gross unrealized = 100 + 200 - 100 = 200
    assert summary["gross_unrealized_pnl"] == 200.0
    # Estimated tax on positive gains only: 100*12.5% + 200*26% = 12.5 + 52.0 = 64.50
    assert summary["estimated_tax_on_gains"] == 64.5
    assert summary["net_unrealized_pnl"] == 135.5
    # Zainetto fiscale: 50 € con scadenza 2030 e credito 26% = 13 €
    assert summary["zainetto_fiscale_residuo"] == 50.0
    assert summary["zainetto_credito_imposta_26"] == 13.0
    assert summary["zainetto_scadenze"] == [{"expiry_year": 2030, "amount": 50.0}]
    # Dividendi & interessi netti
    assert summary["dividends_gross"] == 10.0
    assert summary["dividends_tax"] == 3.71
    assert summary["dividends_net"] == 6.29
    assert summary["interest_net"] == 3.70
    assert summary["stamp_duty_paid"] == 1.80
    # Calendario 12 mesi (Giugno = indice 5)
    assert len(summary["dividend_calendar_12m"]) == 12
    june = summary["dividend_calendar_12m"][5]
    assert june["month"] == "Giu"
    assert june["div_net"] == 6.29
    assert june["int_net"] == 3.70


def test_smart_rebalance_exact_no_overweight():
    holdings = [
        {"symbol": "A", "name": "Asset A", "market_value": 400.0, "live_price": 100.0},
        {"symbol": "B", "name": "Asset B", "market_value": 400.0, "live_price": 50.0},
    ]
    res = compute_smart_rebalance(holdings, {"A": 50.0, "B": 50.0}, deposit_eur=200.0)
    assert res["deposit_eur"] == 200.0
    by_sym = {a["symbol"]: a for a in res["allocations"]}
    assert by_sym["A"]["buy_eur"] == 100.0
    assert by_sym["B"]["buy_eur"] == 100.0
    assert by_sym["A"]["post_weight_pct"] == 50.0
    assert by_sym["B"]["post_weight_pct"] == 50.0


def test_smart_rebalance_buy_only_with_heavy_overweight():
    # A è già all'80% (800€ su 1000€), target 50/25/25 con versamento 200€
    # Nessuna vendita su A (buy_eur == 0), tutto il versamento va su B e C
    holdings = [
        {"symbol": "A", "name": "ASML", "market_value": 800.0, "live_price": 1000.0},
        {"symbol": "B", "name": "MSCI World", "market_value": 150.0, "live_price": 100.0},
        {"symbol": "C", "name": "NASDAQ 100", "market_value": 50.0, "live_price": 200.0},
    ]
    res = compute_smart_rebalance(holdings, {"A": 50.0, "B": 25.0, "C": 25.0}, deposit_eur=200.0)
    by_sym = {a["symbol"]: a for a in res["allocations"]}

    # Zero vendite!
    assert all(a["buy_eur"] >= 0.0 for a in res["allocations"])
    assert by_sym["A"]["buy_eur"] == 0.0
    # Somma esatta == 200 €
    assert round(sum(a["buy_eur"] for a in res["allocations"]), 2) == 200.0
    # Pool B+C = 150+50+200 = 400 -> 200 ciascuno -> B compra 50€, C compra 150€!
    assert by_sym["B"]["buy_eur"] == 50.0
    assert by_sym["C"]["buy_eur"] == 150.0
    assert by_sym["B"]["post_value"] == 200.0
    assert by_sym["C"]["post_value"] == 200.0


def test_smart_rebalance_zero_deposit_and_unnormalized_weights():
    holdings = [
        {"symbol": "A", "name": "A", "market_value": 100.0, "live_price": 10.0},
        {"symbol": "B", "name": "B", "market_value": 100.0, "live_price": 10.0},
    ]
    res0 = compute_smart_rebalance(holdings, {"A": 30.0, "B": 10.0}, deposit_eur=0.0)
    assert res0["deposit_eur"] == 0.0
    assert all(a["buy_eur"] == 0.0 for a in res0["allocations"])
    # Pesi 30:10 -> normalizzati a 75%:25%
    by_sym = {a["symbol"]: a for a in res0["allocations"]}
    assert by_sym["A"]["target_weight_pct"] == 75.0
    assert by_sym["B"]["target_weight_pct"] == 25.0


def test_portfolio_twr_benchmark_alignment():
    # Portafoglio con versamento PAC al giorno 2 (+100€) ma prezzo invariato -> TWR deve restare 100.0!
    holdings = [
        {
            "symbol": "EUNL.DE",
            "value_curve": {
                "dates": ["2026-02-01", "2026-02-02", "2026-02-03"],
                "invested": [100.0, 200.0, 200.0],
                "market_val": [100.0, 200.0, 220.0],
            },
        }
    ]
    benchmarks = {
        "MSCI World (URTH)": {
            "dates": ["2026-01-15", "2026-02-01", "2026-02-02", "2026-02-03"],
            "values": [95.0, 100.0, 102.0, 105.0],
        }
    }
    p_perf, aligned_b = compute_portfolio_benchmark_series(holdings, benchmarks)
    assert p_perf["start_date"] == "2026-02-01"
    assert p_perf["twr_base100"] == [100.0, 100.0, 110.0]
    assert p_perf["total_twr_pct"] == 10.0
    assert aligned_b["MSCI World (URTH)"]["dates"][0] == "2026-02-01"
    assert aligned_b["MSCI World (URTH)"]["values"][0] == 100.0
    assert aligned_b["MSCI World (URTH)"]["return_pct"] == 5.0


def test_html_pwa_build_and_js_syntax():
    assert (ROOT / "portfolio_data.json").exists(), "portfolio_data.json mancante"
    assert (ROOT / "index.html").exists(), "index.html mancante"
    assert (ROOT / "manifest.json").exists(), "manifest.json mancante"
    assert (ROOT / "sw.js").exists(), "sw.js mancante"
    assert (ROOT / "icons" / "icon-192.png").stat().st_size > 100
    assert (ROOT / "icons" / "icon-512.png").stat().st_size > 100

    html = (ROOT / "index.html").read_text(encoding="utf-8")
    # Controlli presenza funzionalità chiave
    assert 'rel="manifest" href="./manifest.json"' in html
    assert "Aggiorna Quotazioni" in html
    assert "Ribilanciamento Smart" in html
    assert "Simulatore PAC" in html
    assert "Analisi Fiscale Italiana" in html
    assert "min-width: 0" in html
    # Zero dati personali / IBAN non mascherati
    assert "DE PASCALI GIUSEPPE" not in html.upper()

    # Controlla validità JSON manifest
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["display"] == "standalone"
    assert len(manifest["icons"]) >= 2

    # Controlla sintassi JS su sw.js e su tutti i blocchi <script> inline con node --check
    res_sw = subprocess.run(["node", "--check", str(ROOT / "sw.js")], capture_output=True, text=True)
    assert res_sw.returncode == 0, f"Errore sintassi sw.js: {res_sw.stderr}"

    scripts = re.findall(r"<script(?:\s[^>]*)?>([\s\S]*?)</script>", html)
    inline_scripts = [s for s in scripts if s.strip()]
    assert len(inline_scripts) >= 1
    for code in inline_scripts:
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=True) as tf:
            tf.write(code)
            tf.flush()
            res = subprocess.run(["node", "--check", tf.name], capture_output=True, text=True)
            assert res.returncode == 0, f"Errore sintassi inline script: {res.stderr}"

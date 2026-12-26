#!/usr/bin/env python3
"""
analytics.py — Motore analitico condiviso di QuantumTrack (Trade Republic).
Gestisce:
  - Classificazione fiscale italiana (12.5% White-List Titoli di Stato vs 26% Ordinaria)
  - Calcolo P&L lordo/netto fiscale, Zainetto Fiscale (minusvalenze compensabili a 4 anni),
    imposta di bollo e Calendario Dividendi/Interessi Netti mese per mese
  - Ribilanciamento Smart (buy-only, senza vendite, water-filling ottimale)
  - Serie storica normalizzata del portafoglio (Time-Weighted Return Base 100) vs Benchmark
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

# ISIN noti di ETF/Titoli in White-List governativa (aliquota 12.5%)
WHITE_LIST_ISINS = {
    "LU0290358497",  # Xtrackers II EUR Overnight Rate Swap (XEON) - ~95%+ gov white-list
    "FR0010754200",  # Amundi EUR Overnight Return (C3M)
    "LU1190417599",  # Amundi Smart Overnight Return (SMART)
    "IE00B4WXJJ64",  # iShares Core EUR Govt Bond
    "IE00B1FZS798",  # iShares USD Treasury Bond 7-10yr
    "IE00B3VWN518",  # iShares USD Treasury Bond 3-7yr
    "IE00B14X4S71",  # iShares EUR Govt Bond 1-3yr
    "IE00B3FH7618",  # iShares EUR Govt Bond 0-1yr
    "LU1650490474",  # Amundi Euro Government Bond
    "LU1287023185",  # Amundi Euro Government Bond 7-10Y
    "IE00B3F81R35",  # iShares Core EUR Corp (escluso: non è gov) -> NON incluso
}
# Rimuoviamo eventuale corporate bond se presente per sicurezza
WHITE_LIST_ISINS.discard("IE00B3F81R35")

WHITE_LIST_KEYWORDS = (
    "BTP",
    "BOT ",
    "CCT",
    "CTZ",
    "TREASURY",
    "GOVT BOND",
    "GOV BOND",
    "GOVERNMENT BOND",
    "SOVEREIGN",
    "TITOLI DI STATO",
    "BUND",
    "OAT ",
    "GILT",
    "XEON",
    "OVERNIGHT RATE SWAP",
    "EUR OVERNIGHT",
)

EQUITY_OR_NON_GOV_CLASSES = {"STOCK", "CRYPTO", "DERIVATIVE", "EQUITY"}


def safe_float(val, default: float = 0.0) -> float:
    try:
        v = float(val)
        return default if (math.isnan(v) or math.isinf(v)) else v
    except Exception:
        return default


def classify_italian_tax(
    symbol: str,
    name: str = "",
    asset_class: str = "",
    overrides: Optional[Dict[str, float]] = None,
) -> dict:
    """
    Classifica uno strumento secondo il regime fiscale italiano:
      - 12.5% (0.125): Titoli di Stato italiani/esteri White-List ed ETF governativi/XEON
      - 26.0% (0.26):  Azioni, ETF azionari, Crypto, Derivati, Obbligazioni corporate

    Supporta override esplicito per simbolo/ISIN (es. {"LU0290358497": 0.125}).
    """
    sym_u = str(symbol or "").strip().upper()
    name_u = str(name or "").strip().upper()
    cls_u = str(asset_class or "").strip().upper()

    if overrides and sym_u in overrides:
        raw_rate = safe_float(overrides[sym_u], 0.26)
        rate = raw_rate / 100.0 if raw_rate > 1.0 else raw_rate
        rate = 0.125 if abs(rate - 0.125) < 0.01 else 0.26
        return {
            "rate": rate,
            "rate_pct": round(rate * 100.0, 1),
            "regime": "White-List 12,5%" if rate < 0.2 else "Ordinaria 26%",
            "is_whitelist": rate < 0.2,
            "reason": "Aliquota personalizzata dall'utente",
        }

    # Check explicit white-list ISINs
    if sym_u in WHITE_LIST_ISINS:
        return {
            "rate": 0.125,
            "rate_pct": 12.5,
            "regime": "White-List 12,5%",
            "is_whitelist": True,
            "reason": "ETF / Titolo governativo White-List (D.M. 4/9/1996)",
        }

    # Italian sovereign bonds (BTP / BOT / CCT / CTZ) with IT000... ISIN
    if cls_u == "BOND" and sym_u.startswith("IT000"):
        return {
            "rate": 0.125,
            "rate_pct": 12.5,
            "regime": "White-List 12,5%",
            "is_whitelist": True,
            "reason": "Titolo di Stato Italiano (White-List)",
        }

    # Keyword-based check (only if not explicitly equity/crypto/derivative)
    if cls_u not in EQUITY_OR_NON_GOV_CLASSES:
        haystack = f"{sym_u} {name_u}"
        for kw in WHITE_LIST_KEYWORDS:
            if kw in haystack:
                return {
                    "rate": 0.125,
                    "rate_pct": 12.5,
                    "regime": "White-List 12,5%",
                    "is_whitelist": True,
                    "reason": f"Strumento governativo / White-List ({kw.strip()})",
                }

    # Default: 26% ordinary Italian capital gains rate
    if cls_u == "FUND":
        reason = "ETF Azionario / UCITS (Redditi di Capitale 26%)"
    elif cls_u == "STOCK":
        reason = "Azione singola (Redditi Diversi 26%)"
    elif cls_u == "CRYPTO":
        reason = "Cripto-attività (Aliquota 26%)"
    elif cls_u == "DERIVATIVE":
        reason = "Derivato / Certificato (Redditi Diversi 26%)"
    else:
        reason = "Rendita finanziaria ordinaria (26%)"

    return {
        "rate": 0.26,
        "rate_pct": 26.0,
        "regime": "Ordinaria 26%",
        "is_whitelist": False,
        "reason": reason,
    }


def compute_fiscal_summary(
    holdings: Sequence[dict],
    closed_events: Sequence[dict],
    passive_events: Sequence[dict],
    stamp_duty_paid: float = 0.0,
    overrides: Optional[Dict[str, float]] = None,
) -> dict:
    """
    Calcola il riepilogo fiscale italiano completo:
      - Aliquota applicabile per posizione (12.5% vs 26%)
      - Plusvalenza/minusvalenza latente lorda, imposta stimata e netto fiscale
      - Zainetto fiscale (minusvalenze realizzate compensabili entro 4 anni)
      - Dividendi e interessi: lordo, ritenuta fiscale trattenuta, netto incassato
      - Calendario dividendi netti mese per mese (storico YYYY-MM e aggregato Gen-Dic)
    """
    holding_tax_rows = []
    gross_unrealized = 0.0
    estimated_tax_on_gains = 0.0
    whitelist_value = 0.0
    ordinary_value = 0.0
    total_mv = 0.0

    for h in holdings:
        sym = str(h.get("symbol", ""))
        name = str(h.get("name", sym))
        ac = str(h.get("asset_class", "OTHER"))
        mv = safe_float(h.get("market_value", 0.0))
        cost = safe_float(h.get("total_cost", 0.0))
        pnl = safe_float(h.get("unrealized_pnl", mv - cost))
        tax_info = classify_italian_tax(sym, name, ac, overrides=overrides)
        rate = tax_info["rate"]

        est_tax = max(0.0, pnl) * rate
        net_pnl = pnl - est_tax
        # In Italia i redditi diversi (Azioni, Derivati, Crypto, ETC) compensano minusvalenze;
        # gli ETF UCITS (FUND) generano redditi di capitale sulle plusvalenze (non compensabili).
        can_offset_zainetto = ac.upper() in {"STOCK", "DERIVATIVE", "CRYPTO", "BOND", "ETC"}

        gross_unrealized += pnl
        estimated_tax_on_gains += est_tax
        total_mv += mv
        if tax_info["is_whitelist"]:
            whitelist_value += mv
        else:
            ordinary_value += mv

        holding_tax_rows.append(
            {
                "symbol": sym,
                "name": name,
                "asset_class": ac,
                "market_value": round(mv, 2),
                "total_cost": round(cost, 2),
                "unrealized_pnl": round(pnl, 2),
                "tax_rate": rate,
                "tax_rate_pct": tax_info["rate_pct"],
                "tax_regime": tax_info["regime"],
                "tax_reason": tax_info["reason"],
                "is_whitelist": tax_info["is_whitelist"],
                "estimated_tax": round(est_tax, 2),
                "net_unrealized_pnl": round(net_pnl, 2),
                "can_offset_zainetto": can_offset_zainetto,
            }
        )

    net_unrealized = gross_unrealized - estimated_tax_on_gains
    weighted_tax_rate = (
        ((whitelist_value * 0.125) + (ordinary_value * 0.26)) / total_mv
        if total_mv > 0
        else 0.26
    )

    # Zainetto Fiscale dalle operazioni chiuse (SELL / WARRANT_EXERCISE)
    realized_gains = 0.0
    realized_losses = 0.0
    zainetto_by_expiry: Dict[int, float] = {}
    closed_summary = []

    for ev in closed_events:
        pnl = safe_float(ev.get("pnl", 0.0))
        year = int(ev.get("year", 2026))
        expiry_year = year + 4
        if pnl >= 0:
            realized_gains += pnl
        else:
            loss_abs = abs(pnl)
            realized_losses += loss_abs
            zainetto_by_expiry[expiry_year] = zainetto_by_expiry.get(expiry_year, 0.0) + loss_abs
        closed_summary.append(
            {
                "date": str(ev.get("date", "")),
                "symbol": str(ev.get("symbol", "")),
                "name": str(ev.get("name", "")),
                "type": str(ev.get("type", "SELL")),
                "pnl": round(pnl, 2),
                "expiry_year": expiry_year if pnl < 0 else None,
            }
        )

    # Minusvalenze residue nette nello zainetto (semplificato FIFO annuale)
    zainetto_remaining = max(0.0, realized_losses - realized_gains)
    potential_tax_credit = zainetto_remaining * 0.26

    # Dividendi & Interessi Netti Mese per Mese
    monthly_map: Dict[str, dict] = {}
    calendar_12 = {
        m: {"month_num": m, "div_gross": 0.0, "div_tax": 0.0, "div_net": 0.0, "int_gross": 0.0, "int_tax": 0.0, "int_net": 0.0}
        for m in range(1, 13)
    }

    div_gross_tot = 0.0
    div_tax_tot = 0.0
    int_gross_tot = 0.0
    int_tax_tot = 0.0

    for ev in passive_events:
        ym = str(ev.get("ym", ""))  # YYYY-MM
        kind = str(ev.get("kind", "DIVIDEND")).upper()  # DIVIDEND or INTEREST
        gross = safe_float(ev.get("gross", ev.get("amount", 0.0)))
        tax = abs(safe_float(ev.get("tax", 0.0)))
        net = max(0.0, gross - tax)

        if ym:
            bucket = monthly_map.setdefault(
                ym,
                {
                    "ym": ym,
                    "div_gross": 0.0,
                    "div_tax": 0.0,
                    "div_net": 0.0,
                    "int_gross": 0.0,
                    "int_tax": 0.0,
                    "int_net": 0.0,
                },
            )
            if kind == "DIVIDEND":
                bucket["div_gross"] += gross
                bucket["div_tax"] += tax
                bucket["div_net"] += net
            else:
                bucket["int_gross"] += gross
                bucket["int_tax"] += tax
                bucket["int_net"] += net

            try:
                m_num = int(ym.split("-")[1])
                if 1 <= m_num <= 12:
                    if kind == "DIVIDEND":
                        calendar_12[m_num]["div_gross"] += gross
                        calendar_12[m_num]["div_tax"] += tax
                        calendar_12[m_num]["div_net"] += net
                    else:
                        calendar_12[m_num]["int_gross"] += gross
                        calendar_12[m_num]["int_tax"] += tax
                        calendar_12[m_num]["int_net"] += net
            except Exception:
                pass

        if kind == "DIVIDEND":
            div_gross_tot += gross
            div_tax_tot += tax
        else:
            int_gross_tot += gross
            int_tax_tot += tax

    month_names_it = ["Gen", "Feb", "Mar", "Apr", "Mag", "Giu", "Lug", "Ago", "Set", "Ott", "Nov", "Dic"]
    sorted_yms = sorted(monthly_map.keys())
    monthly_series = [
        {
            "ym": ym,
            "div_gross": round(monthly_map[ym]["div_gross"], 2),
            "div_tax": round(monthly_map[ym]["div_tax"], 2),
            "div_net": round(monthly_map[ym]["div_net"], 2),
            "int_gross": round(monthly_map[ym]["int_gross"], 2),
            "int_tax": round(monthly_map[ym]["int_tax"], 2),
            "int_net": round(monthly_map[ym]["int_net"], 2),
        }
        for ym in sorted_yms
    ]

    calendar_months = [
        {
            "month": month_names_it[m - 1],
            "month_num": m,
            "div_gross": round(calendar_12[m]["div_gross"], 2),
            "div_tax": round(calendar_12[m]["div_tax"], 2),
            "div_net": round(calendar_12[m]["div_net"], 2),
            "int_gross": round(calendar_12[m]["int_gross"], 2),
            "int_tax": round(calendar_12[m]["int_tax"], 2),
            "int_net": round(calendar_12[m]["int_net"], 2),
        }
        for m in range(1, 13)
    ]

    return {
        "gross_unrealized_pnl": round(gross_unrealized, 2),
        "estimated_tax_on_gains": round(estimated_tax_on_gains, 2),
        "net_unrealized_pnl": round(net_unrealized, 2),
        "whitelist_value": round(whitelist_value, 2),
        "ordinary_value": round(ordinary_value, 2),
        "whitelist_pct": round((whitelist_value / total_mv * 100.0) if total_mv > 0 else 0.0, 2),
        "ordinary_pct": round((ordinary_value / total_mv * 100.0) if total_mv > 0 else 0.0, 2),
        "weighted_tax_rate_pct": round(weighted_tax_rate * 100.0, 2),
        "realized_gains": round(realized_gains, 2),
        "realized_losses": round(realized_losses, 2),
        "zainetto_fiscale_residuo": round(zainetto_remaining, 2),
        "zainetto_credito_imposta_26": round(potential_tax_credit, 2),
        "zainetto_scadenze": [
            {"expiry_year": yr, "amount": round(amt, 2)}
            for yr, amt in sorted(zainetto_by_expiry.items())
        ],
        "closed_operations": closed_summary,
        "stamp_duty_paid": round(abs(stamp_duty_paid), 2),
        "dividends_gross": round(div_gross_tot, 2),
        "dividends_tax": round(div_tax_tot, 2),
        "dividends_net": round(max(0.0, div_gross_tot - div_tax_tot), 2),
        "interest_gross": round(int_gross_tot, 2),
        "interest_tax": round(int_tax_tot, 2),
        "interest_net": round(max(0.0, int_gross_tot - int_tax_tot), 2),
        "total_passive_tax": round(div_tax_tot + int_tax_tot, 2),
        "total_passive_net": round(max(0.0, (div_gross_tot - div_tax_tot) + (int_gross_tot - int_tax_tot)), 2),
        "monthly_passive": monthly_series,
        "dividend_calendar_12m": calendar_months,
        "holdings_tax": holding_tax_rows,
    }


def compute_smart_rebalance(
    holdings: Sequence[dict],
    target_weights: Dict[str, float],
    deposit_eur: float,
) -> dict:
    """
    Ribilanciamento Smart buy-only (senza mai vendere):
    dato un portafoglio corrente, pesi target (in %, normalizzati a 100%) e un nuovo versamento
    mensile `deposit_eur`, calcola gli euro esatti da acquistare su ogni asset minimizzando lo
    scostamento rispetto ai pesi target (algoritmo iterativo water-filling buy-only).

    Proprietà matematiche garantite:
      1. buy_eur >= 0 per ogni asset (ZERO vendite)
      2. sum(buy_eur) == deposit_eur (entro 0.01 € di arrotondamento)
      3. Se nessun asset è sovrappesato rispetto al nuovo totale, i pesi post-acquisto
         coincidono esattamente con i target.
      4. Se alcuni asset sono sovrappesati, ricevono 0 € e tutto il versamento viene
         allocato sugli asset sottopeso portandoli il più vicino possibile alle proporzioni target.
    """
    deposit = max(0.0, safe_float(deposit_eur, 0.0))
    items = []
    for h in holdings:
        sym = str(h.get("symbol", ""))
        mv = max(0.0, safe_float(h.get("market_value", 0.0)))
        price = max(0.0, safe_float(h.get("live_price", 0.0)))
        w = max(0.0, safe_float(target_weights.get(sym, 0.0)))
        items.append(
            {
                "symbol": sym,
                "name": str(h.get("name", sym)),
                "current_value": mv,
                "live_price": price,
                "raw_target_weight": w,
            }
        )

    if not items:
        return {
            "current_total": 0.0,
            "deposit_eur": round(deposit, 2),
            "new_total": round(deposit, 2),
            "allocations": [],
        }

    total_w = sum(it["raw_target_weight"] for it in items)
    if total_w <= 0:
        # Fallback equamente distribuito
        eq = 1.0 / len(items)
        for it in items:
            it["target_frac"] = eq
    else:
        for it in items:
            it["target_frac"] = it["raw_target_weight"] / total_w

    current_total = sum(it["current_value"] for it in items)
    new_total = current_total + deposit

    # Water-filling buy-only: escludiamo iterativamente gli asset già sopra il target
    active_idx = [i for i, it in enumerate(items) if it["target_frac"] > 0]
    buys = [0.0] * len(items)

    if deposit > 0 and active_idx:
        while active_idx:
            pool_val = sum(items[i]["current_value"] for i in active_idx) + deposit
            sum_frac = sum(items[i]["target_frac"] for i in active_idx)
            if sum_frac <= 0:
                break
            overweight = []
            for i in active_idx:
                ideal_val = pool_val * (items[i]["target_frac"] / sum_frac)
                if items[i]["current_value"] > ideal_val + 1e-9:
                    overweight.append(i)
            if not overweight:
                for i in active_idx:
                    ideal_val = pool_val * (items[i]["target_frac"] / sum_frac)
                    buys[i] = max(0.0, ideal_val - items[i]["current_value"])
                break
            active_idx = [i for i in active_idx if i not in overweight]

        # Normalizzazione esatta a deposit_eur per compensare eventuali residui float
        buy_sum = sum(buys)
        if buy_sum > 0:
            scale = deposit / buy_sum
            buys = [b * scale for b in buys]

    # Arrotondamento al centesimo preservando somma esatta == round(deposit, 2)
    target_cents = int(round(deposit * 100))
    floors = [int(math.floor(b * 100)) for b in buys]
    remainder = target_cents - sum(floors)
    if remainder > 0 and any(b > 0 for b in buys):
        fracs = sorted(
            range(len(buys)),
            key=lambda i: (buys[i] * 100 - floors[i]),
            reverse=True,
        )
        for idx in fracs[:remainder]:
            floors[idx] += 1
    buys_rounded = [c / 100.0 for c in floors]

    allocations = []
    for i, it in enumerate(items):
        buy_amt = buys_rounded[i]
        post_val = it["current_value"] + buy_amt
        curr_pct = (it["current_value"] / current_total * 100.0) if current_total > 0 else 0.0
        post_pct = (post_val / new_total * 100.0) if new_total > 0 else 0.0
        tgt_pct = it["target_frac"] * 100.0
        est_shares = (buy_amt / it["live_price"]) if it["live_price"] > 0 else 0.0
        allocations.append(
            {
                "symbol": it["symbol"],
                "name": it["name"],
                "current_value": round(it["current_value"], 2),
                "current_weight_pct": round(curr_pct, 2),
                "target_weight_pct": round(tgt_pct, 2),
                "buy_eur": round(buy_amt, 2),
                "estimated_shares": round(est_shares, 6),
                "post_value": round(post_val, 2),
                "post_weight_pct": round(post_pct, 2),
                "drift_before_pct": round(curr_pct - tgt_pct, 2),
                "drift_after_pct": round(post_pct - tgt_pct, 2),
            }
        )

    return {
        "current_total": round(current_total, 2),
        "deposit_eur": round(sum(buys_rounded), 2),
        "new_total": round(current_total + sum(buys_rounded), 2),
        "allocations": allocations,
    }


def compute_portfolio_benchmark_series(
    holdings: Sequence[dict],
    benchmarks: Dict[str, dict],
) -> Tuple[dict, Dict[str, dict]]:
    """
    Costruisce la curva normalizzata (Base 100) del portafoglio (Time-Weighted Return, TWR,
    immune agli apporti PAC) e ri-allinea tutti i benchmark alla stessa data di partenza del portafoglio.

    Restituisce:
      - portfolio_perf: {
          'dates': [...],
          'twr_base100': [...],
          'return_pct': [...],
          'invested': [...],
          'market_value': [...],
          'start_date': 'YYYY-MM-DD',
          'end_date': 'YYYY-MM-DD',
          'total_twr_pct': float
        }
      - aligned_benchmarks: {label: {'dates': [...], 'values': [...], 'return_pct': float}}
    """
    # Raccogli tutte le date coperte dalle value_curve dei singoli asset
    all_dates_set = set()
    per_asset_curves = []
    for h in holdings:
        vc = h.get("value_curve") or {}
        dates = vc.get("dates") or []
        inv = vc.get("invested") or []
        mv = vc.get("market_val") or []
        if dates and len(dates) == len(inv) == len(mv):
            day_map = {}
            for d, i_v, m_v in zip(dates, inv, mv):
                day_map[str(d)[:10]] = (safe_float(i_v), safe_float(m_v))
            all_dates_set.update(day_map.keys())
            per_asset_curves.append(day_map)

    sorted_dates = sorted(all_dates_set)
    if not sorted_dates:
        return (
            {
                "dates": [],
                "twr_base100": [],
                "return_pct": [],
                "invested": [],
                "market_value": [],
                "start_date": "",
                "end_date": "",
                "total_twr_pct": 0.0,
            },
            {k: {"dates": [], "values": [], "return_pct": 0.0} for k in benchmarks},
        )

    # Carry-forward per ogni asset dalla sua prima data di acquisto
    last_state: List[Optional[Tuple[float, float]]] = [None] * len(per_asset_curves)
    daily_inv = []
    daily_mv = []
    valid_dates = []

    for d in sorted_dates:
        tot_i = 0.0
        tot_m = 0.0
        for idx, cmap in enumerate(per_asset_curves):
            if d in cmap:
                last_state[idx] = cmap[d]
            if last_state[idx] is not None:
                tot_i += last_state[idx][0]
                tot_m += last_state[idx][1]
        if tot_i > 0 and tot_m > 0:
            valid_dates.append(d)
            daily_inv.append(round(tot_i, 2))
            daily_mv.append(round(tot_m, 2))

    if not valid_dates:
        return (
            {
                "dates": [],
                "twr_base100": [],
                "return_pct": [],
                "invested": [],
                "market_value": [],
                "start_date": "",
                "end_date": "",
                "total_twr_pct": 0.0,
            },
            {k: {"dates": [], "values": [], "return_pct": 0.0} for k in benchmarks},
        )

    # Calcolo Time-Weighted Return (TWR) concatenando i rendimenti giornalieri al netto dei flussi PAC:
    # r_t = (V_t - (V_{t-1} + CF_t)) / (V_{t-1} + max(0, CF_t))  (Modified Dietz / Start-of-day CF)
    twr = [100.0]
    for i in range(1, len(valid_dates)):
        v_prev = daily_mv[i - 1]
        v_curr = daily_mv[i]
        cf = daily_inv[i] - daily_inv[i - 1]
        denom = v_prev + cf if (v_prev + cf) > 1e-6 else v_prev
        if denom > 1e-6:
            day_ret = (v_curr - v_prev - cf) / denom
            # Protezione da outlier estremi in caso di micro-posizioni iniziali
            day_ret = max(-0.5, min(0.5, day_ret))
        else:
            day_ret = 0.0
        twr.append(round(twr[-1] * (1.0 + day_ret), 2))

    start_date = valid_dates[0]
    end_date = valid_dates[-1]
    ret_pcts = [round(v - 100.0, 2) for v in twr]

    portfolio_perf = {
        "dates": valid_dates,
        "twr_base100": twr,
        "return_pct": ret_pcts,
        "invested": daily_inv,
        "market_value": daily_mv,
        "start_date": start_date,
        "end_date": end_date,
        "total_twr_pct": round(twr[-1] - 100.0, 2),
    }

    # Ri-normalizza ogni benchmark a Base 100 a partire da start_date del portafoglio
    aligned_benchmarks: Dict[str, dict] = {}
    for label, bdata in benchmarks.items():
        bdates = bdata.get("dates") or []
        bvals = bdata.get("values") or []
        filt_d, filt_v = [], []
        for d, v in zip(bdates, bvals):
            d10 = str(d)[:10]
            if d10 >= start_date:
                filt_d.append(d10)
                filt_v.append(safe_float(v))
        if filt_v and filt_v[0] > 0:
            base = filt_v[0]
            norm_v = [round((v / base) * 100.0, 2) for v in filt_v]
            aligned_benchmarks[label] = {
                "dates": filt_d,
                "values": norm_v,
                "return_pct": round(norm_v[-1] - 100.0, 2),
            }
        else:
            aligned_benchmarks[label] = {
                "dates": bdates,
                "values": bvals,
                "return_pct": round(bvals[-1] - 100.0, 2) if bvals else 0.0,
            }

    return portfolio_perf, aligned_benchmarks

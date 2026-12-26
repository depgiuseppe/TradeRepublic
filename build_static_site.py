#!/usr/bin/env python3
"""
build_static_site.py — Genera la PWA statica completa per GitHub Pages di
📊 QuantumTrack (Trade Republic Portfolio Intelligence):
  - 5 KPI Card (con netto fiscale stimato e zainetto)
  - 6 Tab interattivi:
      1. Analisi PMC & Piani di Accumulo (PAC)
      2. Confronto Portafoglio (TWR Base 100) vs Benchmark (MSCI World, S&P 500, NASDAQ-100, SMH) + Cumulativo
      3. Asset Allocation, Pesi & Ribilanciamento Smart (Buy-Only senza vendite)
      4. Analisi Fiscale Italiana (12,5% White-List vs 26% modificabile, Zainetto Fiscale, Calendario Dividendi Netti)
      5. Simulatore PAC Composto (Lordo vs Versato vs Netto Fiscale)
      6. Registro Transazioni filtrabile con export CSV
  - Modal "Aggiorna Quotazioni" integrato con GitHub Actions (workflow_dispatch)
  - Supporto completo PWA Offline (manifest.json, sw.js, icons/icon-192.png, icons/icon-512.png)
  - Anonimizzazione automatica di IBAN e dati personali nei bonifici.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import struct
import sys
import zlib
from datetime import datetime, timezone
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parent
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

from analytics import (
    compute_fiscal_summary,
    compute_portfolio_benchmark_series,
    safe_float,
)
from scripts.update_prices_cloud import (
    fetch_quotes_and_benchmarks_free,
    rebuild_value_curve,
)

CSV_PATH = WORKSPACE / "latest_trade_republic_export.csv"
LABEL_PATH = WORKSPACE / "latest_export_label.txt"
OUT_HTML = WORKSPACE / "index.html"
OUT_JSON = WORKSPACE / "portfolio_data.json"
MANIFEST_PATH = WORKSPACE / "manifest.json"
SW_PATH = WORKSPACE / "sw.js"
ICONS_DIR = WORKSPACE / "icons"

REPO_OWNER = "depgiuseppe"
REPO_NAME = "TradeRepublic"
WORKFLOW_FILE = "update-prices.yml"

ASSET_LOGOS = {
    "IE00BMC38736": "https://www.google.com/s2/favicons?domain=vaneck.com&sz=128",
    "IE00B53SZB19": "https://www.google.com/s2/favicons?domain=ishares.com&sz=128",
    "IE000U9ODG19": "https://www.google.com/s2/favicons?domain=ishares.com&sz=128",
    "IE00B4L5Y983": "https://www.google.com/s2/favicons?domain=ishares.com&sz=128",
    "IE00BKM4GZ66": "https://www.google.com/s2/favicons?domain=ishares.com&sz=128",
    "SOL": "https://www.google.com/s2/favicons?domain=solana.com&sz=128",
    "US67066G1040": "https://www.google.com/s2/favicons?domain=nvidia.com&sz=128",
    "US08975B1098": "https://www.google.com/s2/favicons?domain=bigbear.ai&sz=128",
    "NL0010273215": "https://www.google.com/s2/favicons?domain=asml.com&sz=128",
    "DE000FD8FU17": "https://www.google.com/s2/favicons?domain=gold.org&sz=128",
    "LU0290358497": "https://www.google.com/s2/favicons?domain=dws.com&sz=128",
}


def sanitize_text(txt: str) -> str:
    if not txt or txt == "nan":
        return "-"
    s = re.sub(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b", "IT**MASKED**", str(txt))
    s = re.sub(r"DE PASCALI GIUSEPPE", "Titolare Conto", s, flags=re.IGNORECASE)
    s = re.sub(r"GIUSEPPE\s*&\s*ORNELLA\s*DE\s*PASCALI", "Conto Familiare", s, flags=re.IGNORECASE)
    s = re.sub(r"GIUSEPPE DE PASCALI", "Titolare Conto", s, flags=re.IGNORECASE)
    s = re.sub(r"\*{4}\d{4}", "****XXXX", s)
    return s


def _make_pure_python_png(size: int, out_path: Path) -> None:
    """Genera un'icona PNG nitida in pure Python (fallback senza Pillow)."""
    w = h = size
    rows = []
    # Disegna gradiente navy + bordo + curva verde/azzurra crescente
    pts = [
        (0.16, 0.72),
        (0.34, 0.62),
        (0.50, 0.66),
        (0.68, 0.42),
        (0.84, 0.28),
    ]
    seg_px = [(x * w, y * h) for x, y in pts]

    def dist_to_seg(px, py, ax, ay, bx, by):
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
        cx, cy = ax + t * dx, ay + t * dy
        return math.hypot(px - cx, py - cy)

    stroke_r = max(3.0, size * 0.036)
    node_r = max(5.0, size * 0.052)

    for y in range(h):
        row = bytearray([0])
        for x in range(w):
            # Sfondo gradiente scuro FinTech
            r = int(13 + (16 * y) / h)
            g = int(17 + (24 * y) / h)
            b = int(23 + (34 * y) / h)

            # Bordo sottile interno
            margin = int(size * 0.06)
            if (
                margin <= x <= w - margin
                and margin <= y <= h - margin
                and (x in (margin, margin + 1, w - margin, w - margin - 1) or y in (margin, margin + 1, h - margin, h - margin - 1))
            ):
                r, g, b = 48, 54, 61

            # Griglia sottile
            if x % max(1, size // 6) == 0 or y % max(1, size // 6) == 0:
                if margin < x < w - margin and margin < y < h - margin:
                    r, g, b = min(255, r + 10), min(255, g + 14), min(255, b + 18)

            # Curva ascendente
            min_d = 9999.0
            for i in range(len(seg_px) - 1):
                d = dist_to_seg(x, y, seg_px[i][0], seg_px[i][1], seg_px[i + 1][0], seg_px[i + 1][1])
                if d < min_d:
                    min_d = d
            if min_d <= stroke_r:
                # Sfumatura blu -> smeraldo
                frac = x / float(w)
                r = int(56 * (1 - frac) + 63 * frac)
                g = int(139 * (1 - frac) + 185 * frac)
                b = int(253 * (1 - frac) + 80 * frac)

            # Nodo finale luminoso
            if math.hypot(x - seg_px[-1][0], y - seg_px[-1][1]) <= node_r:
                r, g, b = 126, 231, 135

            row.extend((r, g, b, 255))
        rows.append(bytes(row))

    raw = b"".join(rows)

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return struct.pack("!I", len(payload)) + tag + payload + struct.pack("!I", zlib.crc32(tag + payload) & 0xFFFFFFFF)

    ihdr = struct.pack("!IIBBBBB", w, h, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")
    out_path.write_bytes(png)


def generate_pwa_icons(icons_dir: Path = ICONS_DIR) -> None:
    icons_dir.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image, ImageDraw
    except Exception:
        for sz in (192, 512):
            _make_pure_python_png(sz, icons_dir / f"icon-{sz}.png")
        return

    for sz in (192, 512):
        # Disegno a 2x con supersampling per bordi nitidi
        s = sz * 2
        img = Image.new("RGBA", (s, s), (13, 17, 23, 255))
        draw = ImageDraw.Draw(img)

        # Sfondo gradiente verticale
        for y in range(s):
            t = y / float(s)
            col = (
                int(13 + 12 * t),
                int(17 + 16 * t),
                int(23 + 22 * t),
                255,
            )
            draw.line([(0, y), (s, y)], fill=col)

        pad = int(s * 0.08)
        rad = int(s * 0.18)
        draw.rounded_rectangle(
            [pad, pad, s - pad, s - pad],
            radius=rad,
            fill=(22, 27, 34, 255),
            outline=(48, 54, 61, 255),
            width=max(4, s // 64),
        )

        # Linee griglia discrete
        for frac in (0.32, 0.52, 0.72):
            gy = int(s * frac)
            draw.line([(int(s * 0.16), gy), (int(s * 0.84), gy)], fill=(38, 46, 56, 255), width=max(2, s // 180))

        # Barre sottili di sfondo stile candele/volumi
        bars = [
            (0.20, 0.68, 0.78),
            (0.32, 0.60, 0.78),
            (0.44, 0.63, 0.78),
            (0.56, 0.50, 0.78),
            (0.68, 0.42, 0.78),
            (0.80, 0.30, 0.78),
        ]
        bw = int(s * 0.048)
        for bx_f, top_f, bot_f in bars:
            bx = int(s * bx_f)
            draw.rounded_rectangle(
                [bx - bw // 2, int(s * top_f), bx + bw // 2, int(s * bot_f)],
                radius=max(3, bw // 3),
                fill=(31, 111, 235, 95),
            )

        # Curva ascendente emerald-cyan
        pts = [
            (int(s * 0.18), int(s * 0.70)),
            (int(s * 0.34), int(s * 0.58)),
            (int(s * 0.48), int(s * 0.62)),
            (int(s * 0.66), int(s * 0.40)),
            (int(s * 0.82), int(s * 0.25)),
        ]
        lw = max(8, s // 26)
        draw.line(pts, fill=(63, 185, 80, 255), width=lw, joint="curve")

        # Nodi sulla curva
        for i, (px, py) in enumerate(pts):
            nr = int(s * (0.042 if i == len(pts) - 1 else 0.026))
            fill_c = (126, 231, 135, 255) if i == len(pts) - 1 else (88, 166, 255, 255)
            draw.ellipse([px - nr, py - nr, px + nr, py + nr], fill=fill_c, outline=(240, 246, 252, 255), width=max(3, s // 96))

        out_img = img.resize((sz, sz), Image.Resampling.LANCZOS)
        out_img.save(icons_dir / f"icon-{sz}.png", format="PNG", optimize=True)


def generate_pwa_files(workspace: Path = WORKSPACE) -> None:
    generate_pwa_icons(workspace / "icons")

    manifest = {
        "name": "QuantumTrack • Trade Republic Portfolio",
        "short_name": "QuantumTrack",
        "description": "Dashboard FinTech offline-ready per portafoglio Trade Republic: analisi PMC/PAC, benchmark MSCI World & S&P 500, fiscalità italiana 12,5%/26%, ribilanciamento smart e simulatore PAC.",
        "start_url": "./",
        "scope": "./",
        "display": "standalone",
        "orientation": "any",
        "background_color": "#0d1117",
        "theme_color": "#0d1117",
        "lang": "it-IT",
        "categories": ["finance", "productivity"],
        "icons": [
            {"src": "./icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
            {"src": "./icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
        ],
    }
    (workspace / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    sw_js = """const CACHE_NAME = 'quantumtrack-pwa-v3';
const CORE_ASSETS = [
  './',
  './index.html',
  './portfolio_data.json',
  './manifest.json',
  './icons/icon-192.png',
  './icons/icon-512.png'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => cache.addAll(CORE_ASSETS))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;

  const url = new URL(req.url);
  const isSameOrigin = url.origin === self.location.origin;
  const isPlotlyCdn = url.hostname === 'cdn.plot.ly';
  const isFavicon = url.hostname === 'www.google.com' && url.pathname.startsWith('/s2/favicons');

  // Network-first per HTML e dati portafoglio cosi le nuove quotazioni GitHub Actions arrivano subito
  if (isSameOrigin && (req.mode === 'navigate' || url.pathname.endsWith('.html') || url.pathname.endsWith('.json') || url.pathname.endsWith('/'))) {
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res && res.status === 200) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(req, copy));
          }
          return res;
        })
        .catch(() => caches.match(req).then((cached) => cached || caches.match('./index.html')))
    );
    return;
  }

  // Cache-first per asset statici locali, icone e Plotly CDN per uso completamente offline
  if (isSameOrigin || isPlotlyCdn || isFavicon) {
    event.respondWith(
      caches.match(req).then((cached) => {
        if (cached) return cached;
        return fetch(req).then((res) => {
          if (res && (res.status === 200 || res.type === 'opaque')) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(req, copy));
          }
          return res;
        }).catch(() => cached);
      })
    );
  }
});
"""
    (workspace / "sw.js").write_text(sw_js, encoding="utf-8")


def build_data_from_csv(offline: bool = False) -> dict:
    import pandas as pd

    df = pd.read_csv(CSV_PATH)
    df["datetime"] = pd.to_datetime(df["datetime"], utc=True)
    df["date_dt"] = pd.to_datetime(df["date"])
    df = df.sort_values("datetime").reset_index(drop=True)

    for col in ["shares", "price", "amount", "fee", "tax"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)

    filename_label = LABEL_PATH.read_text(encoding="utf-8").strip() if LABEL_PATH.exists() else CSV_PATH.name

    # Carica eventuali quotazioni precedenti per fallback sicuro
    prev_data = {}
    if OUT_JSON.exists():
        try:
            prev_data = json.loads(OUT_JSON.read_text(encoding="utf-8"))
        except Exception:
            prev_data = {}

    holdings = {}
    realized_pnl = 0.0
    total_deposits = 0.0
    total_withdrawals = 0.0
    total_dividends = 0.0
    total_interest = 0.0
    total_fees = 0.0
    total_taxes = 0.0
    stamp_duty_paid = 0.0
    total_buy_cash = 0.0
    total_sell_cash = 0.0

    closed_events = []
    passive_events = []

    asset_costs = {}
    cum_records = []
    buy_cum_dates = []
    buy_cum_vals = []
    running_buys = 0.0

    for _, row in df.iterrows():
        t_type = str(row["type"]).strip()
        amt = float(row["amount"])
        fee = abs(float(row["fee"]))
        tax = abs(float(row["tax"]))
        total_fees += fee
        total_taxes += tax

        dt_local = row["datetime"].tz_convert("Europe/Berlin").tz_localize(None)
        dt_iso = dt_local.strftime("%Y-%m-%d %H:%M")
        dt_fmt = dt_local.strftime("%d/%m/%Y %H:%M")
        ym_str = dt_local.strftime("%Y-%m")
        yr_int = int(dt_local.strftime("%Y"))

        if t_type in ["CUSTOMER_INPAYMENT", "TRANSFER_INBOUND", "TRANSFER_INSTANT_INBOUND"]:
            total_deposits += amt
        elif t_type in ["TRANSFER_OUTBOUND", "PAYOUT"]:
            total_withdrawals += abs(amt)
        elif t_type == "TAX_OPTIMIZATION":
            stamp_duty_paid += tax
        elif t_type == "INTEREST_PAYMENT":
            total_interest += amt
            passive_events.append(
                {
                    "date": dt_local.strftime("%d/%m/%Y"),
                    "ym": ym_str,
                    "kind": "INTEREST",
                    "symbol": "-",
                    "name": "Interessi Liquidità Trade Republic",
                    "gross": round(amt, 2),
                    "tax": round(tax, 2),
                    "net": round(max(0.0, amt - tax), 2),
                }
            )
        elif t_type == "DIVIDEND":
            total_dividends += amt
            sym = str(row["symbol"]).strip() if pd.notna(row["symbol"]) else "-"
            name = sanitize_text(str(row["name"]) if pd.notna(row["name"]) else sym)
            passive_events.append(
                {
                    "date": dt_local.strftime("%d/%m/%Y"),
                    "ym": ym_str,
                    "kind": "DIVIDEND",
                    "symbol": sym,
                    "name": name,
                    "gross": round(amt, 2),
                    "tax": round(tax, 2),
                    "net": round(max(0.0, amt - tax), 2),
                }
            )
        elif t_type == "BUY":
            sym = str(row["symbol"]).strip()
            shares = float(row["shares"])
            price = float(row["price"])
            buy_cost = abs(amt)
            total_buy_cash += buy_cost
            running_buys += buy_cost
            buy_cum_dates.append(dt_iso)
            buy_cum_vals.append(round(running_buys, 2))

            is_pac = "Savings plan" in str(row.get("description", ""))
            name = str(row["name"]) if pd.notna(row["name"]) and str(row["name"]).strip() else sym
            asset_class = str(row["asset_class"]) if pd.notna(row["asset_class"]) and str(row["asset_class"]).strip() else "OTHER"

            if sym not in holdings:
                holdings[sym] = {
                    "symbol": sym,
                    "name": name,
                    "asset_class": asset_class,
                    "shares": 0.0,
                    "total_cost": 0.0,
                    "spot_fees": 0.0,
                    "spot_count": 0,
                    "pac_count": 0,
                    "buy_events": [],
                }
            holdings[sym]["shares"] += shares
            holdings[sym]["total_cost"] += buy_cost
            if is_pac:
                holdings[sym]["pac_count"] += 1
            else:
                holdings[sym]["spot_count"] += 1
                holdings[sym]["spot_fees"] += fee

            current_pmc = holdings[sym]["total_cost"] / holdings[sym]["shares"] if holdings[sym]["shares"] > 0 else 0.0
            holdings[sym]["buy_events"].append(
                {
                    "date_iso": dt_iso,
                    "date_fmt": dt_fmt,
                    "shares": round(shares, 6),
                    "price": round(price, 4),
                    "amount": round(buy_cost, 2),
                    "fee": round(fee, 2),
                    "is_pac": is_pac,
                    "pmc_after": round(current_pmc, 4),
                    "cum_shares": round(holdings[sym]["shares"], 6),
                    "cum_invested": round(holdings[sym]["total_cost"], 2),
                }
            )

            if sym not in asset_costs:
                asset_costs[sym] = {"name": name, "shares": 0.0, "total_cost": 0.0}
            asset_costs[sym]["shares"] += shares
            asset_costs[sym]["total_cost"] += buy_cost
            snap = {"dt": dt_iso}
            for d in asset_costs.values():
                snap[d["name"]] = round(d["total_cost"], 2)
            cum_records.append(snap)

        elif t_type == "SELL":
            sym = str(row["symbol"]).strip()
            sell_shares = abs(float(row["shares"]))
            total_sell_cash += amt
            if sym in holdings and holdings[sym]["shares"] > 0:
                avg_cost = holdings[sym]["total_cost"] / holdings[sym]["shares"]
                cost_basis = avg_cost * sell_shares
                trade_pnl = amt - cost_basis - fee
                realized_pnl += trade_pnl
                closed_events.append(
                    {
                        "date": dt_local.strftime("%d/%m/%Y"),
                        "year": yr_int,
                        "symbol": sym,
                        "name": holdings[sym]["name"],
                        "type": "SELL",
                        "pnl": round(trade_pnl, 2),
                    }
                )
                holdings[sym]["shares"] -= sell_shares
                holdings[sym]["total_cost"] -= cost_basis
                if holdings[sym]["shares"] <= 1e-5:
                    holdings[sym]["shares"] = 0.0
                    holdings[sym]["total_cost"] = 0.0
            if sym in asset_costs and asset_costs[sym]["shares"] > 0:
                avg_c = asset_costs[sym]["total_cost"] / asset_costs[sym]["shares"]
                cb = avg_c * min(sell_shares, asset_costs[sym]["shares"])
                asset_costs[sym]["shares"] -= sell_shares
                asset_costs[sym]["total_cost"] = max(0.0, asset_costs[sym]["total_cost"] - cb)
                snap = {"dt": dt_iso}
                for d in asset_costs.values():
                    snap[d["name"]] = round(d["total_cost"], 2)
                cum_records.append(snap)

        elif t_type == "WARRANT_EXERCISE":
            sym = str(row["symbol"]).strip()
            if sym in holdings:
                holdings[sym]["shares"] = 0.0
                holdings[sym]["total_cost"] = 0.0
            if sym in asset_costs:
                asset_costs[sym]["shares"] = 0.0
                asset_costs[sym]["total_cost"] = 0.0
                snap = {"dt": dt_iso}
                for d in asset_costs.values():
                    snap[d["name"]] = round(d["total_cost"], 2)
                cum_records.append(snap)

    uninvested_cash = total_deposits + total_dividends + total_interest + total_sell_cash - total_buy_cash - total_withdrawals

    active_syms = [s for s, d in holdings.items() if d["shares"] > 0.0001]
    min_date_str = df["datetime"].min().strftime("%Y-%m-%d")

    prev_quotes = {
        h["symbol"]: {"price": h.get("live_price", 0.0), "change_pct": h.get("change_24h", 0.0)}
        for h in (prev_data.get("holdings") or [])
    }
    prev_histories = {
        h["symbol"]: h.get("history") or {"dates": [], "closes": []}
        for h in (prev_data.get("holdings") or [])
    }
    prev_benchmarks = prev_data.get("benchmarks") or {}
    prev_eur_usd = safe_float(prev_data.get("eur_usd"), 1.08)

    if offline:
        quotes = prev_quotes
        histories = prev_histories
        benchmarks = prev_benchmarks
        eur_usd = prev_eur_usd
        price_source = "Offline Cached Snapshot"
    else:
        quotes, histories, benchmarks, eur_usd, _ = fetch_quotes_and_benchmarks_free(
            active_symbols=active_syms,
            start_date=min_date_str,
            prev_quotes=prev_quotes,
            prev_histories=prev_histories,
            prev_benchmarks=prev_benchmarks,
            prev_eur_usd=prev_eur_usd,
        )
        price_source = "Yahoo Finance Public Chart API"

    active_holdings = []
    total_market_value = 0.0
    total_invested_capital = 0.0

    for sym in active_syms:
        data = holdings[sym]
        shares = data["shares"]
        total_cost = data["total_cost"]
        pmc = total_cost / shares
        total_invested_capital += total_cost

        q = quotes.get(sym, {})
        live_price = safe_float(q.get("price"), 0.0)
        if live_price <= 0:
            live_price = data["buy_events"][-1]["price"] if data["buy_events"] else pmc

        market_val = shares * live_price
        total_market_value += market_val
        unrealized_pnl = market_val - total_cost
        unrealized_pnl_pct = (unrealized_pnl / total_cost * 100.0) if total_cost > 0 else 0.0

        hist = histories.get(sym, {"dates": [], "closes": []})
        ev_list = data["buy_events"]
        value_curve = rebuild_value_curve(ev_list, hist, total_cost, market_val)

        active_holdings.append(
            {
                "symbol": sym,
                "name": data["name"],
                "asset_class": data["asset_class"],
                "logo": ASSET_LOGOS.get(sym, "https://www.google.com/s2/favicons?domain=traderepublic.com&sz=128"),
                "shares": round(shares, 6),
                "pmc": round(pmc, 4),
                "live_price": round(live_price, 4),
                "total_cost": round(total_cost, 2),
                "market_value": round(market_val, 2),
                "unrealized_pnl": round(unrealized_pnl, 2),
                "unrealized_pnl_pct": round(unrealized_pnl_pct, 2),
                "change_24h": round(safe_float(q.get("change_pct"), 0.0), 2),
                "spot_fees": round(data["spot_fees"], 2),
                "spot_count": data["spot_count"],
                "pac_count": data["pac_count"],
                "buy_events": ev_list,
                "history": hist,
                "value_curve": value_curve,
            }
        )

    active_holdings.sort(key=lambda x: x["market_value"], reverse=True)
    for h in active_holdings:
        h["weight"] = round((h["market_value"] / total_market_value * 100.0), 2) if total_market_value > 0 else 0.0

    total_latent_pnl = total_market_value - total_invested_capital
    total_latent_pnl_pct = (total_latent_pnl / total_invested_capital * 100.0) if total_invested_capital > 0 else 0.0
    tr_pnl = total_latent_pnl + realized_pnl
    net_cash_profit = tr_pnl + total_dividends + total_interest - total_fees - total_taxes
    total_spot_fees = sum(d.get("spot_fees", 0.0) for d in holdings.values())
    total_spot_orders = sum(d.get("spot_count", 0) for d in holdings.values())

    # Stacked cumulative asset dataframe -> compact dict
    snap_df = pd.DataFrame(cum_records).fillna(0.0)
    stacked_dates = []
    stacked_series = {}
    if not snap_df.empty:
        snap_df = snap_df.drop_duplicates(subset=["dt"], keep="last").reset_index(drop=True)
        latest_vals = snap_df.iloc[-1].drop("dt")
        sorted_assets = latest_vals.sort_values(ascending=False).index.tolist()
        stacked_dates = snap_df["dt"].tolist()
        for a in sorted_assets:
            if snap_df[a].max() > 0:
                stacked_series[a] = [round(float(v), 2) for v in snap_df[a].tolist()]

    # Passive income (Tab 4 legacy + detailed)
    df_passive = df[df["type"].isin(["INTEREST_PAYMENT", "DIVIDEND"])].copy()
    passive_monthly = {}
    passive_rows = []
    for _, r in df_passive.iloc[::-1].iterrows():
        tipo = "Interessi Trade Republic" if r["type"] == "INTEREST_PAYMENT" else "Dividendi"
        mese = r["date_dt"].strftime("%Y-%m")
        gross_v = float(r["amount"])
        tax_v = abs(float(r["tax"]))
        net_v = max(0.0, gross_v - tax_v)
        passive_monthly.setdefault(mese, {"Interessi Trade Republic": 0.0, "Dividendi": 0.0})
        passive_monthly[mese][tipo] += net_v
        passive_rows.append(
            {
                "date": r["date_dt"].strftime("%d/%m/%Y"),
                "type": tipo,
                "name": sanitize_text(str(r.get("name", "-"))),
                "gross": round(gross_v, 2),
                "tax": round(tax_v, 2),
                "amount": round(net_v, 2),
            }
        )
    pm_months = sorted(passive_monthly.keys())

    # Full sanitized transactions log (Tab 6)
    transactions = []
    for _, r in df.iloc[::-1].iterrows():
        dt_local = r["datetime"].tz_convert("Europe/Berlin").tz_localize(None)
        transactions.append(
            {
                "date": dt_local.strftime("%d/%m/%Y %H:%M"),
                "type": str(r["type"]).strip(),
                "name": sanitize_text(str(r["name"]) if pd.notna(r["name"]) else "-"),
                "symbol": str(r["symbol"]).strip() if pd.notna(r["symbol"]) else "-",
                "shares": round(float(r["shares"]), 6),
                "price": round(float(r["price"]), 4),
                "amount": round(float(r["amount"]), 2),
                "fee": round(float(r["fee"]), 2),
                "tax": round(float(r["tax"]), 2),
                "description": sanitize_text(str(r["description"]) if pd.notna(r["description"]) else "-"),
            }
        )

    # Analisi Fiscale Italiana & Confronto Benchmark TWR
    fiscal = compute_fiscal_summary(
        holdings=active_holdings,
        closed_events=closed_events,
        passive_events=passive_events,
        stamp_duty_paid=stamp_duty_paid,
    )
    portfolio_perf, aligned_benchmarks = compute_portfolio_benchmark_series(active_holdings, benchmarks)

    return {
        "generated_at": datetime.now().strftime("%d/%m/%Y %H:%M"),
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "price_source": price_source,
        "filename_label": filename_label,
        "eur_usd": eur_usd,
        "repo": {"owner": REPO_OWNER, "name": REPO_NAME, "workflow": WORKFLOW_FILE},
        "kpis": {
            "total_market_value": round(total_market_value, 2),
            "total_invested_capital": round(total_invested_capital, 2),
            "uninvested_cash": round(uninvested_cash, 2),
            "total_latent_pnl": round(total_latent_pnl, 2),
            "total_latent_pnl_pct": round(total_latent_pnl_pct, 2),
            "realized_pnl": round(realized_pnl, 2),
            "total_dividends": round(total_dividends, 2),
            "total_interest": round(total_interest, 2),
            "tr_pnl": round(tr_pnl, 2),
            "net_cash_profit": round(net_cash_profit, 2),
            "total_fees": round(total_fees, 2),
            "total_taxes": round(total_taxes, 2),
            "total_spot_fees": round(total_spot_fees, 2),
            "total_spot_orders": int(total_spot_orders),
        },
        "holdings": active_holdings,
        "benchmarks": aligned_benchmarks,
        "portfolio_perf": portfolio_perf,
        "fiscal": fiscal,
        "closed_events": closed_events,
        "passive_events": passive_events,
        "stacked": {"dates": stacked_dates, "series": stacked_series},
        "buys_total": {"dates": buy_cum_dates, "values": buy_cum_vals},
        "passive": {
            "months": pm_months,
            "interest": [round(passive_monthly[m]["Interessi Trade Republic"], 2) for m in pm_months],
            "dividends": [round(passive_monthly[m]["Dividendi"], 2) for m in pm_months],
            "rows": passive_rows,
        },
        "transactions": transactions,
        "transaction_types": sorted(df["type"].dropna().astype(str).unique().tolist()),
    }


def ensure_enriched_json_data(data: dict) -> dict:
    """Garantisce che un `portfolio_data.json` caricato in modalità --from-json abbia tutte le sezioni."""
    holdings = data.get("holdings") or []
    benchmarks = data.get("benchmarks") or {}
    if "portfolio_perf" not in data or not data["portfolio_perf"].get("dates"):
        p_perf, aligned_b = compute_portfolio_benchmark_series(holdings, benchmarks)
        data["portfolio_perf"] = p_perf
        data["benchmarks"] = aligned_b
    if "fiscal" not in data or not data["fiscal"].get("holdings_tax"):
        closed_events = data.get("closed_events") or []
        passive_events = data.get("passive_events") or []
        stamp_duty = safe_float((data.get("fiscal") or {}).get("stamp_duty_paid"), 0.0)
        data["fiscal"] = compute_fiscal_summary(
            holdings=holdings,
            closed_events=closed_events,
            passive_events=passive_events,
            stamp_duty_paid=stamp_duty,
        )
    if "repo" not in data:
        data["repo"] = {"owner": REPO_OWNER, "name": REPO_NAME, "workflow": WORKFLOW_FILE}
    if "total_invested_capital" not in (data.get("kpis") or {}):
        data.setdefault("kpis", {})["total_invested_capital"] = round(
            sum(safe_float(h.get("total_cost")) for h in holdings), 2
        )
    return data


def render_html(data: dict) -> str:
    data = ensure_enriched_json_data(data)
    data_json = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    k = data["kpis"]
    f = data["fiscal"]

    lat_cls = "badge-pos" if k["total_latent_pnl"] >= 0 else "badge-neg"
    lat_sign = "+" if k["total_latent_pnl"] >= 0 else ""
    r_cls = "badge-pos" if k["realized_pnl"] >= 0 else "badge-neg"
    r_sign = "+" if k["realized_pnl"] >= 0 else ""
    tr_cls = "badge-pos" if k["tr_pnl"] >= 0 else "badge-neg"
    tr_sign = "+" if k["tr_pnl"] >= 0 else ""
    passive_net_total = f.get("total_passive_net", k["total_dividends"] + k["total_interest"])
    passive_tax_total = f.get("total_passive_tax", 0.0)
    zainetto_val = f.get("zainetto_fiscale_residuo", 0.0)
    actions_url = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/actions/workflows/{WORKFLOW_FILE}"

    return f"""<!DOCTYPE html>
<html lang="it" data-theme="dark">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
  <meta name="theme-color" content="#0d1117" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
  <meta name="apple-mobile-web-app-title" content="QuantumTrack" />
  <title>QuantumTrack • Trade Republic Portfolio Tracker</title>
  <link rel="manifest" href="./manifest.json" />
  <link rel="icon" type="image/png" sizes="192x192" href="./icons/icon-192.png" />
  <link rel="apple-touch-icon" href="./icons/icon-192.png" />
  <script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
  <style>
    :root[data-theme="dark"] {{
      --bg-app: #0d1117;
      --bg-sidebar: #161b22;
      --text-primary: #f0f6fc;
      --text-secondary: #8b949e;
      --card-bg: linear-gradient(135deg, rgba(22, 27, 34, 0.96) 0%, rgba(28, 33, 40, 0.98) 100%);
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
      --badge-warn-bg: rgba(210, 153, 34, 0.18);
      --badge-warn-color: #d29922;
      --tab-active: #58a6ff;
      --tab-active-bg: rgba(88, 166, 255, 0.10);
      --code-bg: #21262d;
      --code-color: #7ee787;
      --info-bg: rgba(255,255,255,0.04);
      --success-bg: rgba(46, 160, 67, 0.15);
      --success-border: rgba(63, 185, 80, 0.4);
      --success-color: #7ee787;
      --modal-backdrop: rgba(1, 4, 9, 0.72);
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
      --badge-warn-bg: rgba(154, 103, 0, 0.12);
      --badge-warn-color: #9a6700;
      --tab-active: #0969da;
      --tab-active-bg: rgba(9, 105, 218, 0.07);
      --code-bg: #eaeef2;
      --code-color: #0969da;
      --info-bg: rgba(0,0,0,0.03);
      --success-bg: rgba(26, 127, 55, 0.1);
      --success-border: rgba(26, 127, 55, 0.35);
      --success-color: #1a7f37;
      --modal-backdrop: rgba(31, 35, 40, 0.55);
    }}

    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{
      width: 100%;
      max-width: 100vw;
      overflow-x: hidden;
    }}
    body {{
      font-family: "Source Sans Pro", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background-color: var(--bg-app);
      color: var(--text-primary);
      display: flex;
      min-height: 100vh;
      line-height: 1.45;
    }}

    /* Sidebar */
    .sidebar {{
      width: 272px;
      min-width: 272px;
      background-color: var(--bg-sidebar);
      border-right: 1px solid var(--card-border);
      padding: 22px 18px;
      display: flex;
      flex-direction: column;
      gap: 14px;
      position: sticky;
      top: 0;
      height: 100vh;
      overflow-y: auto;
    }}
    .sidebar h2 {{ font-size: 1.45rem; font-weight: 700; display: flex; align-items: center; gap: 8px; }}
    .caption {{ font-size: 0.84rem; color: var(--text-secondary); line-height: 1.45; }}
    .divider {{ border: none; border-top: 1px solid var(--card-border); margin: 4px 0; }}

    .radio-group {{ display: flex; flex-direction: column; gap: 6px; margin-top: 6px; }}
    .radio-opt {{
      display: flex; align-items: center; gap: 8px; font-size: 0.9rem; cursor: pointer;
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
      font-size: 0.83rem;
      line-height: 1.45;
    }}
    code {{
      background-color: var(--code-bg);
      color: var(--code-color);
      border: 1px solid var(--card-border);
      padding: 2px 6px;
      border-radius: 5px;
      font-size: 0.86em;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      word-break: break-all;
    }}

    /* Main Content */
    .main {{
      flex: 1;
      min-width: 0;
      padding: 24px 32px 48px;
      max-width: 100%;
    }}
    .top-header {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 16px;
      flex-wrap: wrap;
      margin-bottom: 18px;
    }}
    .main h2.page-title {{ font-size: 1.65rem; font-weight: 700; margin-bottom: 4px; }}
    .subtext {{ color: var(--text-secondary); font-size: 0.92rem; margin-bottom: 16px; }}

    .header-actions {{
      display: flex;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
    }}
    .btn-primary {{
      background: var(--primary-grad);
      color: #ffffff;
      border: 1px solid var(--primary-border);
      border-radius: 9px;
      padding: 9px 15px;
      font-size: 0.88rem;
      font-weight: 600;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 7px;
      text-decoration: none;
      transition: transform 0.12s, opacity 0.15s;
    }}
    .btn-primary:hover {{ opacity: 0.93; transform: translateY(-1px); }}
    .btn-secondary {{
      background: var(--btn-bg);
      color: var(--text-primary);
      border: 1px solid var(--card-border);
      border-radius: 9px;
      padding: 8px 13px;
      font-size: 0.86rem;
      font-weight: 600;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      text-decoration: none;
      transition: border-color 0.15s, background 0.15s;
    }}
    .btn-secondary:hover {{ border-color: var(--tab-active); background: var(--btn-hover); }}

    /* Grid cards - strict min-width:0 to avoid mobile horizontal overflow */
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(5, minmax(0, 1fr));
      gap: 12px;
      margin-bottom: 24px;
    }}
    .kpi-card, .metric-box, .chart-box, .panel-card {{
      min-width: 0;
    }}
    .kpi-card {{
      background: var(--card-bg);
      border: 1px solid var(--card-border);
      border-radius: 12px;
      padding: 16px 16px;
      box-shadow: var(--card-shadow);
    }}
    .kpi-label {{
      font-size: 0.74rem;
      text-transform: uppercase;
      letter-spacing: 0.07em;
      color: var(--text-secondary);
      font-weight: 600;
      margin-bottom: 7px;
    }}
    .kpi-value {{
      font-size: 1.52rem;
      font-weight: 700;
      color: var(--text-primary);
      margin-bottom: 6px;
      line-height: 1.2;
      font-variant-numeric: tabular-nums;
      word-break: break-word;
    }}
    .kpi-sub {{ font-size: 0.8rem; font-weight: 500; }}

    .badge-pos {{ color: var(--badge-pos-color); background: var(--badge-pos-bg); padding: 3px 8px; border-radius: 6px; font-weight: 600; display: inline-block; }}
    .badge-neg {{ color: var(--badge-neg-color); background: var(--badge-neg-bg); padding: 3px 8px; border-radius: 6px; font-weight: 600; display: inline-block; }}
    .badge-neutral {{ color: var(--badge-neutral-color); background: var(--badge-neutral-bg); padding: 3px 8px; border-radius: 6px; font-weight: 600; display: inline-block; }}
    .badge-warn {{ color: var(--badge-warn-color); background: var(--badge-warn-bg); padding: 3px 8px; border-radius: 6px; font-weight: 600; display: inline-block; }}

    /* Tabs */
    .tabs-bar {{
      display: flex;
      gap: 6px;
      border-bottom: 1px solid var(--card-border);
      margin-bottom: 20px;
      overflow-x: auto;
      -webkit-overflow-scrolling: touch;
      scrollbar-width: thin;
      padding-bottom: 2px;
    }}
    .tab-btn {{
      background: transparent;
      border: none;
      border-bottom: 2px solid transparent;
      border-radius: 8px 8px 0 0;
      padding: 10px 14px;
      font-size: 0.89rem;
      font-weight: 600;
      color: var(--text-secondary);
      cursor: pointer;
      white-space: nowrap;
      flex-shrink: 0;
      transition: all 0.15s;
    }}
    .tab-btn:hover {{ color: var(--text-primary); background: var(--tab-active-bg); }}
    .tab-btn.active {{
      color: var(--tab-active);
      border-bottom-color: var(--tab-active);
      background: var(--tab-active-bg);
    }}
    .tab-pane {{ display: none; min-width: 0; }}
    .tab-pane.active {{ display: block; }}

    /* Layouts */
    .pmc-layout {{
      display: grid;
      grid-template-columns: 300px minmax(0, 1fr);
      gap: 22px;
      align-items: start;
    }}
    .pmc-layout > div {{ min-width: 0; }}
    .asset-list {{ display: flex; flex-direction: column; gap: 9px; }}
    .asset-row {{ display: flex; align-items: center; gap: 9px; min-width: 0; }}
    .asset-logo {{
      width: 34px; height: 34px; border-radius: 6px; background: #fff; padding: 2px;
      border: 1px solid var(--card-border); flex-shrink: 0;
    }}
    .asset-btn {{
      flex: 1;
      min-width: 0;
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
    .asset-btn .a-name {{ font-weight: 600; font-size: 0.89rem; display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
    .asset-btn .a-meta {{ font-size: 0.79rem; opacity: 0.92; margin-top: 2px; display: block; }}

    .detail-header {{ display: flex; align-items: center; gap: 13px; margin-bottom: 14px; }}
    .detail-header img {{
      width: 42px; height: 42px; border-radius: 9px; border: 1px solid var(--card-border);
      background: #fff; padding: 3px; box-shadow: var(--card-shadow); flex-shrink: 0;
    }}
    .metrics-6 {{
      display: grid;
      grid-template-columns: repeat(6, minmax(0, 1fr));
      gap: 10px;
      margin-bottom: 16px;
    }}
    .metrics-4 {{
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 12px;
      margin-bottom: 18px;
    }}
    .metric-box {{
      background: var(--card-bg);
      border: 1px solid var(--card-border);
      border-radius: 10px;
      padding: 12px 14px;
      box-shadow: var(--card-shadow);
    }}
    .metric-label {{ font-size: 0.76rem; color: var(--text-secondary); font-weight: 600; margin-bottom: 4px; }}
    .metric-val {{ font-size: 1.2rem; font-weight: 700; font-variant-numeric: tabular-nums; }}
    .metric-delta {{ font-size: 0.77rem; margin-top: 3px; font-weight: 600; }}

    .chart-box {{
      background: var(--card-solid);
      border: 1px solid var(--card-border);
      border-radius: 12px;
      padding: 10px;
      margin-bottom: 16px;
      overflow: hidden;
    }}
    .chart-el {{
      width: 100%;
      min-width: 0;
    }}
    .panel-card {{
      background: var(--card-bg);
      border: 1px solid var(--card-border);
      border-radius: 12px;
      padding: 18px;
      margin-bottom: 18px;
      box-shadow: var(--card-shadow);
    }}
    .two-col {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin-bottom: 18px; }}
    .two-col > * {{ min-width: 0; }}

    /* Expander & Tables */
    details.expander {{
      background: var(--card-solid);
      border: 1px solid var(--card-border);
      border-radius: 10px;
      padding: 12px 16px;
      margin-top: 8px;
    }}
    details.expander summary {{ cursor: pointer; font-weight: 600; font-size: 0.92rem; }}
    .table-wrap {{
      overflow-x: auto;
      -webkit-overflow-scrolling: touch;
      margin-top: 10px;
      border: 1px solid var(--card-border);
      border-radius: 9px;
      background: var(--card-solid);
      max-width: 100%;
    }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.85rem; }}
    th {{
      text-align: left; padding: 10px 11px; color: var(--text-secondary);
      border-bottom: 1px solid var(--card-border); font-weight: 600; white-space: nowrap;
    }}
    td {{
      padding: 9px 11px; border-bottom: 1px solid var(--card-border);
      white-space: nowrap; font-variant-numeric: tabular-nums;
    }}
    tr:last-child td {{ border-bottom: none; }}

    /* Controls & Sliders */
    select, input[type="text"], input[type="number"], input[type="password"] {{
      background: var(--input-bg);
      color: var(--text-primary);
      border: 1px solid var(--card-border);
      border-radius: 8px;
      padding: 8px 11px;
      font-size: 0.89rem;
      outline: none;
    }}
    select:focus, input[type="text"]:focus, input[type="number"]:focus, input[type="password"]:focus {{
      border-color: var(--tab-active);
    }}
    input[type="range"] {{
      width: 100%;
      accent-color: var(--tab-active);
      cursor: pointer;
    }}
    .slider-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 16px;
      margin-bottom: 16px;
    }}
    .slider-item {{
      background: var(--info-bg);
      border: 1px solid var(--card-border);
      border-radius: 10px;
      padding: 12px 14px;
      min-width: 0;
    }}
    .slider-head {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      margin-bottom: 8px;
      font-size: 0.86rem;
      font-weight: 600;
    }}
    .slider-val {{
      color: var(--tab-active);
      font-weight: 700;
      font-variant-numeric: tabular-nums;
    }}

    .bench-toggles {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 14px;
    }}
    .info-box {{
      padding: 10px 14px; border-radius: 8px; background: var(--info-bg);
      border: 1px solid var(--card-border); font-size: 0.85rem; color: var(--text-secondary);
      line-height: 1.5;
    }}
    .mode-radios {{ display: flex; flex-wrap: wrap; gap: 14px; margin: 10px 0 14px; }}
    .filter-chips {{ display: flex; flex-wrap: wrap; gap: 7px; margin-bottom: 12px; }}
    .chip {{
      padding: 5px 11px; border-radius: 999px; font-size: 0.8rem; font-weight: 600;
      border: 1px solid var(--card-border); background: var(--btn-bg); color: var(--text-secondary); cursor: pointer;
      transition: all 0.12s;
    }}
    .chip:hover {{ border-color: var(--tab-active); color: var(--text-primary); }}
    .chip.active {{ background: var(--tab-active-bg); color: var(--tab-active); border-color: var(--tab-active); }}

    .tax-toggle-btn {{
      padding: 4px 10px;
      border-radius: 999px;
      border: 1px solid var(--card-border);
      font-size: 0.78rem;
      font-weight: 700;
      cursor: pointer;
      transition: all 0.12s;
    }}
    .tax-toggle-btn.rate-125 {{
      background: var(--badge-pos-bg);
      color: var(--badge-pos-color);
      border-color: var(--badge-pos-color);
    }}
    .tax-toggle-btn.rate-26 {{
      background: var(--badge-warn-bg);
      color: var(--badge-warn-color);
      border-color: var(--badge-warn-color);
    }}

    .rebal-controls {{
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      align-items: flex-end;
      margin-bottom: 14px;
    }}
    .weight-input {{
      width: 78px;
      text-align: right;
      padding: 5px 8px;
      font-variant-numeric: tabular-nums;
    }}

    /* Modal Cloud Update */
    .modal-overlay {{
      position: fixed;
      inset: 0;
      background: var(--modal-backdrop);
      display: none;
      align-items: center;
      justify-content: center;
      z-index: 1000;
      padding: 16px;
    }}
    .modal-overlay.open {{ display: flex; }}
    .modal-box {{
      background: var(--card-solid);
      border: 1px solid var(--card-border);
      border-radius: 14px;
      width: 100%;
      max-width: 520px;
      max-height: 90vh;
      overflow-y: auto;
      padding: 22px;
      box-shadow: 0 20px 50px rgba(0,0,0,0.55);
    }}
    .modal-header {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 12px;
    }}
    .modal-close {{
      background: transparent;
      border: 1px solid var(--card-border);
      color: var(--text-secondary);
      border-radius: 8px;
      width: 32px;
      height: 32px;
      font-size: 1.1rem;
      cursor: pointer;
    }}
    .modal-close:hover {{ color: var(--text-primary); border-color: var(--tab-active); }}

    @media (max-width: 1180px) {{
      .kpi-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .metrics-6 {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
      .pmc-layout {{ grid-template-columns: minmax(0, 1fr); }}
    }}
    @media (max-width: 820px) {{
      body {{ flex-direction: column; }}
      .sidebar {{
        width: 100%;
        min-width: 0;
        height: auto;
        position: static;
        border-right: none;
        border-bottom: 1px solid var(--card-border);
        padding: 16px;
      }}
      .main {{ padding: 16px 14px 36px; }}
      .kpi-grid, .two-col, .metrics-4, .slider-grid {{ grid-template-columns: minmax(0, 1fr); }}
      .metrics-6 {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .kpi-value {{ font-size: 1.38rem; }}
      .main h2.page-title {{ font-size: 1.35rem; }}
    }}
  </style>
</head>
<body>
  <!-- SIDEBAR -->
  <aside class="sidebar">
    <div>
      <h2>📊 QuantumTrack</h2>
      <div class="caption">Trade Republic Portfolio Intelligence • PWA</div>
    </div>
    <hr class="divider" />
    <div>
      <div style="font-size:0.86rem;font-weight:600;margin-bottom:4px;">🎨 Tema Interfaccia</div>
      <div class="radio-group">
        <label class="radio-opt"><input type="radio" name="theme" value="dark" checked onchange="setTheme('dark')" /> 🌙 Scuro (Dark)</label>
        <label class="radio-opt"><input type="radio" name="theme" value="light" onchange="setTheme('light')" /> ☀️ Chiaro (Light)</label>
      </div>
    </div>
    <hr class="divider" />
    <div class="status-box">
      File attivo: <code>{data['filename_label']}</code><br/>
      <span style="font-size:0.78rem;opacity:0.92;">Quotazioni: <b>{data['generated_at']}</b></span><br/>
      <span style="font-size:0.76rem;opacity:0.85;">Auto-update Cloud: Lun–Ven 19:30 UTC</span>
    </div>
    <button class="btn-primary" style="width:100%;justify-content:center;" onclick="openRefreshModal()">🔄 Aggiorna Quotazioni</button>
    <div id="pwaInstallBox" style="display:none;">
      <button id="pwaInstallBtn" class="btn-secondary" style="width:100%;justify-content:center;">📲 Installa App PWA</button>
    </div>
    <hr class="divider" />
    <div class="caption">
      Feed gratuito Yahoo Finance / Tradegate / LSX.<br/>
      Cambio EUR/USD: <b>{data['eur_usd']}</b><br/>
      PWA offline attiva • IBAN e dati personali oscurati.
    </div>
  </aside>

  <!-- MAIN CONTENT -->
  <main class="main">
    <div class="top-header">
      <div>
        <h2 class="page-title">📊 Dashboard Portafoglio Trade Republic</h2>
        <p class="subtext" style="margin-bottom:0;">Quotazioni aggiornate automaticamente in Cloud (GitHub Actions) • Fiscalità Italiana &amp; PAC Intelligence.</p>
      </div>
      <div class="header-actions">
        <span class="badge-neutral" title="Ultimo aggiornamento quotazioni">🕒 {data['generated_at']}</span>
        <button class="btn-primary" onclick="openRefreshModal()">🔄 Aggiorna Quotazioni</button>
      </div>
    </div>

    <!-- 5 KPI CARDS -->
    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">Valore Titoli (Investimenti)</div>
        <div class="kpi-value">{k['total_market_value']:,.2f} €</div>
        <div class="kpi-sub"><span class="badge-neutral">Liquidità: {k['uninvested_cash']:,.2f} €</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">P&amp;L Latente (Lordo / Netto)</div>
        <div class="kpi-value">{lat_sign}{k['total_latent_pnl']:,.2f} €</div>
        <div class="kpi-sub">
          <span class="{lat_cls}">{lat_sign}{k['total_latent_pnl_pct']:.2f}%</span>
          <span id="kpiNetLatentSub" style="margin-left:6px;color:var(--text-secondary);font-size:0.78rem;">Netto: {f['net_unrealized_pnl']:+,.2f} €</span>
        </div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">P&amp;L Realizzato &amp; Zainetto</div>
        <div class="kpi-value">{r_sign}{k['realized_pnl']:,.2f} €</div>
        <div class="kpi-sub"><span class="{r_cls}">Zainetto: {zainetto_val:,.2f} €</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Rendita Passiva Netta</div>
        <div class="kpi-value">{passive_net_total:,.2f} €</div>
        <div class="kpi-sub"><span class="badge-pos">Div Net: {f['dividends_net']:.2f}€ | Int Net: {f['interest_net']:.2f}€</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">P&amp;L Portafoglio (Trade Republic)</div>
        <div class="kpi-value">{tr_sign}{k['tr_pnl']:,.2f} €</div>
        <div class="kpi-sub"><span class="{tr_cls}">Netto cassa: {k['net_cash_profit']:+,.2f}€ (Ritenute: -{passive_tax_total:.2f}€)</span></div>
      </div>
    </div>

    <!-- TABS NAVIGATION -->
    <div class="tabs-bar" role="tablist">
      <button class="tab-btn active" onclick="openTab('tab1', this)">📈 Analisi PMC &amp; PAC</button>
      <button class="tab-btn" onclick="openTab('tab2', this)">🌐 Benchmark vs Portafoglio</button>
      <button class="tab-btn" onclick="openTab('tab3', this)">🥧 Allocation &amp; Ribilanciamento</button>
      <button class="tab-btn" onclick="openTab('tab4', this)">🇮🇹 Fiscale &amp; Dividendi Netti</button>
      <button class="tab-btn" onclick="openTab('tab5', this)">🚀 Simulatore PAC</button>
      <button class="tab-btn" onclick="openTab('tab6', this)">📋 Registro Transazioni</button>
    </div>

    <!-- TAB 1: ANALISI PMC -->
    <section id="tab1" class="tab-pane active">
      <h3 style="margin-bottom:4px;">🎯 Analisi PMC &amp; Storico Acquisti</h3>
      <p class="subtext">Seleziona una risorsa dalla colonna a sinistra per analizzare il Prezzo Medio di Carico e l'effetto PAC.</p>
      <div class="pmc-layout">
        <div>
          <h4 style="margin-bottom:10px;">📂 Risorse in Portafoglio</h4>
          <div id="assetList" class="asset-list"></div>
        </div>
        <div>
          <div id="assetDetailHeader" class="detail-header"></div>
          <div id="assetMetrics" class="metrics-6"></div>
          <div class="chart-box"><div id="chartPmc" class="chart-el" style="height:380px;"></div></div>
          <div class="chart-box"><div id="chartVal" class="chart-el" style="height:330px;"></div></div>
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

    <!-- TAB 2: CONFRONTO VS BENCHMARK & CUMULATIVO -->
    <section id="tab2" class="tab-pane">
      <h3 style="margin-bottom:4px;">🌐 Confronto Performance: Portafoglio (TWR) vs MSCI World &amp; S&amp;P 500</h3>
      <p class="subtext">Rendimento Time-Weighted (Base 100, depurato dai versamenti PAC) sovrapposto ai principali indici sul medesimo periodo.</p>
      <div id="benchKpis" class="metrics-4"></div>
      <div class="bench-toggles" id="benchToggles"></div>
      <div class="chart-box"><div id="chartBench" class="chart-el" style="height:420px;"></div></div>
      <div id="benchDescBox" class="info-box" style="margin-bottom:18px;"></div>
      <hr class="divider" style="margin:20px 0;" />
      <h3 style="margin-bottom:4px;">📊 Evoluzione del Capitale Investito per Singolo Asset</h3>
      <p class="subtext" style="margin-bottom:8px;">Progressione temporale del capitale allocato su ciascuno strumento.</p>
      <div class="mode-radios">
        <label class="radio-opt"><input type="radio" name="capMode" value="stacked" checked onchange="renderCumChart()" /> Area Cumulativa Impilata</label>
        <label class="radio-opt"><input type="radio" name="capMode" value="lines" onchange="renderCumChart()" /> Confronto Linee Singoli Asset</label>
        <label class="radio-opt"><input type="radio" name="capMode" value="total" onchange="renderCumChart()" /> Totale Portafoglio Aggregato</label>
      </div>
      <div class="chart-box"><div id="chartCum" class="chart-el" style="height:400px;"></div></div>
    </section>

    <!-- TAB 3: ASSET ALLOCATION & RIBILANCIAMENTO SMART -->
    <section id="tab3" class="tab-pane">
      <h3 style="margin-bottom:14px;">🥧 Ripartizione del Portafoglio &amp; Pesi</h3>
      <div class="two-col">
        <div class="chart-box" style="margin:0;"><div id="chartPieClass" class="chart-el" style="height:360px;"></div></div>
        <div class="chart-box" style="margin:0;"><div id="chartPieInst" class="chart-el" style="height:360px;"></div></div>
      </div>

      <!-- RIBILANCIAMENTO SMART -->
      <div class="panel-card">
        <h3 style="margin-bottom:4px;">⚖️ Ribilanciamento Smart (Buy-Only, Zero Vendite)</h3>
        <p class="subtext" style="margin-bottom:14px;">Imposta i pesi target desiderati e il prossimo versamento mensile: QuantumTrack calcola gli euro esatti da acquistare per ogni strumento senza vendere nulla (zero eventi fiscali).</p>
        <div class="rebal-controls">
          <div>
            <label for="rebalDeposit" style="display:block;font-size:0.8rem;color:var(--text-secondary);margin-bottom:5px;font-weight:600;">Prossimo Versamento (€)</label>
            <input type="number" id="rebalDeposit" value="250" min="0" step="10" style="width:140px;font-weight:700;" oninput="renderRebalance()" />
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button class="chip" onclick="setRebalDeposit(100)">+100 €</button>
            <button class="chip" onclick="setRebalDeposit(250)">+250 €</button>
            <button class="chip" onclick="setRebalDeposit(500)">+500 €</button>
            <button class="chip" onclick="setRebalDeposit(1000)">+1.000 €</button>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-left:auto;">
            <button class="btn-secondary" onclick="applyRebalPreset('equal')">⚖️ Equipesato</button>
            <button class="btn-secondary" onclick="applyRebalPreset('core_etf')">🌍 Core ETF 70/30</button>
            <button class="btn-secondary" onclick="applyRebalPreset('current')">🎯 Pesi Attuali</button>
          </div>
        </div>
        <div id="rebalSumStatus" class="info-box" style="margin-bottom:12px;"></div>
        <div class="table-wrap">
          <table id="rebalTable">
            <thead>
              <tr>
                <th>Strumento</th>
                <th>Valore Attuale</th>
                <th>Peso Attuale</th>
                <th>Peso Target (%)</th>
                <th>🛒 Acquista (€)</th>
                <th>Quote Stimate</th>
                <th>Nuovo Peso</th>
                <th>Scostamento</th>
              </tr>
            </thead>
            <tbody></tbody>
          </table>
        </div>
        <div class="chart-box" style="margin-top:14px;margin-bottom:0;"><div id="chartRebal" class="chart-el" style="height:320px;"></div></div>
      </div>

      <h4 style="margin-bottom:8px;">Riepilogo Dettagliato delle Posizioni Aperte</h4>
      <div class="table-wrap"><table id="holdingsTable"><thead><tr>
        <th>Strumento</th><th>Simbolo / ISIN</th><th>Classe</th><th>Peso (%)</th><th>Quote</th>
        <th>PMC (€)</th><th>Prezzo Live (€)</th><th>Totale Investito</th><th>Controvalore Attuale</th>
        <th>Commissioni Spot</th><th>P&amp;L Latente (€)</th><th>P&amp;L Latente (%)</th>
      </tr></thead><tbody></tbody></table></div>
    </section>

    <!-- TAB 4: ANALISI FISCALE ITALIANA & DIVIDENDI NETTI -->
    <section id="tab4" class="tab-pane">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:10px;">
        <div>
          <h3 style="margin-bottom:2px;">🇮🇹 Analisi Fiscale Italiana &amp; Calendario Dividendi Netti</h3>
          <p class="subtext" style="margin-bottom:0;">Classificazione 12,5% (Titoli di Stato White-List / ETF governativi / XEON) vs 26% (Azionario / ETF azionari / Crypto). Clicca sull'aliquota per personalizzarla.</p>
        </div>
        <button class="btn-secondary" onclick="resetTaxOverrides()">↩️ Ripristina Aliquote Default</button>
      </div>

      <div id="fiscalKpis" class="metrics-4"></div>

      <!-- Tabella classificazione fiscale per strumento -->
      <div class="panel-card">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:8px;">
          <h4>🧾 Classificazione Fiscale per Posizione (Modificabile)</h4>
          <span id="fiscalMixBadge" class="badge-neutral"></span>
        </div>
        <div class="table-wrap">
          <table id="fiscalHoldingsTable">
            <thead>
              <tr>
                <th>Strumento</th>
                <th>Classe</th>
                <th>Aliquota (Clicca per cambiare)</th>
                <th>Regime / Note</th>
                <th>Controvalore</th>
                <th>P&amp;L Lordo</th>
                <th>Imposta Stimata</th>
                <th>P&amp;L Netto Fiscale</th>
              </tr>
            </thead>
            <tbody></tbody>
          </table>
        </div>
      </div>

      <!-- Zainetto Fiscale & Bollo -->
      <div class="two-col">
        <div class="panel-card" style="margin-bottom:0;">
          <h4 style="margin-bottom:10px;">🎒 Zainetto Fiscale &amp; Operazioni Chiuse</h4>
          <div id="zainettoSummary" class="info-box" style="margin-bottom:10px;"></div>
          <div class="table-wrap">
            <table id="closedOpsTable">
              <thead><tr><th>Data</th><th>Strumento</th><th>Tipo</th><th>P&amp;L Realizzato</th><th>Scadenza Minus.</th></tr></thead>
              <tbody></tbody>
            </table>
          </div>
        </div>
        <div class="panel-card" style="margin-bottom:0;">
          <h4 style="margin-bottom:10px;">🏦 Riepilogo Imposte Pagate (CSV Trade Republic)</h4>
          <div id="taxPaidBreakdown" class="info-box"></div>
        </div>
      </div>

      <!-- Calendario Dividendi Netti Mese per Mese -->
      <div class="two-col" style="margin-top:16px;">
        <div class="chart-box" style="margin:0;"><div id="chartDivCalendar" class="chart-el" style="height:360px;"></div></div>
        <div class="chart-box" style="margin:0;"><div id="chartPassive" class="chart-el" style="height:360px;"></div></div>
      </div>

      <h4 style="margin-top:16px;margin-bottom:6px;">📒 Registro Dividendi &amp; Interessi (Lordo, Ritenute e Netto)</h4>
      <div class="table-wrap"><table id="passiveTable"><thead><tr>
        <th>Data</th><th>Tipo</th><th>Descrizione</th><th>Lordo (€)</th><th>Ritenuta Fiscale (€)</th><th>Netto Accreditato (€)</th>
      </tr></thead><tbody></tbody></table></div>
    </section>

    <!-- TAB 5: SIMULATORE PAC COMPOSTO -->
    <section id="tab5" class="tab-pane">
      <h3 style="margin-bottom:4px;">🚀 Simulatore PAC &amp; Interesse Composto (Lordo vs Netto Fiscale)</h3>
      <p class="subtext">Pre-compilato con il controvalore reale del tuo portafoglio. Modifica i parametri per proiettare versato, crescita composta e valore netto dopo la tassazione italiana.</p>

      <div class="panel-card">
        <div class="slider-grid">
          <div class="slider-item">
            <div class="slider-head">
              <span>💼 Capitale Iniziale (€)</span>
              <span class="slider-val" id="pacInitLbl">0 €</span>
            </div>
            <input type="range" id="pacInitRange" min="0" max="50000" step="100" oninput="syncPacInput('init', this.value)" />
            <div style="margin-top:8px;display:flex;gap:8px;align-items:center;">
              <input type="number" id="pacInitNum" min="0" step="50" style="width:130px;" oninput="syncPacRange('init', this.value)" />
              <button class="chip" onclick="resetPacToPortfolio()">Usa Portafoglio Reale</button>
            </div>
          </div>

          <div class="slider-item">
            <div class="slider-head">
              <span>📅 Versamento Mensile PAC (€)</span>
              <span class="slider-val" id="pacMonthlyLbl">250 €</span>
            </div>
            <input type="range" id="pacMonthlyRange" min="0" max="3000" step="25" value="250" oninput="syncPacInput('monthly', this.value)" />
            <div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap;">
              <input type="number" id="pacMonthlyNum" min="0" step="10" value="250" style="width:110px;" oninput="syncPacRange('monthly', this.value)" />
              <button class="chip" onclick="setPacMonthly(150)">150€</button>
              <button class="chip" onclick="setPacMonthly(300)">300€</button>
              <button class="chip" onclick="setPacMonthly(500)">500€</button>
            </div>
          </div>

          <div class="slider-item">
            <div class="slider-head">
              <span>⏳ Orizzonte Temporale (Anni)</span>
              <span class="slider-val" id="pacYearsLbl">15 anni</span>
            </div>
            <input type="range" id="pacYearsRange" min="1" max="40" step="1" value="15" oninput="syncPacInput('years', this.value)" />
            <div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap;">
              <button class="chip" onclick="setPacYears(5)">5 anni</button>
              <button class="chip" onclick="setPacYears(10)">10 anni</button>
              <button class="chip" onclick="setPacYears(15)">15 anni</button>
              <button class="chip" onclick="setPacYears(25)">25 anni</button>
            </div>
          </div>

          <div class="slider-item">
            <div class="slider-head">
              <span>📈 Rendimento Annuo Atteso (%)</span>
              <span class="slider-val" id="pacRateLbl">7,0%</span>
            </div>
            <input type="range" id="pacRateRange" min="1" max="15" step="0.5" value="7" oninput="syncPacInput('rate', this.value)" />
            <div style="margin-top:8px;display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
              <label style="font-size:0.8rem;color:var(--text-secondary);">Aliquota Fiscale Finale:</label>
              <select id="pacTaxMode" onchange="renderPacSimulator()" style="padding:5px 8px;font-size:0.82rem;">
                <option value="portfolio">Aliquota Media Portafoglio</option>
                <option value="26">26% Ordinaria (Azionario/ETF)</option>
                <option value="12.5">12,5% White-List (Titoli di Stato)</option>
              </select>
            </div>
          </div>
        </div>

        <div id="pacKpis" class="metrics-4"></div>
        <div class="chart-box" style="margin-bottom:14px;"><div id="chartPac" class="chart-el" style="height:390px;"></div></div>
        <div class="table-wrap">
          <table id="pacMilestonesTable">
            <thead><tr><th>Anno</th><th>Capitale Versato</th><th>Interessi Composti Lordi</th><th>Montante Lordo</th><th>Imposta Stimata</th><th>Valore Netto Fiscale</th></tr></thead>
            <tbody></tbody>
          </table>
        </div>
      </div>
    </section>

    <!-- TAB 6: REGISTRO TRANSAZIONI -->
    <section id="tab6" class="tab-pane">
      <h3 style="margin-bottom:12px;">📋 Registro Completo delle Operazioni</h3>
      <div id="typeChips" class="filter-chips"></div>
      <input type="text" id="txSearch" placeholder="Cerca per strumento, descrizione o ISIN..." style="width:100%;max-width:460px;margin-bottom:10px;" oninput="renderTransactions()" />
      <div class="table-wrap" style="max-height:520px;overflow-y:auto;"><table id="txTable"><thead><tr>
        <th>Data</th><th>Tipo</th><th>Strumento</th><th>Simbolo / ISIN</th><th>Quote</th>
        <th>Prezzo (€)</th><th>Importo (€)</th><th>Commissioni (€)</th><th>Descrizione</th>
      </tr></thead><tbody></tbody></table></div>
      <button class="btn-secondary" style="margin-top:14px;" onclick="downloadFilteredCsv()">Scarica Dati Filtrati in CSV 📥</button>
    </section>
  </main>

  <!-- MODAL AGGIORNA QUOTAZIONI (GITHUB ACTIONS) -->
  <div id="refreshModal" class="modal-overlay" onclick="if(event.target===this) closeRefreshModal()">
    <div class="modal-box">
      <div class="modal-header">
        <h3 style="font-size:1.15rem;">🔄 Aggiorna Quotazioni Cloud</h3>
        <button class="modal-close" onclick="closeRefreshModal()" aria-label="Chiudi">×</button>
      </div>
      <div class="info-box" style="margin-bottom:14px;">
        Le quotazioni e i benchmark (<b>MSCI World</b>, <b>S&amp;P 500</b>, <b>NASDAQ-100</b>, <b>SMH</b>) si aggiornano automaticamente ogni giorno feriale (<b>Lun–Ven alle 19:30 UTC</b>) tramite <b>GitHub Actions</b>, anche a Mac spento.<br/><br/>
        Ultimo snapshot pubblicato: <b>{data['generated_at']}</b>
      </div>

      <div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:16px;">
        <a class="btn-primary" href="{actions_url}" target="_blank" rel="noopener noreferrer">🚀 Apri GitHub Actions (Run Workflow)</a>
        <button class="btn-secondary" onclick="window.location.reload()">↻ Ricarica Dashboard</button>
      </div>

      <hr class="divider" style="margin:14px 0;" />
      <div style="font-size:0.88rem;font-weight:600;margin-bottom:6px;">⚡ Avvio Diretto 1-Click (Opzionale via GitHub PAT)</div>
      <p class="caption" style="margin-bottom:10px;">
        Se vuoi lanciare <code>workflow_dispatch</code> direttamente da questa schermata senza aprire GitHub, inserisci un Fine-Grained Token con permesso <code>Actions: Read &amp; Write</code> sul repo <code>{REPO_OWNER}/{REPO_NAME}</code>. Il token resta salvato solo nel tuo browser locale.
      </p>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
        <input type="password" id="ghPatInput" placeholder="github_pat_..." style="flex:1;min-width:200px;" />
        <button class="btn-primary" id="ghDispatchBtn" onclick="triggerCloudUpdate()">⚡ Avvia Ora</button>
        <button class="btn-secondary" onclick="clearGhPat()" title="Rimuovi token dal browser">🗑️</button>
      </div>
      <div id="ghDispatchStatus" class="caption"></div>
    </div>
  </div>

  <script>
    const DATA = {data_json};
    let currentTheme = localStorage.getItem('qt_theme') || 'dark';
    let selectedSymbol = DATA.holdings.length ? DATA.holdings[0].symbol : null;
    let activeTypes = new Set(DATA.transaction_types || []);
    let selectedBenchmarks = new Set(['MSCI World (URTH)', 'S&P 500 (^GSPC)']);
    let taxOverrides = loadJsonStorage('qt_tax_overrides', {{}});
    let rebalTargets = {{}};
    let pacInitialized = false;
    let deferredInstallPrompt = null;

    const PLOTLY_CFG = {{ scrollZoom: false, displayModeBar: 'hover', displaylogo: false, responsive: true }};
    const BENCH_DESC = {{
      "MSCI World (URTH)": "🌍 <b>MSCI World:</b> Azionario globale dei 23 Paesi sviluppati (oltre 1.400 aziende).",
      "S&P 500 (^GSPC)": "🇺🇸 <b>S&amp;P 500:</b> Le 500 maggiori aziende quotate a Wall Street.",
      "NASDAQ-100 (^NDX)": "💻 <b>NASDAQ-100:</b> Le 100 maggiori società tecnologiche e growth (ASML, NVIDIA, Big Tech).",
      "Semiconductor Sector (SMH)": "⚡ <b>Semiconduttori:</b> Indice globale puro del settore chip (VanEck Semiconductor)."
    }};

    function loadJsonStorage(key, fallback) {{
      try {{
        const raw = localStorage.getItem(key);
        return raw ? JSON.parse(raw) : fallback;
      }} catch (e) {{
        return fallback;
      }}
    }}

    function saveJsonStorage(key, obj) {{
      try {{ localStorage.setItem(key, JSON.stringify(obj)); }} catch (e) {{}}
    }}

    function themeColors() {{
      const d = currentTheme === 'dark';
      return {{
        isDark: d,
        text: d ? '#f0f6fc' : '#1f2328',
        sec: d ? '#8b949e' : '#57606a',
        plotBg: d ? 'rgba(22, 27, 34, 0.55)' : '#ffffff',
        grid: d ? '#30363d' : '#e1e4e8',
        lineMarket: d ? '#8b949e' : '#57606a',
        linePmc: d ? '#58a6ff' : '#0969da',
        pac: d ? '#3fb950' : '#1a7f37',
        neg: d ? '#f85149' : '#cf222e',
        man: d ? '#bc8cff' : '#8250df',
        bench: d ? '#d29922' : '#9a6700',
        bench2: d ? '#a371f7' : '#8250df',
        bench3: d ? '#56d4dd' : '#0550ae',
        capLine: d ? '#238636' : '#1a7f37',
        capFill: d ? 'rgba(35, 134, 54, 0.25)' : 'rgba(26, 127, 55, 0.15)',
        hoverBg: d ? '#1c2128' : '#ffffff',
        palette: d
          ? ['#388bfd','#2ea043','#f0883e','#a371f7','#f778ba','#56d4dd','#d29922','#bc8cff','#58a6ff','#3fb950']
          : ['#0969da','#1a7f37','#bc4c00','#8250df','#bf3989','#1f883d','#9a6700','#6e40c9','#0550ae','#116329']
      }};
    }}

    const fmtEur = (n) => Number(n || 0).toLocaleString('it-IT', {{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}) + ' €';
    const fmtSignEur = (n) => (Number(n || 0) >= 0 ? '+' : '') + fmtEur(n);
    const fmtPct = (n) => (Number(n || 0) >= 0 ? '+' : '') + Number(n || 0).toFixed(2) + '%';
    const isMobile = () => window.innerWidth <= 760;

    function setTheme(mode) {{
      currentTheme = mode;
      document.documentElement.setAttribute('data-theme', mode);
      try {{ localStorage.setItem('qt_theme', mode); }} catch (e) {{}}
      document.querySelectorAll('input[name="theme"]').forEach(r => {{ r.checked = (r.value === mode); }});
      renderAllCharts();
    }}

    function openTab(tabId, btn) {{
      document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      document.getElementById(tabId).classList.add('active');
      if (btn) btn.classList.add('active');
      setTimeout(() => {{
        renderActiveTab(tabId);
        window.dispatchEvent(new Event('resize'));
      }}, 35);
    }}

    function renderActiveTab(tabId) {{
      if (tabId === 'tab1') renderTab1Detail();
      else if (tabId === 'tab2') renderTab2();
      else if (tabId === 'tab3') {{ renderTab3(); renderRebalance(); }}
      else if (tabId === 'tab4') renderTab4();
      else if (tabId === 'tab5') renderPacSimulator();
    }}

    /* ===================== TAB 1: ANALISI PMC ===================== */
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
      const mob = isMobile();
      const distPmc = h.pmc > 0 ? ((h.live_price - h.pmc) / h.pmc) * 100 : 0;

      document.getElementById('assetDetailHeader').innerHTML = `
        <img src="${{h.logo}}" alt="">
        <div>
          <h3 style="font-size:1.28rem;margin-bottom:2px;">${{h.name}}</h3>
          <span class="caption"><code>${{h.symbol}}</code> • ${{h.asset_class}}</span>
        </div>
      `;

      const spotLbl = h.spot_count > 0 ? `${{h.spot_count}} ordini spot` : '0€ (Solo PAC)';
      document.getElementById('assetMetrics').innerHTML = `
        <div class="metric-box"><div class="metric-label">Valore Totale</div><div class="metric-val">${{fmtEur(h.market_value)}}</div><div class="metric-delta" style="color:var(--text-secondary);">Investiti: ${{fmtEur(h.total_cost)}}</div></div>
        <div class="metric-box"><div class="metric-label">Quote Detenute</div><div class="metric-val">${{h.shares.toFixed(4)}}</div></div>
        <div class="metric-box"><div class="metric-label">Prezzo Medio (PMC)</div><div class="metric-val">${{fmtEur(h.pmc)}}</div><div class="metric-delta" style="color:${{distPmc>=0?c.pac:c.neg}};">Dist: ${{fmtPct(distPmc)}}</div></div>
        <div class="metric-box"><div class="metric-label">Prezzo Live</div><div class="metric-val">${{fmtEur(h.live_price)}}</div><div class="metric-delta" style="color:${{h.change_24h>=0?c.pac:c.neg}};">${{fmtPct(h.change_24h)}} (24h)</div></div>
        <div class="metric-box"><div class="metric-label">P&amp;L Strumento</div><div class="metric-val">${{fmtSignEur(h.unrealized_pnl)}}</div><div class="metric-delta" style="color:${{h.unrealized_pnl>=0?c.pac:c.neg}};">${{fmtPct(h.unrealized_pnl_pct)}}</div></div>
        <div class="metric-box"><div class="metric-label">Commissioni Spot</div><div class="metric-val">${{fmtEur(h.spot_fees)}}</div><div class="metric-delta" style="color:var(--text-secondary);">${{spotLbl}}</div></div>
      `;

      const traces1 = [];
      if (h.history && h.history.dates.length) {{
        traces1.push({{
          x: h.history.dates, y: h.history.closes, mode: 'lines', name: 'Mercato (€)',
          line: {{ color: c.lineMarket, width: 1.5, dash: 'dot' }}, opacity: 0.78,
          hovertemplate: 'Mercato: %{{y:.2f}} €<extra></extra>'
        }});
      }}
      traces1.push({{
        x: h.buy_events.map(e => e.date_iso), y: h.buy_events.map(e => e.pmc_after),
        mode: 'lines+markers', line: {{ color: c.linePmc, width: 3, shape: 'hv' }},
        marker: {{ size: 6, color: c.linePmc }}, name: 'PMC (€)',
        hovertemplate: 'PMC: %{{y:.2f}} €<extra></extra>'
      }});

      const pac = h.buy_events.filter(e => e.is_pac);
      const man = h.buy_events.filter(e => !e.is_pac);
      if (pac.length) {{
        traces1.push({{
          x: pac.map(e => e.date_iso), y: pac.map(e => e.price), mode: 'markers', name: 'PAC (0€ Fee)',
          marker: {{ symbol: 'triangle-up', size: 11, color: c.pac, line: {{ width: 1.5, color: '#fff' }} }},
          customdata: pac.map(e => [e.date_fmt, e.shares.toFixed(4), e.price.toFixed(2)+' €', e.amount.toFixed(2)+' €', e.pmc_after.toFixed(2)+' €', fmtEur(e.cum_invested)]),
          hovertemplate: '<b>🟢 PAC (0€ Fee)</b><br>📅 %{{customdata[0]}}<br>📦 Quote: <b>%{{customdata[1]}}</b><br>💶 Prezzo: <b>%{{customdata[2]}}</b><br>💰 Ordine: <b>%{{customdata[3]}}</b><br>📈 Cumulato: <b>%{{customdata[5]}}</b><br>🎯 Nuovo PMC: <b>%{{customdata[4]}}</b><extra></extra>'
        }});
      }}
      if (man.length) {{
        traces1.push({{
          x: man.map(e => e.date_iso), y: man.map(e => e.price), mode: 'markers', name: 'Spot (1€ Fee)',
          marker: {{ symbol: 'circle', size: 11, color: c.man, line: {{ width: 1.5, color: '#fff' }} }},
          customdata: man.map(e => [e.date_fmt, e.shares.toFixed(4), e.price.toFixed(2)+' €', e.amount.toFixed(2)+' €', e.pmc_after.toFixed(2)+' €', fmtEur(e.cum_invested)]),
          hovertemplate: '<b>🟣 Spot (Manuale)</b><br>📅 %{{customdata[0]}}<br>📦 Quote: <b>%{{customdata[1]}}</b><br>💶 Prezzo: <b>%{{customdata[2]}}</b><br>💰 Ordine: <b>%{{customdata[3]}}</b><br>📈 Cumulato: <b>%{{customdata[5]}}</b><br>🎯 Nuovo PMC: <b>%{{customdata[4]}}</b><extra></extra>'
        }});
      }}

      const refColor = h.live_price >= h.pmc ? c.pac : c.neg;
      Plotly.newPlot('chartPmc', traces1, {{
        paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: c.plotBg, font: {{ color: c.text, size: mob ? 11 : 12 }},
        title: {{ text: `1. Prezzo Mercato, PMC & Acquisti • ${{h.name}}`, font: {{ color: c.text, size: mob ? 12 : 14 }} }},
        xaxis: {{ gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        yaxis: {{ title: mob ? '' : 'Prezzo (€)', gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        shapes: [{{ type: 'line', xref: 'paper', x0: 0, x1: 1, y0: h.live_price, y1: h.live_price, line: {{ color: refColor, dash: 'dash', width: 1.8 }} }}],
        annotations: [{{ xref: 'paper', x: 1, y: h.live_price, text: `Live: ${{h.live_price.toFixed(2)}} €`, showarrow: false, xanchor: 'right', yanchor: 'top', font: {{ color: c.text, size: 11 }} }}],
        hovermode: 'closest', margin: {{ l: mob ? 42 : 56, r: 14, t: 54, b: mob ? 56 : 36 }},
        legend: {{ orientation: 'h', y: mob ? -0.22 : 1.09, x: 0.5, xanchor: 'center', font: {{ color: c.text, size: 10 }} }}
      }}, PLOTLY_CFG);

      Plotly.newPlot('chartVal', [
        {{
          x: h.value_curve.dates, y: h.value_curve.invested, mode: 'lines', line: {{ color: c.bench, width: 2, shape: 'hv' }},
          name: 'Investito (€)', hovertemplate: 'Investito: %{{y:,.2f}} €<extra></extra>'
        }},
        {{
          x: h.value_curve.dates, y: h.value_curve.market_val, mode: 'lines', line: {{ color: c.pac, width: 2.5 }},
          name: 'Controvalore (€)', hovertemplate: 'Controvalore: %{{y:,.2f}} €<extra></extra>'
        }}
      ], {{
        paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: c.plotBg, font: {{ color: c.text, size: mob ? 11 : 12 }},
        title: {{ text: `2. Capitale Investito vs Controvalore • ${{h.name}}`, font: {{ color: c.text, size: mob ? 12 : 14 }} }},
        xaxis: {{ gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        yaxis: {{ title: mob ? '' : 'Valore (€)', gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        hovermode: 'x unified', hoverlabel: {{ bgcolor: c.hoverBg, font: {{ color: c.text }} }},
        margin: {{ l: mob ? 44 : 56, r: 14, t: 50, b: mob ? 52 : 36 }},
        legend: {{ orientation: 'h', y: mob ? -0.22 : 1.09, x: 0.5, xanchor: 'center', font: {{ color: c.text, size: 10 }} }}
      }}, PLOTLY_CFG);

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

    /* ===================== TAB 2: BENCHMARK OVERLAY ===================== */
    function initBenchmarkToggles() {{
      const box = document.getElementById('benchToggles');
      box.innerHTML = '';
      Object.keys(DATA.benchmarks || {{}}).forEach(label => {{
        const btn = document.createElement('button');
        btn.className = 'chip' + (selectedBenchmarks.has(label) ? ' active' : '');
        btn.textContent = label;
        btn.onclick = () => {{
          if (selectedBenchmarks.has(label)) {{
            if (selectedBenchmarks.size > 1) selectedBenchmarks.delete(label);
          }} else {{
            selectedBenchmarks.add(label);
          }}
          initBenchmarkToggles();
          renderTab2();
        }};
        box.appendChild(btn);
      }});
    }}

    function renderTab2() {{
      const c = themeColors();
      const mob = isMobile();
      const pp = DATA.portfolio_perf || {{ dates: [], twr_base100: [], total_twr_pct: 0, start_date: '', end_date: '' }};
      const msci = (DATA.benchmarks || {{}})['MSCI World (URTH)'] || {{ return_pct: 0 }};
      const sp500 = (DATA.benchmarks || {{}})['S&P 500 (^GSPC)'] || {{ return_pct: 0 }};
      const alphaMsci = Number(pp.total_twr_pct || 0) - Number(msci.return_pct || 0);

      document.getElementById('benchKpis').innerHTML = `
        <div class="metric-box">
          <div class="metric-label">Portafoglio TWR (${{pp.start_date || '-'}} → oggi)</div>
          <div class="metric-val" style="color:${{pp.total_twr_pct>=0?c.pac:c.neg}};">${{fmtPct(pp.total_twr_pct)}}</div>
          <div class="metric-delta" style="color:var(--text-secondary);">Base 100 → ${{(100 + Number(pp.total_twr_pct||0)).toFixed(2)}}</div>
        </div>
        <div class="metric-box">
          <div class="metric-label">MSCI World (Stesso Periodo)</div>
          <div class="metric-val" style="color:${{msci.return_pct>=0?c.pac:c.neg}};">${{fmtPct(msci.return_pct)}}</div>
          <div class="metric-delta" style="color:var(--text-secondary);">Benchmark globale</div>
        </div>
        <div class="metric-box">
          <div class="metric-label">S&amp;P 500 (Stesso Periodo)</div>
          <div class="metric-val" style="color:${{sp500.return_pct>=0?c.pac:c.neg}};">${{fmtPct(sp500.return_pct)}}</div>
          <div class="metric-delta" style="color:var(--text-secondary);">Wall Street 500</div>
        </div>
        <div class="metric-box">
          <div class="metric-label">Alpha vs MSCI World</div>
          <div class="metric-val" style="color:${{alphaMsci>=0?c.pac:c.neg}};">${{fmtPct(alphaMsci)}}</div>
          <div class="metric-delta" style="color:var(--text-secondary);">Extra-rendimento relativo</div>
        </div>
      `;

      const traces = [];
      if (pp.dates && pp.dates.length) {{
        traces.push({{
          x: pp.dates,
          y: pp.twr_base100,
          mode: 'lines',
          name: 'Il Mio Portafoglio (TWR)',
          line: {{ color: c.linePmc, width: 3.2 }},
          hovertemplate: '<b>Portafoglio</b>: %{{y:.2f}} (Base 100)<extra></extra>'
        }});
      }}

      const bColors = [c.bench, c.pac, c.bench2, c.bench3];
      let bIdx = 0;
      Object.entries(DATA.benchmarks || {{}}).forEach(([label, b]) => {{
        if (!selectedBenchmarks.has(label) || !b.dates || !b.dates.length) return;
        traces.push({{
          x: b.dates,
          y: b.values,
          mode: 'lines',
          name: label,
          line: {{ color: bColors[bIdx % bColors.length], width: 2.2, dash: bIdx === 0 ? 'solid' : 'dot' }},
          hovertemplate: `<b>${{label}}</b>: %{{y:.2f}}<extra></extra>`
        }});
        bIdx++;
      }});

      Plotly.newPlot('chartBench', traces, {{
        paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: c.plotBg, font: {{ color: c.text, size: mob ? 11 : 12 }},
        title: {{ text: 'Performance Normalizzata Base 100 • Portafoglio vs Benchmark', font: {{ color: c.text, size: mob ? 12 : 14 }} }},
        xaxis: {{ gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        yaxis: {{ title: mob ? '' : 'Indice Base 100', gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        shapes: [{{ type: 'line', xref: 'paper', x0: 0, x1: 1, y0: 100, y1: 100, line: {{ color: c.grid, dash: 'dash', width: 1.2 }} }}],
        hovermode: 'x unified', hoverlabel: {{ bgcolor: c.hoverBg, font: {{ color: c.text }} }},
        margin: {{ l: mob ? 42 : 56, r: 14, t: 54, b: mob ? 60 : 36 }},
        legend: {{ orientation: 'h', y: mob ? -0.24 : 1.09, x: 0.5, xanchor: 'center', font: {{ color: c.text, size: 10 }} }}
      }}, PLOTLY_CFG);

      const descs = [...selectedBenchmarks].map(k => BENCH_DESC[k]).filter(Boolean);
      document.getElementById('benchDescBox').innerHTML = descs.join('<br/>') || 'Seleziona uno o più benchmark per il confronto.';
      renderCumChart();
    }}

    function renderCumChart() {{
      const c = themeColors();
      const mob = isMobile();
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
        title = 'Capitale Investito per Asset (Area Impilata - €)';
      }} else if (mode === 'lines') {{
        Object.entries(DATA.stacked.series).forEach(([name, vals], i) => {{
          traces.push({{
            x: DATA.stacked.dates, y: vals, name, mode: 'lines',
            line: {{ width: 2, color: c.palette[i % c.palette.length] }},
            hovertemplate: '%{{y:,.2f}} €'
          }});
        }});
        title = 'Confronto Temporale Capitale per Asset (€)';
      }} else {{
        traces.push({{
          x: DATA.buys_total.dates, y: DATA.buys_total.values, name: 'Totale Portafoglio',
          mode: 'lines', fill: 'tozeroy', line: {{ color: c.capLine, width: 2 }}, fillcolor: c.capFill,
          hovertemplate: '%{{y:,.2f}} €'
        }});
        title = 'Evoluzione Capitale Totale Investito (€)';
      }}

      Plotly.newPlot('chartCum', traces, {{
        paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: c.plotBg, font: {{ color: c.text, size: mob ? 11 : 12 }},
        title: {{ text: title, font: {{ color: c.text, size: mob ? 12 : 14 }} }},
        xaxis: {{ gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        yaxis: {{ title: mob ? '' : 'Capitale (€)', gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        hovermode: 'x unified', hoverlabel: {{ bgcolor: c.hoverBg, font: {{ color: c.text }} }},
        margin: {{ l: mob ? 44 : 56, r: 14, t: 50, b: mob ? 60 : 36 }},
        legend: {{ orientation: 'h', y: mob ? -0.26 : -0.18, x: 0.5, xanchor: 'center', font: {{ color: c.text, size: 10 }} }}
      }}, PLOTLY_CFG);
    }}

    /* ===================== TAB 3: ALLOCATION & RIBILANCIAMENTO SMART ===================== */
    function initRebalanceTargets() {{
      const saved = loadJsonStorage('qt_rebal_targets', null);
      if (saved && DATA.holdings.every(h => typeof saved[h.symbol] === 'number')) {{
        rebalTargets = saved;
      }} else {{
        applyRebalPreset('equal', false);
      }}
    }}

    function applyRebalPreset(preset, shouldRender = true) {{
      const n = DATA.holdings.length || 1;
      rebalTargets = {{}};
      if (preset === 'equal') {{
        const eq = Number((100 / n).toFixed(2));
        let sum = 0;
        DATA.holdings.forEach((h, i) => {{
          const val = (i === n - 1) ? Number((100 - sum).toFixed(2)) : eq;
          rebalTargets[h.symbol] = val;
          sum += val;
        }});
      }} else if (preset === 'current') {{
        DATA.holdings.forEach(h => {{ rebalTargets[h.symbol] = Number(h.weight.toFixed(2)); }});
      }} else if (preset === 'core_etf') {{
        const etfs = DATA.holdings.filter(h => h.asset_class === 'FUND');
        const others = DATA.holdings.filter(h => h.asset_class !== 'FUND');
        const etfPool = others.length ? 70 : 100;
        const otherPool = etfs.length ? 30 : 100;
        etfs.forEach(h => {{ rebalTargets[h.symbol] = Number((etfPool / etfs.length).toFixed(2)); }});
        others.forEach(h => {{ rebalTargets[h.symbol] = Number((otherPool / others.length).toFixed(2)); }});
      }}
      saveJsonStorage('qt_rebal_targets', rebalTargets);
      if (shouldRender) renderRebalance();
    }}

    function setRebalDeposit(val) {{
      document.getElementById('rebalDeposit').value = val;
      renderRebalance();
    }}

    function updateTargetWeight(sym, rawVal) {{
      const v = Math.max(0, Number(rawVal) || 0);
      rebalTargets[sym] = v;
      saveJsonStorage('qt_rebal_targets', rebalTargets);
      renderRebalance();
    }}

    function computeSmartRebalanceJS(holdings, targets, depositEur) {{
      const deposit = Math.max(0, Number(depositEur) || 0);
      const items = holdings.map(h => ({{
        symbol: h.symbol,
        name: h.name,
        currentValue: Math.max(0, Number(h.market_value) || 0),
        livePrice: Math.max(0, Number(h.live_price) || 0),
        rawWeight: Math.max(0, Number(targets[h.symbol]) || 0)
      }}));
      const totalW = items.reduce((a, b) => a + b.rawWeight, 0);
      items.forEach(it => {{ it.targetFrac = totalW > 0 ? it.rawWeight / totalW : (1 / items.length); }});
      const currentTotal = items.reduce((a, b) => a + b.currentValue, 0);
      const newTotal = currentTotal + deposit;

      let active = items.map((it, idx) => idx).filter(i => items[i].targetFrac > 0);
      let buys = items.map(() => 0);
      if (deposit > 0 && active.length) {{
        while (active.length) {{
          const poolVal = active.reduce((a, i) => a + items[i].currentValue, 0) + deposit;
          const sumFrac = active.reduce((a, i) => a + items[i].targetFrac, 0);
          if (sumFrac <= 0) break;
          const overweight = [];
          active.forEach(i => {{
            const ideal = poolVal * (items[i].targetFrac / sumFrac);
            if (items[i].currentValue > ideal + 1e-9) overweight.push(i);
          }});
          if (!overweight.length) {{
            active.forEach(i => {{
              const ideal = poolVal * (items[i].targetFrac / sumFrac);
              buys[i] = Math.max(0, ideal - items[i].currentValue);
            }});
            break;
          }}
          active = active.filter(i => !overweight.includes(i));
        }}
        const buySum = buys.reduce((a, b) => a + b, 0);
        if (buySum > 0) buys = buys.map(b => b * (deposit / buySum));
      }}

      // Arrotondamento al centesimo preservando la somma esatta
      const targetCents = Math.round(deposit * 100);
      const floors = buys.map(b => Math.floor(b * 100));
      let rem = targetCents - floors.reduce((a, b) => a + b, 0);
      if (rem > 0 && buys.some(b => b > 0)) {{
        const idxs = buys.map((b, i) => ({{ i, frac: b * 100 - floors[i] }}))
          .sort((a, b) => b.frac - a.frac);
        for (let k = 0; k < Math.min(rem, idxs.length); k++) floors[idxs[k].i] += 1;
      }}
      const buysRounded = floors.map(c => c / 100);

      return items.map((it, i) => {{
        const buyEur = buysRounded[i];
        const postVal = it.currentValue + buyEur;
        const currPct = currentTotal > 0 ? (it.currentValue / currentTotal) * 100 : 0;
        const postPct = newTotal > 0 ? (postVal / newTotal) * 100 : 0;
        const tgtPct = it.targetFrac * 100;
        return {{
          symbol: it.symbol,
          name: it.name,
          currentValue: it.currentValue,
          currentPct: currPct,
          targetPct: tgtPct,
          rawWeight: it.rawWeight,
          buyEur: buyEur,
          estShares: it.livePrice > 0 ? (buyEur / it.livePrice) : 0,
          postPct: postPct,
          driftAfter: postPct - tgtPct
        }};
      }});
    }}

    function renderRebalance() {{
      const c = themeColors();
      const mob = isMobile();
      const dep = Math.max(0, Number(document.getElementById('rebalDeposit').value) || 0);
      const rawSum = DATA.holdings.reduce((a, h) => a + (Number(rebalTargets[h.symbol]) || 0), 0);
      const rows = computeSmartRebalanceJS(DATA.holdings, rebalTargets, dep);

      const sumBadge = Math.abs(rawSum - 100) <= 0.1
        ? `<span class="badge-pos">Somma pesi: ${{rawSum.toFixed(1)}}% ✓</span>`
        : `<span class="badge-warn">Somma pesi: ${{rawSum.toFixed(1)}}% (normalizzata automaticamente a 100%)</span>`;
      const activeBuys = rows.filter(r => r.buyEur > 0).length;
      document.getElementById('rebalSumStatus').innerHTML = `${{sumBadge}} &nbsp;•&nbsp; Versamento da allocare: <b>${{fmtEur(dep)}}</b> su <b>${{activeBuys}}</b> strumenti sottopeso (<b>0 vendite</b>).`;

      const tb = document.querySelector('#rebalTable tbody');
      tb.innerHTML = '';
      rows.forEach(r => {{
        const tr = document.createElement('tr');
        const buyCls = r.buyEur > 0 ? `color:${{c.pac}};font-weight:700;` : 'color:var(--text-secondary);';
        const driftCol = Math.abs(r.driftAfter) <= 1.5 ? c.pac : (r.driftAfter > 0 ? c.bench : c.linePmc);
        tr.innerHTML = `
          <td><b>${{r.name}}</b></td>
          <td>${{fmtEur(r.currentValue)}}</td>
          <td>${{r.currentPct.toFixed(2)}}%</td>
          <td><input type="number" class="weight-input" min="0" max="100" step="1" value="${{Number(rebalTargets[r.symbol] || 0).toFixed(1)}}" onchange="updateTargetWeight('${{r.symbol}}', this.value)" /></td>
          <td style="${{buyCls}}">${{r.buyEur > 0 ? '+ ' + fmtEur(r.buyEur) : '0,00 € (Sovrappeso)'}}</td>
          <td>${{r.buyEur > 0 ? r.estShares.toFixed(4) : '-'}}</td>
          <td><b>${{r.postPct.toFixed(2)}}%</b></td>
          <td style="color:${{driftCol}};font-weight:600;">${{fmtPct(r.driftAfter)}}</td>
        `;
        tb.appendChild(tr);
      }});

      Plotly.newPlot('chartRebal', [
        {{ x: rows.map(r => r.name), y: rows.map(r => Number(r.currentPct.toFixed(2))), name: 'Peso Attuale %', type: 'bar', marker: {{ color: c.lineMarket }} }},
        {{ x: rows.map(r => r.name), y: rows.map(r => Number(r.postPct.toFixed(2))), name: 'Post-Acquisto %', type: 'bar', marker: {{ color: c.pac }} }},
        {{ x: rows.map(r => r.name), y: rows.map(r => Number(r.targetPct.toFixed(2))), name: 'Target %', type: 'bar', marker: {{ color: c.linePmc }} }}
      ], {{
        barmode: 'group', paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: c.plotBg, font: {{ color: c.text, size: mob ? 10 : 12 }},
        title: {{ text: 'Confronto Pesi: Attuale vs Post-Ribilanciamento vs Target (%)', font: {{ color: c.text, size: mob ? 12 : 14 }} }},
        xaxis: {{ tickangle: mob ? -35 : -15, gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        yaxis: {{ title: mob ? '' : 'Peso (%)', gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        margin: {{ l: mob ? 38 : 50, r: 12, t: 48, b: mob ? 76 : 54 }},
        legend: {{ orientation: 'h', y: 1.12, x: 0.5, xanchor: 'center', font: {{ color: c.text, size: 10 }} }}
      }}, PLOTLY_CFG);
    }}

    function renderTab3() {{
      const c = themeColors();
      const mob = isMobile();
      const byClass = {{}};
      DATA.holdings.forEach(h => {{ byClass[h.asset_class] = (byClass[h.asset_class] || 0) + h.market_value; }});

      Plotly.newPlot('chartPieClass', [{{
        labels: Object.keys(byClass), values: Object.values(byClass), type: 'pie', hole: 0.55,
        textposition: 'inside', textinfo: 'percent+label', marker: {{ colors: c.palette }}
      }}], {{
        paper_bgcolor: 'rgba(0,0,0,0)', font: {{ color: c.text, size: mob ? 11 : 12 }},
        title: {{ text: 'Esposizione per Asset Class', font: {{ color: c.text, size: mob ? 12 : 14 }} }},
        margin: {{ l: 12, r: 12, t: 44, b: 12 }},
        legend: {{ orientation: 'h', y: -0.1, x: 0.5, xanchor: 'center' }}
      }}, PLOTLY_CFG);

      Plotly.newPlot('chartPieInst', [{{
        labels: DATA.holdings.map(h => h.name), values: DATA.holdings.map(h => h.market_value), type: 'pie', hole: 0.55,
        textposition: 'inside', textinfo: 'percent', marker: {{ colors: c.palette }}
      }}], {{
        paper_bgcolor: 'rgba(0,0,0,0)', font: {{ color: c.text, size: mob ? 11 : 12 }},
        title: {{ text: 'Esposizione per Singolo Strumento', font: {{ color: c.text, size: mob ? 12 : 14 }} }},
        margin: {{ l: 12, r: 12, t: 44, b: 12 }},
        legend: {{ orientation: 'h', y: -0.15, x: 0.5, xanchor: 'center', font: {{ size: 10 }} }}
      }}, PLOTLY_CFG);

      const tb = document.querySelector('#holdingsTable tbody');
      tb.innerHTML = '';
      DATA.holdings.forEach(h => {{
        const tr = document.createElement('tr');
        const col = h.unrealized_pnl >= 0 ? c.pac : c.neg;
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

    /* ===================== TAB 4: FISCALE ITALIANA & DIVIDENDI NETTI ===================== */
    function getEffectiveTaxState() {{
      const baseRows = (DATA.fiscal && DATA.fiscal.holdings_tax) || [];
      let gross = 0, estTax = 0, wlVal = 0, ordVal = 0, totMv = 0;
      const rows = baseRows.map(r => {{
        const rate = typeof taxOverrides[r.symbol] === 'number' ? taxOverrides[r.symbol] : r.tax_rate;
        const isWl = rate < 0.2;
        const tax = Math.max(0, r.unrealized_pnl) * rate;
        const net = r.unrealized_pnl - tax;
        gross += r.unrealized_pnl;
        estTax += tax;
        totMv += r.market_value;
        if (isWl) wlVal += r.market_value; else ordVal += r.market_value;
        return {{
          ...r,
          effRate: rate,
          effRatePct: isWl ? 12.5 : 26.0,
          effRegime: isWl ? 'White-List 12,5%' : 'Ordinaria 26%',
          effTax: tax,
          effNet: net,
          isCustom: typeof taxOverrides[r.symbol] === 'number'
        }};
      }});
      const weightedRatePct = totMv > 0 ? ((wlVal * 12.5 + ordVal * 26.0) / totMv) : 26.0;
      return {{
        rows,
        gross,
        estTax,
        net: gross - estTax,
        wlPct: totMv > 0 ? (wlVal / totMv) * 100 : 0,
        ordPct: totMv > 0 ? (ordVal / totMv) * 100 : 0,
        weightedRatePct
      }};
    }}

    function toggleTaxRate(sym, currentRate) {{
      taxOverrides[sym] = currentRate < 0.2 ? 0.26 : 0.125;
      saveJsonStorage('qt_tax_overrides', taxOverrides);
      renderTab4();
      renderPacSimulator();
    }}

    function resetTaxOverrides() {{
      taxOverrides = {{}};
      saveJsonStorage('qt_tax_overrides', taxOverrides);
      renderTab4();
      renderPacSimulator();
    }}

    function renderTab4() {{
      const c = themeColors();
      const mob = isMobile();
      const f = DATA.fiscal || {{}};
      const st = getEffectiveTaxState();

      // Aggiorna sottotitolo KPI in cima
      const kpiSub = document.getElementById('kpiNetLatentSub');
      if (kpiSub) kpiSub.textContent = `Netto: ${{fmtSignEur(st.net)}}`;

      document.getElementById('fiscalKpis').innerHTML = `
        <div class="metric-box">
          <div class="metric-label">P&amp;L Latente Lordo</div>
          <div class="metric-val" style="color:${{st.gross>=0?c.pac:c.neg}};">${{fmtSignEur(st.gross)}}</div>
          <div class="metric-delta" style="color:var(--text-secondary);">Prima della tassazione</div>
        </div>
        <div class="metric-box">
          <div class="metric-label">Imposta Stimata su Plusvalenze</div>
          <div class="metric-val" style="color:${{c.bench}};">-${{fmtEur(st.estTax)}}</div>
          <div class="metric-delta" style="color:var(--text-secondary);">Aliquota media: ${{st.weightedRatePct.toFixed(1)}}%</div>
        </div>
        <div class="metric-box">
          <div class="metric-label">P&amp;L Latente Netto Fiscale</div>
          <div class="metric-val" style="color:${{st.net>=0?c.pac:c.neg}};">${{fmtSignEur(st.net)}}</div>
          <div class="metric-delta" style="color:var(--text-secondary);">Valore stimato in caso di realizzo</div>
        </div>
        <div class="metric-box">
          <div class="metric-label">Zainetto Fiscale Residuo</div>
          <div class="metric-val" style="color:${{c.linePmc}};">${{fmtEur(f.zainetto_fiscale_residuo || 0)}}</div>
          <div class="metric-delta" style="color:var(--text-secondary);">Credito d'imposta (26%): ${{fmtEur(f.zainetto_credito_imposta_26 || 0)}}</div>
        </div>
      `;

      document.getElementById('fiscalMixBadge').textContent =
        `White-List 12,5%: ${{st.wlPct.toFixed(1)}}% • Ordinaria 26%: ${{st.ordPct.toFixed(1)}}%`;

      const ftb = document.querySelector('#fiscalHoldingsTable tbody');
      ftb.innerHTML = '';
      st.rows.forEach(r => {{
        const tr = document.createElement('tr');
        const btnCls = r.effRate < 0.2 ? 'rate-125' : 'rate-26';
        const pnlCol = r.unrealized_pnl >= 0 ? c.pac : c.neg;
        const netCol = r.effNet >= 0 ? c.pac : c.neg;
        const compTag = r.can_offset_zainetto ? 'Compensabile (R. Diversi)' : 'ETF UCITS (R. Capitale)';
        tr.innerHTML = `
          <td><b>${{r.name}}</b><br/><span class="caption"><code>${{r.symbol}}</code></span></td>
          <td>${{r.asset_class}}</td>
          <td><button class="tax-toggle-btn ${{btnCls}}" onclick="toggleTaxRate('${{r.symbol}}', ${{r.effRate}})" title="Clicca per passare tra 12,5% e 26%">${{r.effRatePct.toFixed(1)}}% ${{r.isCustom ? '✎' : ''}}</button></td>
          <td><span class="caption">${{compTag}}</span></td>
          <td>${{fmtEur(r.market_value)}}</td>
          <td style="color:${{pnlCol}};font-weight:700;">${{fmtSignEur(r.unrealized_pnl)}}</td>
          <td style="color:${{c.bench}};">${{r.effTax > 0 ? '-' + fmtEur(r.effTax) : '0,00 €'}}</td>
          <td style="color:${{netCol}};font-weight:700;">${{fmtSignEur(r.effNet)}}</td>
        `;
        ftb.appendChild(tr);
      }});

      const scadHtml = (f.zainetto_scadenze || []).length
        ? (f.zainetto_scadenze || []).map(s => `• <b>${{fmtEur(s.amount)}}</b> compensabili entro il <b>31/12/${{s.expiry_year}}</b>`).join('<br/>')
        : 'Nessuna minusvalenza residua da compensare.';
      document.getElementById('zainettoSummary').innerHTML = `
        <b>Plusvalenze realizzate:</b> ${{fmtEur(f.realized_gains || 0)}} &nbsp;|&nbsp; <b>Minusvalenze realizzate:</b> ${{fmtEur(f.realized_losses || 0)}}<br/>
        <b>Zainetto residuo:</b> ${{fmtEur(f.zainetto_fiscale_residuo || 0)}} (risparmio fiscale potenziale fino a <b>${{fmtEur(f.zainetto_credito_imposta_26 || 0)}}</b> su azioni/certificati/crypto).<br/>
        ${{scadHtml}}
      `;

      const ctb = document.querySelector('#closedOpsTable tbody');
      ctb.innerHTML = '';
      const closedOps = f.closed_operations || [];
      if (!closedOps.length) {{
        ctb.innerHTML = '<tr><td colspan="5" style="color:var(--text-secondary);">Nessuna operazione di vendita registrata nel CSV.</td></tr>';
      }} else {{
        closedOps.forEach(op => {{
          const tr = document.createElement('tr');
          const col = op.pnl >= 0 ? c.pac : c.neg;
          tr.innerHTML = `<td>${{op.date}}</td><td><b>${{op.name}}</b></td><td>${{op.type}}</td><td style="color:${{col}};font-weight:700;">${{fmtSignEur(op.pnl)}}</td><td>${{op.expiry_year ? '31/12/' + op.expiry_year : '-'}}</td>`;
          ctb.appendChild(tr);
        }});
      }}

      document.getElementById('taxPaidBreakdown').innerHTML = `
        • <b>Dividendi Lordi:</b> ${{fmtEur(f.dividends_gross || 0)}} → <b>Ritenute:</b> -${{fmtEur(f.dividends_tax || 0)}} → <b style="color:${{c.pac}};">Netto: ${{fmtEur(f.dividends_net || 0)}}</b><br/>
        • <b>Interessi Liquidità Lordi:</b> ${{fmtEur(f.interest_gross || 0)}} → <b>Ritenute (26%):</b> -${{fmtEur(f.interest_tax || 0)}} → <b style="color:${{c.pac}};">Netto: ${{fmtEur(f.interest_net || 0)}}</b><br/>
        • <b>Imposta di Bollo Dossier Titoli (0,20% annuo):</b> <b>-${{fmtEur(f.stamp_duty_paid || 0)}}</b><br/>
        • <b>Totale Ritenute + Bollo pagati nel CSV:</b> <b>-${{fmtEur((f.total_passive_tax || 0) + (f.stamp_duty_paid || 0))}}</b>
      `;

      // Calendario Dividendi Netti 12 Mesi (Gen-Dic)
      const cal = f.dividend_calendar_12m || [];
      Plotly.newPlot('chartDivCalendar', [
        {{ x: cal.map(m => m.month), y: cal.map(m => m.div_net), name: 'Dividendi Netti (€)', type: 'bar', marker: {{ color: c.pac }} }},
        {{ x: cal.map(m => m.month), y: cal.map(m => m.int_net), name: 'Interessi Netti (€)', type: 'bar', marker: {{ color: c.linePmc }} }},
        {{ x: cal.map(m => m.month), y: cal.map(m => Number((m.div_tax + m.int_tax).toFixed(2))), name: 'Ritenute Fiscali (€)', type: 'bar', marker: {{ color: c.neg, opacity: 0.65 }} }}
      ], {{
        barmode: 'stack', paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: c.plotBg, font: {{ color: c.text, size: mob ? 10 : 12 }},
        title: {{ text: 'Calendario Dividendi & Interessi Netti (Gen–Dic)', font: {{ color: c.text, size: mob ? 12 : 14 }} }},
        xaxis: {{ gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        yaxis: {{ title: mob ? '' : 'Importo (€)', gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        margin: {{ l: mob ? 40 : 52, r: 12, t: 48, b: mob ? 56 : 36 }},
        legend: {{ orientation: 'h', y: mob ? -0.24 : 1.1, x: 0.5, xanchor: 'center', font: {{ color: c.text, size: 10 }} }}
      }}, PLOTLY_CFG);

      // Storico Mensile YYYY-MM
      const mp = f.monthly_passive || [];
      Plotly.newPlot('chartPassive', [
        {{ x: mp.map(m => m.ym), y: mp.map(m => m.int_net), name: 'Interessi Netti', type: 'bar', marker: {{ color: c.linePmc }} }},
        {{ x: mp.map(m => m.ym), y: mp.map(m => m.div_net), name: 'Dividendi Netti', type: 'bar', marker: {{ color: c.pac }} }}
      ], {{
        barmode: 'stack', paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: c.plotBg, font: {{ color: c.text, size: mob ? 10 : 12 }},
        title: {{ text: 'Flussi Netti Mensili nel Tempo (€)', font: {{ color: c.text, size: mob ? 12 : 14 }} }},
        xaxis: {{ gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        yaxis: {{ title: mob ? '' : 'Netto (€)', gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        margin: {{ l: mob ? 40 : 52, r: 12, t: 48, b: mob ? 56 : 36 }},
        legend: {{ orientation: 'h', y: mob ? -0.24 : 1.1, x: 0.5, xanchor: 'center', font: {{ color: c.text, size: 10 }} }}
      }}, PLOTLY_CFG);

      const tb = document.querySelector('#passiveTable tbody');
      tb.innerHTML = '';
      (DATA.passive.rows || []).forEach(r => {{
        const gross = typeof r.gross === 'number' ? r.gross : r.amount;
        const tax = typeof r.tax === 'number' ? r.tax : 0;
        const tr = document.createElement('tr');
        tr.innerHTML = `<td>${{r.date}}</td><td>${{r.type}}</td><td>${{r.name}}</td><td>${{fmtEur(gross)}}</td><td style="color:${{c.neg}};">-${{fmtEur(tax)}}</td><td style="color:${{c.pac}};font-weight:700;">${{fmtEur(r.amount)}}</td>`;
        tb.appendChild(tr);
      }});
    }}

    /* ===================== TAB 5: SIMULATORE PAC ===================== */
    function initPacDefaults() {{
      if (pacInitialized) return;
      const initVal = Math.round(DATA.kpis.total_market_value || 0);
      document.getElementById('pacInitRange').value = Math.min(50000, initVal);
      document.getElementById('pacInitNum').value = initVal;
      pacInitialized = true;
    }}

    function resetPacToPortfolio() {{
      const initVal = Math.round(DATA.kpis.total_market_value || 0);
      document.getElementById('pacInitRange').value = Math.min(50000, initVal);
      document.getElementById('pacInitNum').value = initVal;
      renderPacSimulator();
    }}

    function syncPacInput(which, val) {{
      if (which === 'init') document.getElementById('pacInitNum').value = val;
      if (which === 'monthly') document.getElementById('pacMonthlyNum').value = val;
      renderPacSimulator();
    }}

    function syncPacRange(which, val) {{
      const num = Math.max(0, Number(val) || 0);
      if (which === 'init') document.getElementById('pacInitRange').value = Math.min(50000, num);
      if (which === 'monthly') document.getElementById('pacMonthlyRange').value = Math.min(3000, num);
      renderPacSimulator();
    }}

    function setPacMonthly(v) {{
      document.getElementById('pacMonthlyRange').value = v;
      document.getElementById('pacMonthlyNum').value = v;
      renderPacSimulator();
    }}

    function setPacYears(v) {{
      document.getElementById('pacYearsRange').value = v;
      renderPacSimulator();
    }}

    function renderPacSimulator() {{
      initPacDefaults();
      const c = themeColors();
      const mob = isMobile();
      const initCap = Math.max(0, Number(document.getElementById('pacInitNum').value) || 0);
      const monthly = Math.max(0, Number(document.getElementById('pacMonthlyNum').value) || 0);
      const years = Math.max(1, Number(document.getElementById('pacYearsRange').value) || 15);
      const annualRate = Math.max(0, Number(document.getElementById('pacRateRange').value) || 7) / 100;
      const taxMode = document.getElementById('pacTaxMode').value;
      const st = getEffectiveTaxState();
      const taxRate = taxMode === '12.5' ? 0.125 : (taxMode === '26' ? 0.26 : (st.weightedRatePct / 100));

      document.getElementById('pacInitLbl').textContent = fmtEur(initCap);
      document.getElementById('pacMonthlyLbl').textContent = fmtEur(monthly);
      document.getElementById('pacYearsLbl').textContent = `${{years}} anni`;
      document.getElementById('pacRateLbl').textContent = `${{(annualRate * 100).toFixed(1).replace('.', ',')}}%`;

      const monthlyRate = Math.pow(1 + annualRate, 1 / 12) - 1;
      const xs = [];
      const contributed = [];
      const grossCurve = [];
      const netCurve = [];
      const milestones = [];

      let bal = initCap;
      let contrib = initCap;
      xs.push('Oggi');
      contributed.push(Number(contrib.toFixed(2)));
      grossCurve.push(Number(bal.toFixed(2)));
      netCurve.push(Number(bal.toFixed(2)));

      for (let yr = 1; yr <= years; yr++) {{
        for (let m = 0; m < 12; m++) {{
          bal = bal * (1 + monthlyRate) + monthly;
          contrib += monthly;
        }}
        const gain = Math.max(0, bal - contrib);
        const tax = gain * taxRate;
        const net = bal - tax;
        xs.push(`Anno ${{yr}}`);
        contributed.push(Number(contrib.toFixed(2)));
        grossCurve.push(Number(bal.toFixed(2)));
        netCurve.push(Number(net.toFixed(2)));
        if (yr === 5 || yr === 10 || yr === 15 || yr === 20 || yr === 30 || yr === years) {{
          milestones.push({{ yr, contrib, gain, bal, tax, net }});
        }}
      }}

      const finalContrib = contributed[contributed.length - 1];
      const finalGross = grossCurve[grossCurve.length - 1];
      const finalGain = Math.max(0, finalGross - finalContrib);
      const finalTax = finalGain * taxRate;
      const finalNet = netCurve[netCurve.length - 1];
      const mult = finalContrib > 0 ? (finalNet / finalContrib) : 1;

      document.getElementById('pacKpis').innerHTML = `
        <div class="metric-box"><div class="metric-label">Capitale Versato Totale</div><div class="metric-val">${{fmtEur(finalContrib)}}</div><div class="metric-delta" style="color:var(--text-secondary);">Iniziale + ${{years * 12}} rate PAC</div></div>
        <div class="metric-box"><div class="metric-label">Montante Composto Lordo</div><div class="metric-val" style="color:${{c.linePmc}};">${{fmtEur(finalGross)}}</div><div class="metric-delta" style="color:${{c.pac}};">Rendimento: +${{fmtEur(finalGain)}}</div></div>
        <div class="metric-box"><div class="metric-label">Imposta Fiscale Finale (${{(taxRate*100).toFixed(1)}}%)</div><div class="metric-val" style="color:${{c.bench}};">-${{fmtEur(finalTax)}}</div><div class="metric-delta" style="color:var(--text-secondary);">Solo sulle plusvalenze</div></div>
        <div class="metric-box"><div class="metric-label">Capitale Finale Netto Fiscale</div><div class="metric-val" style="color:${{c.pac}};">${{fmtEur(finalNet)}}</div><div class="metric-delta" style="color:${{c.pac}};">Moltiplicatore: ${{mult.toFixed(2)}}x</div></div>
      `;

      Plotly.newPlot('chartPac', [
        {{ x: xs, y: contributed, name: 'Capitale Versato', mode: 'lines', fill: 'tozeroy', line: {{ color: c.lineMarket, width: 2 }}, fillcolor: 'rgba(139,148,158,0.16)', hovertemplate: 'Versato: %{{y:,.0f}} €<extra></extra>' }},
        {{ x: xs, y: netCurve, name: 'Valore Netto Fiscale', mode: 'lines', line: {{ color: c.pac, width: 3 }}, hovertemplate: 'Netto Fiscale: %{{y:,.0f}} €<extra></extra>' }},
        {{ x: xs, y: grossCurve, name: 'Montante Lordo Composto', mode: 'lines', line: {{ color: c.linePmc, width: 2.2, dash: 'dot' }}, hovertemplate: 'Lordo: %{{y:,.0f}} €<extra></extra>' }}
      ], {{
        paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: c.plotBg, font: {{ color: c.text, size: mob ? 10 : 12 }},
        title: {{ text: `Proiezione PAC a ${{years}} anni (${{(annualRate*100).toFixed(1)}}% annuo)`, font: {{ color: c.text, size: mob ? 12 : 14 }} }},
        xaxis: {{ gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        yaxis: {{ title: mob ? '' : 'Capitale (€)', gridcolor: c.grid, tickfont: {{ color: c.sec }} }},
        hovermode: 'x unified', hoverlabel: {{ bgcolor: c.hoverBg, font: {{ color: c.text }} }},
        margin: {{ l: mob ? 46 : 62, r: 14, t: 50, b: mob ? 56 : 36 }},
        legend: {{ orientation: 'h', y: mob ? -0.22 : 1.09, x: 0.5, xanchor: 'center', font: {{ color: c.text, size: 10 }} }}
      }}, PLOTLY_CFG);

      const mtb = document.querySelector('#pacMilestonesTable tbody');
      mtb.innerHTML = '';
      const seenYrs = new Set();
      milestones.forEach(m => {{
        if (seenYrs.has(m.yr)) return;
        seenYrs.add(m.yr);
        const tr = document.createElement('tr');
        tr.innerHTML = `<td><b>Anno ${{m.yr}}</b></td><td>${{fmtEur(m.contrib)}}</td><td style="color:${{c.linePmc}};">+${{fmtEur(m.gain)}}</td><td><b>${{fmtEur(m.bal)}}</b></td><td style="color:${{c.bench}};">-${{fmtEur(m.tax)}}</td><td style="color:${{c.pac}};font-weight:700;">${{fmtEur(m.net)}}</td>`;
        mtb.appendChild(tr);
      }});
    }}

    /* ===================== TAB 6: TRANSAZIONI ===================== */
    function initTypeChips() {{
      const box = document.getElementById('typeChips');
      box.innerHTML = '';
      (DATA.transaction_types || []).forEach(t => {{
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
      return (DATA.transactions || []).filter(tx =>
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
          <td style="max-width:320px;overflow:hidden;text-overflow:ellipsis;">${{tx.description}}</td>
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

    /* ===================== MODAL CLOUD REFRESH (GITHUB ACTIONS) ===================== */
    function openRefreshModal() {{
      const saved = localStorage.getItem('qt_gh_pat') || '';
      document.getElementById('ghPatInput').value = saved;
      document.getElementById('refreshModal').classList.add('open');
    }}
    function closeRefreshModal() {{
      document.getElementById('refreshModal').classList.remove('open');
    }}
    function clearGhPat() {{
      localStorage.removeItem('qt_gh_pat');
      document.getElementById('ghPatInput').value = '';
      document.getElementById('ghDispatchStatus').textContent = 'Token rimosso dal browser locale.';
    }}
    async function triggerCloudUpdate() {{
      const statusEl = document.getElementById('ghDispatchStatus');
      const btn = document.getElementById('ghDispatchBtn');
      const pat = (document.getElementById('ghPatInput').value || '').trim();
      if (!pat) {{
        statusEl.innerHTML = '<span style="color:var(--badge-warn-color);">Inserisci un GitHub PAT oppure usa il pulsante "Apri GitHub Actions" qui sopra.</span>';
        return;
      }}
      localStorage.setItem('qt_gh_pat', pat);
      btn.disabled = true;
      statusEl.textContent = '⏳ Invio richiesta workflow_dispatch a GitHub Actions...';
      try {{
        const repo = DATA.repo || {{ owner: 'depgiuseppe', name: 'TradeRepublic', workflow: 'update-prices.yml' }};
        const resp = await fetch(`https://api.github.com/repos/${{repo.owner}}/${{repo.name}}/actions/workflows/${{repo.workflow}}/dispatches`, {{
          method: 'POST',
          headers: {{
            'Authorization': `Bearer ${{pat}}`,
            'Accept': 'application/vnd.github+json',
            'Content-Type': 'application/json'
          }},
          body: JSON.stringify({{ ref: 'main' }})
        }});
        if (resp.status === 204) {{
          statusEl.innerHTML = '<span style="color:var(--badge-pos-color);">✅ Workflow avviato su GitHub Actions! Attendi ~45 secondi e clicca "Ricarica Dashboard".</span>';
        }} else {{
          const txt = await resp.text();
          statusEl.innerHTML = `<span style="color:var(--badge-neg-color);">Errore GitHub API (${{resp.status}}): ${{txt.slice(0, 140)}}</span>`;
        }}
      }} catch (err) {{
        statusEl.innerHTML = `<span style="color:var(--badge-neg-color);">Errore di rete: ${{err.message}}</span>`;
      }} finally {{
        btn.disabled = false;
      }}
    }}

    /* ===================== PWA SERVICE WORKER & INSTALL ===================== */
    function initPwa() {{
      if ('serviceWorker' in navigator) {{
        window.addEventListener('load', () => {{
          navigator.serviceWorker.register('./sw.js').catch(() => {{}});
        }});
      }}
      window.addEventListener('beforeinstallprompt', (e) => {{
        e.preventDefault();
        deferredInstallPrompt = e;
        const box = document.getElementById('pwaInstallBox');
        if (box) box.style.display = 'block';
      }});
      const installBtn = document.getElementById('pwaInstallBtn');
      if (installBtn) {{
        installBtn.addEventListener('click', async () => {{
          if (!deferredInstallPrompt) return;
          deferredInstallPrompt.prompt();
          await deferredInstallPrompt.userChoice;
          deferredInstallPrompt = null;
          document.getElementById('pwaInstallBox').style.display = 'none';
        }});
      }}
    }}

    function renderAllCharts() {{
      renderTab1Detail();
      renderTab2();
      renderTab3();
      renderRebalance();
      renderTab4();
      renderPacSimulator();
    }}

    window.addEventListener('DOMContentLoaded', () => {{
      document.documentElement.setAttribute('data-theme', currentTheme);
      document.querySelectorAll('input[name="theme"]').forEach(r => {{ r.checked = (r.value === currentTheme); }});
      initPwa();
      renderAssetList();
      initBenchmarkToggles();
      initRebalanceTargets();
      initTypeChips();
      renderTransactions();
      renderAllCharts();
    }});
  </script>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Genera il sito statico PWA QuantumTrack.")
    parser.add_argument("--from-json", action="store_true", help="Rigenera index.html e asset PWA leggendo portfolio_data.json (modalità Cloud / senza CSV).")
    parser.add_argument("--offline", action="store_true", help="Non esegue chiamate di rete; usa i prezzi salvati in portfolio_data.json.")
    args = parser.parse_args()

    if args.from_json or not CSV_PATH.exists():
        if not OUT_JSON.exists():
            raise FileNotFoundError(f"Né CSV ({CSV_PATH}) né JSON ({OUT_JSON}) trovati.")
        data = json.loads(OUT_JSON.read_text(encoding="utf-8"))
        data = ensure_enriched_json_data(data)
        OUT_JSON.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        data = build_data_from_csv(offline=args.offline)
        OUT_JSON.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    generate_pwa_files(WORKSPACE)
    OUT_HTML.write_text(render_html(data), encoding="utf-8")

    k = data["kpis"]
    f = data["fiscal"]
    print(
        f"✅ QuantumTrack PWA generato! Titoli: {k['total_market_value']} € | "
        f"Latente: {k['total_latent_pnl']} € ({k['total_latent_pnl_pct']}%) | "
        f"Netto Fiscale: {f['net_unrealized_pnl']} € | Realizzato: {k['realized_pnl']} € | "
        f"TWR: {data['portfolio_perf']['total_twr_pct']:+.2f}%"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""
process_incoming_csv.py — Elabora e aggiorna automaticamente i dati del portafoglio Trade Republic
quando viene ricevuto un nuovo file CSV (tramite Telegram o caricamento manuale).
"""

import sys
import os
import shutil
from pathlib import Path
import pandas as pd
import subprocess

WORKSPACE_DIR = Path("/Users/giuseppedepascali/Library/CloudStorage/GoogleDrive-depgiuseppe84@gmail.com/Il mio Drive/AI_CODE/TradeRepublic")
PERSISTENT_FILE = WORKSPACE_DIR / "latest_trade_republic_export.csv"
LABEL_FILE = WORKSPACE_DIR / "latest_export_label.txt"
NOTIFY_SCRIPT = Path("/Users/giuseppedepascali/Library/CloudStorage/GoogleDrive-depgiuseppe84@gmail.com/Il mio Drive/StarNote/Quaderni/scripts/send_telegram_notification.py")

REQUIRED_COLS = {'datetime', 'type', 'amount', 'shares'}

def notify_telegram(msg: str):
    if NOTIFY_SCRIPT.exists():
        try:
            subprocess.run(["python3", str(NOTIFY_SCRIPT), msg], check=True)
        except Exception as e:
            print(f"Errore invio notifica Telegram: {e}", file=sys.stderr)

def process_csv(csv_path_str: str) -> bool:
    csv_path = Path(csv_path_str)
    if not csv_path.is_file():
        print(f"File non trovato: {csv_path}", file=sys.stderr)
        return False

    try:
        df = pd.read_csv(csv_path)
    except Exception as e:
        print(f"Errore lettura CSV {csv_path}: {e}", file=sys.stderr)
        return False

    if not REQUIRED_COLS.issubset(set(df.columns)):
        print(f"Il file {csv_path.name} non sembra un export Trade Republic valido. Colonne mancanti: {REQUIRED_COLS - set(df.columns)}", file=sys.stderr)
        return False

    # Leggi il file precedente per determinare il delta
    prev_len = 0
    if PERSISTENT_FILE.exists():
        try:
            prev_df = pd.read_csv(PERSISTENT_FILE)
            prev_len = len(prev_df)
        except Exception:
            prev_len = 0

    # Copia il nuovo file come file persistente
    shutil.copyfile(csv_path, PERSISTENT_FILE)
    
    # Salva il nome originale
    original_name = csv_path.name
    LABEL_FILE.write_text(original_name, encoding="utf-8")

    # Tocca app.py per forzare l'aggiornamento immediato in Streamlit se necessario
    app_py = WORKSPACE_DIR / "app.py"
    if app_py.exists():
        app_py.touch()

    curr_len = len(df)
    new_ops_count = max(0, curr_len - prev_len)
    
    buys = df[df['type'] == 'BUY']
    total_buys = len(buys)
    
    summary_lines = [
        f"✅ <b>Trade Republic Aggiornato con Successo!</b>",
        f"",
        f"📁 <b>File</b>: <code>{original_name}</code>",
        f"📊 <b>Totale Operazioni</b>: <b>{curr_len}</b> (+{new_ops_count} nuove)",
        f"🛍️ <b>Totale Acquisti (BUY)</b>: <b>{total_buys}</b>",
    ]

    if new_ops_count > 0:
        recent_df = df.iloc[-new_ops_count:]
        summary_lines.append("")
        summary_lines.append("🔍 <b>Ultime Operazioni Aggiunte:</b>")
        for _, row in recent_df.iterrows():
            d_str = str(row.get('date', ''))
            t_type = str(row.get('type', ''))
            name = str(row.get('name', row.get('symbol', 'Asset')))
            amt = abs(float(row.get('amount', 0.0)))
            summary_lines.append(f"• <i>{d_str}</i>: {t_type} <b>{name}</b> ({amt:.2f} €)")

    # Rigenera il sito statico e pubblica su GitHub Pages se il repo è configurato
    build_script = WORKSPACE_DIR / "build_static_site.py"
    if build_script.exists():
        try:
            subprocess.run(["python3", str(build_script)], check=True)
            if (WORKSPACE_DIR / ".git").exists():
                subprocess.run(["git", "-C", str(WORKSPACE_DIR), "add", "index.html", "portfolio_data.json"], check=True)
                subprocess.run(["git", "-C", str(WORKSPACE_DIR), "commit", "-m", f"Update portfolio CSV ({original_name})"], check=False)
                subprocess.run(["git", "-C", str(WORKSPACE_DIR), "push", "origin", "main"], check=False)
        except Exception as e:
            print(f"Avviso aggiornamento GitHub Pages: {e}", file=sys.stderr)

    summary_lines.append("")
    summary_lines.append("🌐 <b>Sito GitHub Pages</b>: https://depgiuseppe.github.io/TradeRepublic/")
    summary_lines.append("🖥️ <b>Dashboard locale</b>: http://localhost:8501")

    msg = "\n".join(summary_lines)
    print(msg)
    notify_telegram(msg)
    return True

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python3 process_incoming_csv.py <path_csv>")
        sys.exit(1)
    success = process_csv(sys.argv[1])
    sys.exit(0 if success else 1)

import os
import io
import threading
import time
import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go
from datetime import datetime
import yfinance as yf

# Set Streamlit Page Configuration
st.set_page_config(
    page_title="QuantumTrack • Trade Republic Portfolio Tracker",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Ticker Mapping Configuration - Continuous Trading (US & European)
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
    'DE000FD8FU17': {'ticker': None,      'currency': 'EUR', 'label': 'Best Turbo auf Gold (Scaduto)'}
}

BENCHMARK_MAP = {
    "MSCI World (URTH)": "URTH",
    "NASDAQ-100 (^NDX)": "^NDX",
    "S&P 500 (^GSPC)": "^GSPC",
    "Semiconductor Sector (SMH)": "SMH"
}

# High-Resolution Corporate & ETF Logos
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
    'DE000FD8FU17': 'https://www.google.com/s2/favicons?domain=gold.org&sz=128'
}

# ----------------- IN-MEMORY BACKGROUND LIVE QUOTE WORKER -----------------
# Prevents network stalls in the UI thread so the screen NEVER freezes or dims
if 'QUOTE_STORE' not in st.session_state:
    st.session_state['QUOTE_STORE'] = {}

GLOBAL_QUOTES = st.session_state['QUOTE_STORE']
QUOTES_LOCK = threading.Lock()

def update_quotes_task():
    """Background worker fetching live prices without touching Streamlit UI thread."""
    eur_usd = 1.08
    try:
        p = yf.Ticker("EURUSD=X").fast_info.last_price
        if p and p > 0:
            eur_usd = p
    except Exception:
        pass

    updated = {}
    for key, info in TICKER_MAP.items():
        sym = info['ticker']
        if not sym:
            updated[key] = {'price': 0.0, 'change_pct': 0.0, 'currency': 'EUR'}
            continue
        try:
            t = yf.Ticker(sym)
            raw = t.fast_info.last_price
            prev = t.fast_info.previous_close or raw
            change_pct = ((raw - prev) / prev * 100) if prev and prev > 0 else 0.0
            price = (raw / eur_usd) if info['currency'] == 'USD' and raw else raw
            updated[key] = {
                'price': float(price) if price else None,
                'change_pct': float(change_pct),
                'currency': 'EUR'
            }
        except Exception:
            pass

    with QUOTES_LOCK:
        GLOBAL_QUOTES.update(updated)
        GLOBAL_QUOTES['__eur_usd__'] = eur_usd
        GLOBAL_QUOTES['__last_update__'] = time.time()

# Background Thread Polling every 30s
def quote_background_daemon():
    while True:
        try:
            update_quotes_task()
        except Exception:
            pass
        time.sleep(30)

# Launch daemon once per server process
if '__daemon_started__' not in st.session_state:
    st.session_state['__daemon_started__'] = True
    # Initial immediate fetch
    threading.Thread(target=update_quotes_task, daemon=True).start()
    # Continuous background worker
    threading.Thread(target=quote_background_daemon, daemon=True).start()

# ----------------- CACHED HISTORICAL DATA (Downloaded once per hour) -----------------
_LOCAL_HISTORY_CACHE = {}

def fetch_asset_history(symbol):
    """Downloads 1-year historical curve and caches in-memory for 1 hour."""
    now = time.time()
    if symbol in _LOCAL_HISTORY_CACHE:
        entry_time, data = _LOCAL_HISTORY_CACHE[symbol]
        if (now - entry_time < 3600) and (data is not None) and (not data.empty):
            return data
            
    info = TICKER_MAP.get(symbol)
    if not info or not info['ticker']:
        return None
        
    candidates = [info['ticker']]
    if symbol == 'IE000U9ODG19':
        candidates = ['5J50.DE', 'DFND.MI', 'DFND.PA']
        
    for sym in candidates:
        try:
            t = yf.Ticker(sym)
            hist = t.history(period="1y", interval="1d")
            if not hist.empty:
                if info['currency'] == 'USD' and sym == info['ticker']:
                    eur_usd = GLOBAL_QUOTES.get('__eur_usd__', 1.08)
                    hist['Close'] = hist['Close'] / eur_usd
                hist.index = hist.index.tz_localize(None)
                _LOCAL_HISTORY_CACHE[symbol] = (now, hist)
                return hist
        except Exception:
            pass
    return None

@st.cache_data(ttl=3600, show_spinner=False)
def fetch_benchmark_data(benchmark_symbol, start_date):
    """Fetches historical benchmark series normalized base 100."""
    try:
        t = yf.Ticker(benchmark_symbol)
        hist = t.history(start=start_date, interval="1d")
        if not hist.empty:
            hist['Normalized'] = (hist['Close'] / hist['Close'].iloc[0]) * 100
            return hist
    except Exception:
        pass
    return pd.DataFrame()

# Parse Trade Republic CSV (Resilient against empty buffers & EOF)
@st.cache_data(show_spinner=False)
def load_and_process_csv(file_data_or_path, mtime=0):
    # Rewind pointer if buffer
    if hasattr(file_data_or_path, 'seek'):
        file_data_or_path.seek(0)
        
    try:
        df = pd.read_csv(file_data_or_path)
    except Exception:
        default_file = "Esportazione_operazioni_11_26.csv"
        if os.path.exists(default_file):
            df = pd.read_csv(default_file)
        else:
            return pd.DataFrame()

    if hasattr(file_data_or_path, 'seek'):
        file_data_or_path.seek(0)

    if df.empty or 'datetime' not in df.columns:
        default_file = "Esportazione_operazioni_11_26.csv"
        if os.path.exists(default_file):
            df = pd.read_csv(default_file)
            
    df['datetime'] = pd.to_datetime(df['datetime'], utc=True)
    df['date'] = pd.to_datetime(df['date'])
    df = df.sort_values('datetime').reset_index(drop=True)
    
    for col in ['shares', 'price', 'amount', 'fee', 'tax']:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0.0)
            
    return df

# Main App Layout
def main():
    # Sidebar
    with st.sidebar:
        st.markdown("## 📊 QuantumTrack")
        st.caption("Trade Republic Portfolio Intelligence")
        st.markdown("---")
        
        # Theme Selector
        theme_choice = st.radio(
            "🎨 Tema Interfaccia",
            ["🌙 Scuro (Dark)", "☀️ Chiaro (Light)"],
            index=0,
            help="Scegli il tema grafico. Si applica istantaneamente all'intera pagina e ai grafici."
        )
        is_dark = "Scuro" in theme_choice
        
        st.markdown("---")
        auto_refresh = st.toggle("⏱️ Auto-refresh impercettibile (30s)", value=True, help="Aggiorna le quotazioni in background in modo totalmente invisibile.")
        
        PERSISTENT_FILE = "latest_trade_republic_export.csv"
        LABEL_FILE = "latest_export_label.txt"
        DEFAULT_FILE = "Esportazione_operazioni_11_26.csv"
        
        uploaded_file = st.file_uploader("Carica export CSV Trade Republic", type=["csv"])
        
        if uploaded_file is not None:
            # Save file permanently on disk so page refreshes NEVER lose it
            file_bytes = uploaded_file.getvalue()
            with open(PERSISTENT_FILE, "wb") as f:
                f.write(file_bytes)
            with open(LABEL_FILE, "w", encoding="utf-8") as f:
                f.write(uploaded_file.name)
            data_source = PERSISTENT_FILE
            filename_label = uploaded_file.name
            st.session_state['active_file_label'] = filename_label
            st.cache_data.clear()
        elif os.path.exists(PERSISTENT_FILE):
            data_source = PERSISTENT_FILE
            saved_label = "Ultimo Export Caricato"
            if os.path.exists(LABEL_FILE):
                try:
                    with open(LABEL_FILE, "r", encoding="utf-8") as f:
                        saved_label = f.read().strip() or saved_label
                except Exception:
                    pass
            filename_label = st.session_state.get('active_file_label', saved_label)
        elif os.path.exists(DEFAULT_FILE):
            data_source = DEFAULT_FILE
            filename_label = os.path.basename(DEFAULT_FILE)
        else:
            st.error("Nessun file CSV trovato.")
            st.stop()
            
        st.success(f"File attivo: `{filename_label}`")
        
        if os.path.exists(PERSISTENT_FILE):
            if st.button("Ripristina file iniziale ↩️", width="stretch"):
                try:
                    os.remove(PERSISTENT_FILE)
                except Exception:
                    pass
                try:
                    if os.path.exists(LABEL_FILE):
                        os.remove(LABEL_FILE)
                except Exception:
                    pass
                st.session_state.pop('active_file_label', None)
                st.cache_data.clear()
                st.rerun()
        
        if st.button("Aggiorna Adesso 🔄", width="stretch"):
            st.cache_data.clear()
            update_quotes_task()
            st.rerun()
            
        st.markdown("---")
        st.caption("Feed quotazioni continue via Tradegate / LSX / US Live.")

    # Dynamic Theme Configuration
    if is_dark:
        bg_app = "#0d1117"
        bg_sidebar = "#161b22"
        text_primary = "#f0f6fc"
        text_secondary = "#8b949e"
        card_bg = "linear-gradient(135deg, rgba(22, 27, 34, 0.95) 0%, rgba(28, 33, 40, 0.98) 100%)"
        card_border = "#30363d"
        card_shadow = "0 8px 24px rgba(0, 0, 0, 0.4)"
        input_bg = "#21262d"
        item_hover_bg = "rgba(88, 166, 255, 0.12)"
        item_selected_bg = "rgba(88, 166, 255, 0.22)"
        badge_pos_bg = "rgba(63, 185, 80, 0.18)"
        badge_pos_color = "#3fb950"
        badge_neg_bg = "rgba(248, 81, 73, 0.18)"
        badge_neg_color = "#f85149"
        badge_neutral_bg = "rgba(88, 166, 255, 0.18)"
        badge_neutral_color = "#58a6ff"
        tab_border = "#30363d"
        tab_color = "#8b949e"
        tab_active_color = "#58a6ff"
        tab_active_bg = "rgba(88, 166, 255, 0.08)"
        plotly_template = "plotly_dark"
        plotly_bg = "rgba(22, 27, 34, 0.6)"
        line_market = "#8b949e"
        line_pmc = "#58a6ff"
        color_pac = "#3fb950"
        color_man = "#bc8cff"
        color_bench = "#d29922"
        color_cap_fill = "rgba(35, 134, 54, 0.25)"
        color_cap_line = "#238636"
    else:
        bg_app = "#f6f8fa"
        bg_sidebar = "#ffffff"
        text_primary = "#1f2328"
        text_secondary = "#57606a"
        card_bg = "#ffffff"
        card_border = "#d0d7de"
        card_shadow = "0 2px 10px rgba(140, 149, 159, 0.12)"
        input_bg = "#ffffff"
        item_hover_bg = "rgba(9, 105, 218, 0.08)"
        item_selected_bg = "rgba(9, 105, 218, 0.16)"
        badge_pos_bg = "rgba(26, 127, 55, 0.12)"
        badge_pos_color = "#1a7f37"
        badge_neg_bg = "rgba(207, 34, 46, 0.12)"
        badge_neg_color = "#cf222e"
        badge_neutral_bg = "rgba(9, 105, 218, 0.10)"
        badge_neutral_color = "#0969da"
        tab_border = "#d0d7de"
        tab_color = "#57606a"
        tab_active_color = "#0969da"
        tab_active_bg = "rgba(9, 105, 218, 0.06)"
        plotly_template = "plotly_white"
        plotly_bg = "#ffffff"
        line_market = "#57606a"
        line_pmc = "#0969da"
        color_pac = "#1a7f37"
        color_man = "#8250df"
        color_bench = "#9a6700"
        color_cap_fill = "rgba(26, 127, 55, 0.15)"
        color_cap_line = "#1a7f37"

    # INJECT BULLETPROOF ANTI-DIMMING & ANTI-FREEZE CSS
    st.markdown(f"""
    <style>
        /* 1. Prevent ANY white background bleed-through during reruns */
        html, body, #root, .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {{
            background-color: {bg_app} !important;
            color: {text_primary} !important;
        }}
        
        /* 2. COMPLETELY OVERRIDE STREAMLIT'S RUNNING/RELOAD DIMMING (No grey/white screen flash ever) */
        [data-testid="stAppViewContainer"],
        [data-testid="stAppViewBlockContainer"],
        div[data-testid="stVerticalBlock"],
        div[data-testid="stHorizontalBlock"],
        section[data-testid="stSidebar"],
        .element-container,
        .stMarkdown,
        .stPlotlyChart,
        .stApp {{
            opacity: 1 !important;
            filter: none !important;
        }}
        
        /* 3. NEVER BLOCK MOUSE INTERACTION (Preserve Plotly internal SVG drag/hover layers) */
        [data-testid="stAppViewContainer"],
        section[data-testid="stSidebar"],
        div[data-st-stale="true"],
        .stApp[data-st-stale="true"] {{
            pointer-events: auto !important;
        }}
        .stPlotlyChart,
        .stPlotlyChart > div,
        .stPlotlyChart .js-plotly-plot {{
            pointer-events: auto !important;
        }}
        
        /* 4. Hide all reload spinners and deploy buttons completely */
        [data-testid="stStatusWidget"],
        div[data-testid="stToolbar"],
        .stDeployButton,
        #MainMenu,
        footer,
        div[data-testid="stDecoration"] {{
            display: none !important;
            visibility: hidden !important;
            height: 0px !important;
            margin: 0px !important;
            padding: 0px !important;
        }}
        
        /* Sidebar Styling */
        section[data-testid="stSidebar"] {{
            background-color: {bg_sidebar} !important;
            border-right: 1px solid {card_border} !important;
        }}
        section[data-testid="stSidebar"] * {{
            color: {text_primary} !important;
        }}
        header[data-testid="stHeader"] {{
            background-color: {bg_app} !important;
        }}
        
        /* KPI Cards */
        .kpi-card {{
            background: {card_bg} !important;
            border: 1px solid {card_border} !important;
            border-radius: 12px;
            padding: 18px 20px;
            box-shadow: {card_shadow};
            margin-bottom: 12px;
        }}
        .kpi-label {{
            font-size: 0.80rem;
            text-transform: uppercase;
            letter-spacing: 0.08em;
            color: {text_secondary} !important;
            font-weight: 600;
            margin-bottom: 6px;
        }}
        .kpi-value {{
            font-size: 1.75rem;
            font-weight: 700;
            color: {text_primary} !important;
            margin-bottom: 4px;
            line-height: 1.2;
        }}
        .kpi-sub {{
            font-size: 0.88rem;
            font-weight: 500;
        }}
        
        /* Badges */
        .badge-pos {{
            color: {badge_pos_color} !important;
            background: {badge_pos_bg} !important;
            padding: 3px 8px;
            border-radius: 6px;
            font-weight: 600;
            display: inline-block;
        }}
        .badge-neg {{
            color: {badge_neg_color} !important;
            background: {badge_neg_bg} !important;
            padding: 3px 8px;
            border-radius: 6px;
            font-weight: 600;
            display: inline-block;
        }}
        .badge-neutral {{
            color: {badge_neutral_color} !important;
            background: {badge_neutral_bg} !important;
            padding: 3px 8px;
            border-radius: 6px;
            font-weight: 600;
            display: inline-block;
        }}
        .subtext {{
            color: {text_secondary} !important;
        }}
        
        /* Tabs */
        .stTabs [data-baseweb="tab-list"] {{
            gap: 8px;
            border-bottom: 1px solid {tab_border} !important;
        }}
        .stTabs [data-baseweb="tab"] {{
            border-radius: 8px 8px 0 0;
            padding: 10px 18px;
            font-weight: 600;
            color: {tab_color} !important;
            background-color: transparent !important;
        }}
        .stTabs [aria-selected="true"] {{
            color: {tab_active_color} !important;
            border-bottom: 2px solid {tab_active_color} !important;
            background-color: {tab_active_bg} !important;
        }}
        
        /* Tables & DataFrames */
        [data-testid="stDataFrame"],
        [data-testid="stTable"] {{
            background-color: {card_bg} !important;
            border: 1px solid {card_border} !important;
            border-radius: 8px;
        }}
        [data-testid="stDataFrame"] * {{
            color-scheme: {"dark" if is_dark else "light"} !important;
        }}
        
        /* Metrics Styling */
        div[data-testid="stMetric"] {{
            background-color: {card_bg} !important;
            border: 1px solid {card_border} !important;
            border-radius: 10px !important;
            padding: 12px 14px !important;
            box-shadow: {card_shadow} !important;
        }}
        div[data-testid="stMetricValue"],
        div[data-testid="stMetricValue"] *,
        div[data-testid="stMetricValue"] p {{
            color: {"#0f172a" if not is_dark else "#f0f6fc"} !important;
            font-weight: 700 !important;
        }}
        div[data-testid="stMetricLabel"],
        div[data-testid="stMetricLabel"] *,
        div[data-testid="stMetricLabel"] label,
        div[data-testid="stMetricLabel"] p {{
            color: {"#475569" if not is_dark else "#8b949e"} !important;
            font-weight: 600 !important;
            font-size: 0.82rem !important;
        }}
        
        /* Buttons Styling (Universal coverage for Streamlit 1.66+) */
        div[data-testid="stButton"] > button,
        .stButton > button,
        button[data-testid="stBaseButton-secondary"] {{
            background-color: {"#21262d" if is_dark else "#ffffff"} !important;
            color: {text_primary} !important;
            border: 1px solid {card_border} !important;
            box-shadow: {card_shadow} !important;
            border-radius: 8px !important;
            font-weight: 500 !important;
            text-align: left !important;
        }}
        div[data-testid="stButton"] > button *,
        .stButton > button *,
        button[data-testid="stBaseButton-secondary"] * {{
            color: {text_primary} !important;
        }}
        div[data-testid="stButton"] > button:hover,
        .stButton > button:hover,
        button[data-testid="stBaseButton-secondary"]:hover {{
            background-color: {"#30363d" if is_dark else "#f1f5f9"} !important;
            border-color: {tab_active_color} !important;
            color: {tab_active_color} !important;
        }}
        div[data-testid="stButton"] > button:hover *,
        .stButton > button:hover *,
        button[data-testid="stBaseButton-secondary"]:hover * {{
            color: {tab_active_color} !important;
        }}
        
        /* Active / Selected Button (Primary) */
        div[data-testid="stButton"] > button[data-testid="stBaseButton-primary"],
        .stButton > button[data-testid="stBaseButton-primary"],
        button[data-testid="stBaseButton-primary"] {{
            background: {"linear-gradient(135deg, #1f6feb 0%, #238636 100%)" if is_dark else "linear-gradient(135deg, #0969da 0%, #1a7f37 100%)"} !important;
            color: #ffffff !important;
            border: 1px solid {"#388bfd" if is_dark else "#0969da"} !important;
            border-radius: 8px !important;
            font-weight: 600 !important;
            box-shadow: 0 4px 14px rgba(0, 0, 0, 0.25) !important;
            text-align: left !important;
        }}
        div[data-testid="stButton"] > button[data-testid="stBaseButton-primary"] *,
        .stButton > button[data-testid="stBaseButton-primary"] *,
        button[data-testid="stBaseButton-primary"] * {{
            color: #ffffff !important;
        }}
        
        /* Code / ISIN Badges */
        code {{
            background-color: {"#21262d" if is_dark else "#eaeef2"} !important;
            color: {"#7ee787" if is_dark else "#0969da"} !important;
            border: 1px solid {card_border} !important;
            padding: 2px 6px !important;
            border-radius: 5px !important;
            font-size: 0.9em !important;
        }}
        
        /* Inputs & Controls */
        div[data-baseweb="select"] > div,
        div[data-baseweb="base-input"],
        input {{
            background-color: {input_bg} !important;
            color: {text_primary} !important;
            border-color: {card_border} !important;
        }}
        [data-testid="stFileUploader"] section {{
            background-color: {card_bg} !important;
            border-color: {card_border} !important;
        }}
        [data-testid="stFileUploader"] section * {{
            color: {text_primary} !important;
        }}
        div[data-testid="stExpander"] {{
            background-color: {card_bg} !important;
            border: 1px solid {card_border} !important;
            border-radius: 8px;
        }}
        div[data-testid="stExpander"] summary,
        div[data-testid="stExpander"] summary * {{
            color: {text_primary} !important;
        }}
    </style>
    """, unsafe_allow_html=True)

    PLOTLY_CONFIG = {
        'scrollZoom': True,
        'displayModeBar': True,
        'displaylogo': False,
        'responsive': True,
        'modeBarButtonsToAdd': [
            'drawline',
            'drawopenpath',
            'eraseshape'
        ],
        'toImageButtonOptions': {
            'format': 'png',
            'filename': 'quantumtrack_chart',
            'height': 600,
            'width': 1000,
            'scale': 2
        }
    }

    # Core Dashboard Rendering Function (Fires silently via fragment every 30s)
    def render_content():
        mtime = os.path.getmtime(data_source) if isinstance(data_source, str) and os.path.exists(data_source) else 0
        df = load_and_process_csv(data_source, mtime=mtime)
        
        # READ FROM IN-MEMORY CACHE INSTANTLY (0.0001 seconds, Zero Network Wait)
        with QUOTES_LOCK:
            quotes = dict(GLOBAL_QUOTES)
        
        # Portfolio State Engine (Calculate Holdings & Flows)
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
        
        for idx, row in df.iterrows():
            t_type = str(row['type']).strip()
            amt = float(row['amount'])
            fee = abs(float(row['fee'])) if pd.notna(row['fee']) else 0.0
            tax = abs(float(row['tax'])) if pd.notna(row['tax']) else 0.0
            total_fees += fee
            total_taxes += tax
            
            if t_type in ['CUSTOMER_INPAYMENT', 'TRANSFER_INBOUND', 'TRANSFER_INSTANT_INBOUND']:
                total_deposits += amt
            elif t_type == 'INTEREST_PAYMENT':
                total_interest += amt
            elif t_type == 'DIVIDEND':
                total_dividends += amt
            elif t_type == 'BUY':
                sym = row['symbol']
                shares = float(row['shares'])
                price = float(row['price'])
                buy_cost = abs(amt)
                total_buy_cash += buy_cost
                
                is_pac = 'Savings plan' in str(row['description'])
                
                if sym not in holdings:
                    holdings[sym] = {
                        'symbol': sym,
                        'name': row['name'] or sym,
                        'asset_class': row['asset_class'] or 'OTHER',
                        'shares': 0.0,
                        'total_cost': 0.0,
                        'spot_fees': 0.0,
                        'spot_count': 0,
                        'pac_count': 0,
                        'buy_events': [],
                        'pmc_history': []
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
                    'datetime': row['datetime'],
                    'shares': shares,
                    'price': price,
                    'amount': buy_cost,
                    'fee': fee,
                    'is_pac': is_pac,
                    'pmc_after': current_pmc
                })
                holdings[sym]['pmc_history'].append({
                    'datetime': row['datetime'],
                    'pmc': current_pmc,
                    'shares': holdings[sym]['shares']
                })
                
            elif t_type == 'SELL':
                sym = row['symbol']
                sell_shares = abs(float(row['shares']))
                total_sell_cash += amt
                if sym in holdings and holdings[sym]['shares'] > 0:
                    avg_cost = holdings[sym]['total_cost'] / holdings[sym]['shares']
                    cost_basis = avg_cost * sell_shares
                    proceeds = amt
                    pnl = proceeds - cost_basis - fee
                    realized_pnl += pnl
                    holdings[sym]['shares'] -= sell_shares
                    holdings[sym]['total_cost'] -= cost_basis
                    
                    if holdings[sym]['shares'] <= 1e-5:
                        holdings[sym]['shares'] = 0.0
                        holdings[sym]['total_cost'] = 0.0
                        
            elif t_type == 'WARRANT_EXERCISE':
                sym = row['symbol']
                if sym in holdings:
                    holdings[sym]['shares'] = 0.0
                    holdings[sym]['total_cost'] = 0.0

        uninvested_cash = total_deposits + total_dividends + total_interest + total_sell_cash - total_buy_cash - total_withdrawals

        active_holdings = []
        total_market_value = 0.0
        total_invested_capital = 0.0
        
        for sym, data in holdings.items():
            if data['shares'] > 0.0001:
                shares = data['shares']
                pmc = data['total_cost'] / shares
                total_cost = data['total_cost']
                total_invested_capital += total_cost
                
                quote_info = quotes.get(sym, {})
                live_price = quote_info.get('price')
                
                # Fallback to last known buy price if not ready yet
                if live_price is None or live_price <= 0:
                    last_buy_price = data['buy_events'][-1]['price'] if data['buy_events'] else pmc
                    live_price = last_buy_price
                    
                market_val = shares * live_price
                total_market_value += market_val
                
                unrealized_pnl = market_val - total_cost
                unrealized_pnl_pct = (unrealized_pnl / total_cost * 100) if total_cost > 0 else 0.0
                
                active_holdings.append({
                    'symbol': sym,
                    'name': data['name'],
                    'asset_class': data['asset_class'],
                    'shares': shares,
                    'pmc': pmc,
                    'live_price': live_price,
                    'total_cost': total_cost,
                    'market_value': market_val,
                    'unrealized_pnl': unrealized_pnl,
                    'unrealized_pnl_pct': unrealized_pnl_pct,
                    'change_24h': quote_info.get('change_pct', 0.0),
                    'spot_fees': data.get('spot_fees', 0.0),
                    'spot_count': data.get('spot_count', 0),
                    'pac_count': data.get('pac_count', 0),
                    'buy_events': data['buy_events'],
                    'pmc_history': data['pmc_history']
                })
                
        df_holdings = pd.DataFrame(active_holdings)
        if not df_holdings.empty:
            df_holdings['weight'] = (df_holdings['market_value'] / total_market_value) * 100
            
        total_latent_pnl = total_market_value - total_invested_capital
        total_latent_pnl_pct = (total_latent_pnl / total_invested_capital * 100) if total_invested_capital > 0 else 0.0
        # Trade Republic Portfolio P&L (Latente + Realizzato, esattamente come nel grafico home di Trade Republic)
        tr_pnl = total_latent_pnl + realized_pnl
        net_cash_profit = tr_pnl + total_dividends + total_interest - total_fees - total_taxes
        total_spot_fees = sum(d.get('spot_fees', 0.0) for d in holdings.values())
        total_spot_orders = sum(d.get('spot_count', 0) for d in holdings.values())
        
        # ---------------- HEADER & TOP KPI CARDS ----------------
        st.markdown("## 📊 Dashboard Portafoglio Trade Republic")
        st.markdown(f"<p class='subtext' style='margin-bottom: 20px;'>Prezzi allineati in tempo reale continuo con Lang & Schwarz / Tradegate.</p>", unsafe_allow_html=True)
        
        kpi1, kpi2, kpi3, kpi4, kpi5 = st.columns(5)
        
        with kpi1:
            st.markdown(f"""
            <div class="kpi-card">
                <div class="kpi-label">Valore Titoli (Investimenti)</div>
                <div class="kpi-value">{total_market_value:,.2f} €</div>
                <div class="kpi-sub"><span class="badge-neutral">Liquidità: {uninvested_cash:,.2f} €</span></div>
            </div>
            """, unsafe_allow_html=True)
            
        with kpi2:
            badge_cls = "badge-pos" if total_latent_pnl >= 0 else "badge-neg"
            sign = "+" if total_latent_pnl >= 0 else ""
            st.markdown(f"""
            <div class="kpi-card">
                <div class="kpi-label">P&L Latente (Non Realizzato)</div>
                <div class="kpi-value">{sign}{total_latent_pnl:,.2f} €</div>
                <div class="kpi-sub"><span class="{badge_cls}">{sign}{total_latent_pnl_pct:.2f}%</span></div>
            </div>
            """, unsafe_allow_html=True)
            
        with kpi3:
            r_badge = "badge-pos" if realized_pnl >= 0 else "badge-neg"
            r_sign = "+" if realized_pnl >= 0 else ""
            st.markdown(f"""
            <div class="kpi-card">
                <div class="kpi-label">P&L Realizzato</div>
                <div class="kpi-value">{r_sign}{realized_pnl:,.2f} €</div>
                <div class="kpi-sub"><span class="{r_badge}">Chiusure: Solana</span></div>
            </div>
            """, unsafe_allow_html=True)
            
        with kpi4:
            st.markdown(f"""
            <div class="kpi-card">
                <div class="kpi-label">Rendita Passiva Incassata</div>
                <div class="kpi-value">{(total_dividends + total_interest):,.2f} €</div>
                <div class="kpi-sub"><span class="badge-neutral">Div: {total_dividends:.2f}€ | Int: {total_interest:.2f}€</span></div>
            </div>
            """, unsafe_allow_html=True)
            
        with kpi5:
            tr_badge = "badge-pos" if tr_pnl >= 0 else "badge-neg"
            tr_sign = "+" if tr_pnl >= 0 else ""
            st.markdown(f"""
            <div class="kpi-card">
                <div class="kpi-label">P&L Portafoglio (Trade Republic)</div>
                <div class="kpi-value">{tr_sign}{tr_pnl:,.2f} €</div>
                <div class="kpi-sub"><span class="{tr_badge}">Netto cassa: {net_cash_profit:+,.2f}€ (Comm. Spot: -{total_spot_fees:.2f}€)</span></div>
            </div>
            """, unsafe_allow_html=True)

        st.markdown("<br>", unsafe_allow_html=True)
        
        # ---------------- TABS NAVIGATION ----------------
        tab1, tab2, tab3, tab4, tab5 = st.tabs([
            "📈 Analisi PMC & Piani di Accumulo (PAC)",
            "🌐 Andamento & Benchmark Live",
            "🥧 Asset Allocation & Pesi",
            "💰 Rendita Passiva & Interessi",
            "📋 Registro Transazioni Trade Republic"
        ])
        
        # ---------------- TAB 1: ANALISI PMC (RISORSE IN COLONNA SELEZIONABILI) ----------------
        with tab1:
            st.markdown("### 🎯 Analisi PMC & Storico Acquisti")
            st.markdown(f"<p class='subtext'>Seleziona una risorsa dalla colonna a sinistra per analizzare il Prezzo Medio di Carico e l'effetto PAC.</p>", unsafe_allow_html=True)
            
            # 2-Column Layout: Left = Selectable Resources List, Right = Details
            col_list, col_detail = st.columns([1, 2.6])
            
            # Setup session state for selected resource
            if 'selected_symbol' not in st.session_state or st.session_state['selected_symbol'] not in df_holdings['symbol'].values:
                st.session_state['selected_symbol'] = df_holdings.iloc[0]['symbol']
                
            with col_list:
                st.markdown("#### 📂 Risorse in Portafoglio")
                
                # Render resources as a vertical selectable list with Company/ETF Logos
                for _, asset_row in df_holdings.sort_values('market_value', ascending=False).iterrows():
                    sym = asset_row['symbol']
                    name = asset_row['name']
                    mv = asset_row['market_value']
                    pnl_pct = asset_row['unrealized_pnl_pct']
                    logo = ASSET_LOGOS.get(sym, "https://www.google.com/s2/favicons?domain=traderepublic.com&sz=128")
                    
                    is_selected = (sym == st.session_state['selected_symbol'])
                    btn_type = "primary" if is_selected else "secondary"
                    
                    c_logo, c_btn = st.columns([0.22, 0.78])
                    with c_logo:
                        st.markdown(f'<div style="padding-top: 5px;"><img src="{logo}" style="width: 32px; height: 32px; border-radius: 6px; background: #ffffff; padding: 2px; border: 1px solid {card_border}; box-shadow: 0 1px 4px rgba(0,0,0,0.1);"></div>', unsafe_allow_html=True)
                    with c_btn:
                        label = f"{name}\n{mv:,.2f} € | {pnl_pct:+.2f}%"
                        if st.button(label, key=f"btn_asset_{sym}", width="stretch", type=btn_type):
                            st.session_state['selected_symbol'] = sym
                            st.rerun()
                        
            with col_detail:
                selected_sym = st.session_state['selected_symbol']
                selected_data = df_holdings[df_holdings['symbol'] == selected_sym].iloc[0]
                detail_logo = ASSET_LOGOS.get(selected_sym, "https://www.google.com/s2/favicons?domain=traderepublic.com&sz=128")
                
                # Header with large crisp company logo
                st.markdown(f"""
                <div style="display: flex; align-items: center; gap: 14px; margin-bottom: 14px;">
                    <img src="{detail_logo}" style="width: 44px; height: 44px; border-radius: 9px; border: 1px solid {card_border}; background: #ffffff; padding: 3px; box-shadow: {card_shadow};">
                    <div>
                        <h3 style="margin: 0; padding: 0; font-size: 1.4rem; color: {text_primary};">{selected_data['name']}</h3>
                        <span class="subtext" style="font-size: 0.88rem;"><code>{selected_data['symbol']}</code> • {selected_data['asset_class']}</span>
                    </div>
                </div>
                """, unsafe_allow_html=True)
                
                # Sub-metrics for selected asset including total market value in Euros
                dist_pmc = ((selected_data['live_price'] - selected_data['pmc']) / selected_data['pmc']) * 100 if selected_data['pmc'] > 0 else 0.0
                m1, m2, m3, m4, m5, m6 = st.columns(6)
                m1.metric("Valore Totale (€)", f"{selected_data['market_value']:,.2f} €", f"Investiti: {selected_data['total_cost']:,.2f} €", delta_color="off")
                m2.metric("Quote Detenute", f"{selected_data['shares']:.4f}")
                m3.metric("Prezzo Medio (PMC)", f"{selected_data['pmc']:.2f} €", f"Dist: {dist_pmc:+.2f}%", delta_color="normal")
                m4.metric("Prezzo Attuale Live", f"{selected_data['live_price']:.2f} €", f"{selected_data['change_24h']:+.2f}% (24h)")
                m5.metric("P&L Strumento", f"{selected_data['unrealized_pnl']:+.2f} €", f"{selected_data['unrealized_pnl_pct']:+.2f}%")
                spot_c = selected_data.get('spot_count', 0)
                spot_lbl = f"{spot_c} ordini spot" if spot_c > 0 else "0€ (Solo PAC)"
                m6.metric("Commissioni Spot", f"{selected_data.get('spot_fees', 0.0):.2f} €", spot_lbl, delta_color="off")
                
                # Chart: PMC evolution vs Market Price
                events_df = pd.DataFrame(selected_data['buy_events'])
                events_df['date'] = pd.to_datetime(events_df['datetime']).dt.tz_convert('Europe/Berlin').dt.tz_localize(None)
                events_df['cum_shares'] = events_df['shares'].cumsum()
                events_df['cum_invested'] = events_df['amount'].abs().cumsum()
                
                # 1. GRAFICO SUPERIORE: Prezzo Storico di Mercato, PMC ed Esecuzioni Ordini
                fig_pmc = go.Figure()
                
                # Fetch cached 1-year history (instant, never causes 30s delays)
                hist = fetch_asset_history(selected_sym)
                if hist is not None and not hist.empty:
                    fig_pmc.add_trace(go.Scatter(
                        x=hist.index,
                        y=hist['Close'],
                        mode='lines',
                        name='Prezzo Storico Mercato (€)',
                        line=dict(color=line_market, width=1.5, dash='dot'),
                        opacity=0.75,
                        hovertemplate="Prezzo Mercato: %{y:.2f} €<extra></extra>"
                    ))
                    
                fig_pmc.add_trace(go.Scatter(
                    x=events_df['date'],
                    y=events_df['pmc_after'],
                    mode='lines+markers',
                    line_shape='hv',
                    name='Evoluzione PMC (€)',
                    line=dict(color=line_pmc, width=3),
                    marker=dict(size=6, color=line_pmc),
                    hovertemplate="PMC: %{y:.2f} €<extra></extra>"
                ))
                
                pac_events = events_df[events_df['is_pac']]
                man_events = events_df[~events_df['is_pac']]
                
                if not pac_events.empty:
                    pac_events = pac_events.copy()
                    pac_events['d_fmt'] = pac_events['date'].dt.strftime('%d/%m/%Y %H:%M')
                    pac_events['q_fmt'] = pac_events['shares'].apply(lambda x: f"{x:.4f}")
                    pac_events['p_fmt'] = pac_events['price'].apply(lambda x: f"{x:.2f} €")
                    pac_events['a_fmt'] = pac_events['amount'].apply(lambda x: f"{x:.2f} €")
                    pac_events['pmc_fmt'] = pac_events['pmc_after'].apply(lambda x: f"{x:.2f} €")
                    pac_events['cum_fmt'] = pac_events['cum_invested'].apply(lambda x: f"{x:,.2f} €")
                    pac_cdata = pac_events[['d_fmt', 'q_fmt', 'p_fmt', 'a_fmt', 'pmc_fmt', 'cum_fmt']].to_numpy()
                    
                    fig_pmc.add_trace(go.Scatter(
                        x=pac_events['date'],
                        y=pac_events['price'],
                        mode='markers',
                        name='Esecuzione PAC (0€ Fee)',
                        marker=dict(symbol='triangle-up', size=14, color=color_pac, line=dict(width=1.5, color='#ffffff')),
                        customdata=pac_cdata,
                        hoverinfo="all",
                        hoverlabel=dict(bgcolor="#1c2128" if is_dark else "#ffffff", bordercolor=color_pac, font=dict(color=text_primary, size=13)),
                        hovertemplate=(
                            "<b>🟢 Esecuzione PAC (0€ Fee)</b><br>"
                            "📅 Data: <b>%{customdata[0]}</b><br>"
                            "📦 Quote Acquistate: <b>%{customdata[1]}</b><br>"
                            "💶 Prezzo Eseguito: <b>%{customdata[2]}</b><br>"
                            "💰 Controvalore Ordine: <b>%{customdata[3]}</b><br>"
                            "📈 Totale Cumulato: <b>%{customdata[5]}</b><br>"
                            "🎟️ Commissione: <b>0,00 € (Gratis PAC)</b><br>"
                            "🎯 Nuovo PMC: <b>%{customdata[4]}</b>"
                            "<extra></extra>"
                        )
                    ))
                    
                if not man_events.empty:
                    man_events = man_events.copy()
                    man_events['d_fmt'] = man_events['date'].dt.strftime('%d/%m/%Y %H:%M')
                    man_events['q_fmt'] = man_events['shares'].apply(lambda x: f"{x:.4f}")
                    man_events['p_fmt'] = man_events['price'].apply(lambda x: f"{x:.2f} €")
                    man_events['a_fmt'] = man_events['amount'].apply(lambda x: f"{x:.2f} €")
                    man_events['pmc_fmt'] = man_events['pmc_after'].apply(lambda x: f"{x:.2f} €")
                    man_events['fee_fmt'] = man_events['fee'].apply(lambda x: f"{abs(float(x)):.2f} €" if abs(float(x)) > 0 else "1.00 €")
                    man_events['cum_fmt'] = man_events['cum_invested'].apply(lambda x: f"{x:,.2f} €")
                    man_cdata = man_events[['d_fmt', 'q_fmt', 'p_fmt', 'a_fmt', 'pmc_fmt', 'fee_fmt', 'cum_fmt']].to_numpy()
                    
                    fig_pmc.add_trace(go.Scatter(
                        x=man_events['date'],
                        y=man_events['price'],
                        mode='markers',
                        name='Acquisto Spot (1€ Fee)',
                        marker=dict(symbol='circle', size=14, color=color_man, line=dict(width=1.5, color='#ffffff')),
                        customdata=man_cdata,
                        hoverinfo="all",
                        hoverlabel=dict(bgcolor="#1c2128" if is_dark else "#ffffff", bordercolor=color_man, font=dict(color=text_primary, size=13)),
                        hovertemplate=(
                            "<b>🟣 Acquisto Spot (Manuale)</b><br>"
                            "📅 Data: <b>%{customdata[0]}</b><br>"
                            "📦 Quote Acquistate: <b>%{customdata[1]}</b><br>"
                            "💶 Prezzo Eseguito: <b>%{customdata[2]}</b><br>"
                            "💰 Controvalore Ordine: <b>%{customdata[3]}</b><br>"
                            "📈 Totale Cumulato: <b>%{customdata[6]}</b><br>"
                            "🎟️ Commissione Pagata: <b>%{customdata[5]}</b><br>"
                            "🎯 Nuovo PMC: <b>%{customdata[4]}</b>"
                            "<extra></extra>"
                        )
                    ))
                    
                ref_color = color_pac if selected_data['live_price'] >= selected_data['pmc'] else "#cf222e"
                fig_pmc.add_hline(
                    y=selected_data['live_price'],
                    line_dash="dash",
                    line_color=ref_color,
                    annotation_text=f"Live: {selected_data['live_price']:.2f} €",
                    annotation_position="bottom right",
                    annotation_font_color=text_primary
                )
                
                fig_pmc.update_layout(
                    template=plotly_template,
                    paper_bgcolor='rgba(0,0,0,0)',
                    plot_bgcolor=plotly_bg,
                    font=dict(color=text_primary),
                    title=dict(
                        text=f"1. Prezzo di Mercato, PMC & Acquisti • {selected_data['name']}",
                        font=dict(color=text_primary, size=15)
                    ),
                    xaxis=dict(
                        title="Data",
                        color=text_primary,
                        tickfont=dict(color=text_secondary),
                        showgrid=True,
                        gridcolor="#e1e4e8" if not is_dark else "#30363d",
                        fixedrange=False
                    ),
                    yaxis=dict(
                        title="Prezzo Unitario (€)",
                        color=text_primary,
                        tickfont=dict(color=text_secondary),
                        showgrid=True,
                        gridcolor="#e1e4e8" if not is_dark else "#30363d",
                        fixedrange=False
                    ),
                    dragmode="zoom",
                    hovermode="closest",
                    hoverdistance=100,
                    spikedistance=100,
                    height=390,
                    margin=dict(l=20, r=20, t=50, b=20),
                    legend=dict(
                        orientation="h",
                        yanchor="bottom",
                        y=1.02,
                        xanchor="right",
                        x=1,
                        font=dict(color=text_primary)
                    )
                )
                
                st.plotly_chart(fig_pmc, width="stretch", config=PLOTLY_CONFIG)
                
                # 2. GRAFICO INFERIORE: Capitale Investito vs Controvalore di Mercato nel Tempo
                has_mv_series = False
                ci_dates = []
                ci_vals = []
                mv_dates = []
                mv_vals = []
                
                if hist is not None and not hist.empty and len(events_df) > 0:
                    try:
                        hist_df = hist.copy()
                        if hist_df.index.tz is not None:
                            hist_df.index = hist_df.index.tz_convert(None)
                        first_buy = events_df['date'].min()
                        hist_active = hist_df[hist_df.index >= first_buy.floor('D')].reset_index()
                        
                        if not hist_active.empty:
                            hist_active['Date_d'] = pd.to_datetime(hist_active['Date'].dt.strftime('%Y-%m-%d'))
                            ev_copy = events_df.copy()
                            ev_copy['date_d'] = pd.to_datetime(ev_copy['date'].dt.strftime('%Y-%m-%d'))
                            daily_ev = ev_copy.groupby('date_d')[['cum_shares', 'cum_invested']].last().reset_index()
                            
                            merged_hist = pd.merge_asof(
                                hist_active.sort_values('Date_d'),
                                daily_ev.sort_values('date_d'),
                                left_on='Date_d',
                                right_on='date_d',
                                direction='backward'
                            )
                            merged_hist['market_val'] = merged_hist['cum_shares'] * merged_hist['Close']
                            
                            # Ultimo punto live di oggi se disponibile
                            last_row = merged_hist.iloc[-1]
                            today_d = pd.Timestamp.now().floor('D')
                            if last_row['Date_d'] < today_d:
                                today_row = pd.DataFrame([{
                                    'Date_d': today_d,
                                    'Close': selected_data['live_price'],
                                    'cum_shares': selected_data['shares'],
                                    'cum_invested': selected_data['total_cost'],
                                    'market_val': selected_data['market_value']
                                }])
                                merged_hist = pd.concat([merged_hist, today_row], ignore_index=True)
                                
                            ci_dates = list(merged_hist['Date_d'])
                            ci_vals = list(merged_hist['cum_invested'])
                            mv_dates = list(merged_hist['Date_d'])
                            mv_vals = list(merged_hist['market_val'])
                            has_mv_series = True
                    except Exception:
                        has_mv_series = False
                
                if not has_mv_series:
                    ci_dates = list(events_df['date'])
                    ci_vals = list(events_df['cum_invested'])
                    mv_dates = list(events_df['date'])
                    mv_vals = list(events_df['cum_shares'] * events_df['price'])
                    if len(ci_dates) > 0:
                        ci_dates.append(pd.Timestamp.now())
                        ci_vals.append(selected_data['total_cost'])
                        mv_dates.append(pd.Timestamp.now())
                        mv_vals.append(selected_data['market_value'])
                        
                fig_val = go.Figure()
                
                # Traccia Capitale Investito (€)
                fig_val.add_trace(go.Scatter(
                    x=ci_dates,
                    y=ci_vals,
                    mode='lines',
                    line_shape='hv',
                    name='Capitale Investito Totale (€)',
                    line=dict(color='#d29922' if is_dark else '#b08800', width=2),
                    hovertemplate="Capitale Investito: %{y:,.2f} €<extra></extra>"
                ))
                
                # Traccia Controvalore Totale nel Tempo (€)
                fig_val.add_trace(go.Scatter(
                    x=mv_dates,
                    y=mv_vals,
                    mode='lines',
                    name='Controvalore Totale nel Tempo (€)',
                    line=dict(color='#3fb950' if is_dark else '#1a7f37', width=2.5),
                    hovertemplate="Controvalore Totale: %{y:,.2f} €<extra></extra>"
                ))
                
                fig_val.update_layout(
                    template=plotly_template,
                    paper_bgcolor='rgba(0,0,0,0)',
                    plot_bgcolor=plotly_bg,
                    font=dict(color=text_primary),
                    title=dict(
                        text=f"2. Evoluzione Valore Totale: Capitale Investito vs Controvalore di Mercato • {selected_data['name']}",
                        font=dict(color=text_primary, size=15)
                    ),
                    xaxis=dict(
                        title="Data",
                        color=text_primary,
                        tickfont=dict(color=text_secondary),
                        showgrid=True,
                        gridcolor="#e1e4e8" if not is_dark else "#30363d",
                        fixedrange=False
                    ),
                    yaxis=dict(
                        title="Valore (€)",
                        color=text_primary,
                        tickfont=dict(color=text_secondary),
                        showgrid=True,
                        gridcolor="#e1e4e8" if not is_dark else "#30363d",
                        fixedrange=False
                    ),
                    dragmode="zoom",
                    hovermode="x unified",
                    hoverlabel=dict(
                        bgcolor="#1c2128" if is_dark else "#ffffff",
                        font_color="#f0f6fc" if is_dark else "#1f2328"
                    ),
                    height=340,
                    margin=dict(l=20, r=20, t=50, b=20),
                    legend=dict(
                        orientation="h",
                        yanchor="bottom",
                        y=1.02,
                        xanchor="right",
                        x=1,
                        font=dict(color=text_primary)
                    )
                )
                
                st.plotly_chart(fig_val, width="stretch", config=PLOTLY_CONFIG)
                
                # Purchase History Table
                with st.expander(f"Storico esecuzioni PAC e acquisti ({len(events_df)} ordini • Commissioni Spot: {selected_data.get('spot_fees', 0.0):.2f} €)"):
                    disp_events = events_df.copy()
                    disp_events['Tipo Ordine'] = disp_events['is_pac'].apply(lambda x: 'PAC Ricorrente (0€ Fee)' if x else 'Acquisto Spot (1€ Fee)')
                    disp_events['Data'] = disp_events['date'].dt.strftime('%d/%m/%Y %H:%M')
                    disp_events['Prezzo Eseguito (€)'] = disp_events['price'].apply(lambda x: f"{x:.2f} €")
                    disp_events['Quote'] = disp_events['shares'].apply(lambda x: f"{x:.4f}")
                    disp_events['Controvalore (€)'] = disp_events['amount'].apply(lambda x: f"{x:.2f} €")
                    disp_events['Capitale Cumulativo (€)'] = disp_events['cum_invested'].apply(lambda x: f"{x:,.2f} €")
                    disp_events['Commissione (€)'] = disp_events.apply(
                        lambda r: f"{abs(float(r['fee'])):.2f} €" if abs(float(r['fee'])) > 0 else ("0,00 €" if r['is_pac'] else "1,00 €"),
                        axis=1
                    )
                    disp_events['Nuovo PMC (€)'] = disp_events['pmc_after'].apply(lambda x: f"{x:.2f} €")
                    
                    st.dataframe(
                        disp_events[['Data', 'Tipo Ordine', 'Quote', 'Prezzo Eseguito (€)', 'Controvalore (€)', 'Capitale Cumulativo (€)', 'Commissione (€)', 'Nuovo PMC (€)']].iloc[::-1],
                        width="stretch",
                        hide_index=True
                    )

        # ---------------- TAB 2: ANDAMENTO & BENCHMARK ----------------
        with tab2:
            st.markdown("### 🌐 Confronto Performance Portafoglio vs Benchmark")
            st.markdown(f"<p class='subtext'>Confronta la crescita percentuale del tuo portafoglio rispetto ai principali indici mondiali e di settore (Base 100).</p>", unsafe_allow_html=True)
            
            col_b1, col_b2 = st.columns([1.8, 3.2])
            with col_b1:
                benchmark_choice = st.selectbox(
                    "Scegli Benchmark di Mercato",
                    list(BENCHMARK_MAP.keys()),
                    index=0,
                    key="tab_benchmark_choice"
                )
            with col_b2:
                bench_desc = {
                    "MSCI World (URTH)": "🌍 <b>Azionario Globale:</b> Oltre 1.500 società dei 23 Paesi sviluppati mondiali.",
                    "NASDAQ-100 (^NDX)": "💻 <b>Tech & Growth:</b> Le 100 maggiori società tecnologiche (ottimo per ASML, Nvidia, chip).",
                    "S&P 500 (^GSPC)": "🇺🇸 <b>Wall Street:</b> Le 500 maggiori aziende quotate negli Stati Uniti.",
                    "Semiconductor Sector (SMH)": "⚡ <b>Semiconduttori:</b> Indice puro dei semiconduttori globali (VanEck Semiconductor)."
                }.get(benchmark_choice, "")
                st.markdown(f"""
                <div style='padding: 10px 14px; margin-top: 26px; border-radius: 8px; background: {"rgba(255,255,255,0.05)" if is_dark else "rgba(0,0,0,0.03)"}; border: 1px solid {"#30363d" if is_dark else "#e1e4e8"}; font-size: 0.85rem; color: {text_secondary};'>
                    {bench_desc}
                </div>
                """, unsafe_allow_html=True)
            
            df_buys = df[df['type'] == 'BUY'].copy()
            df_buys['cum_invested'] = df_buys['amount'].abs().cumsum()
            
            min_date = df['datetime'].min().strftime('%Y-%m-%d')
            bench_sym = BENCHMARK_MAP[benchmark_choice]
            bench_hist = fetch_benchmark_data(bench_sym, min_date)
            
            fig_bench = go.Figure()
            if not bench_hist.empty:
                fig_bench.add_trace(go.Scatter(
                    x=bench_hist.index,
                    y=bench_hist['Normalized'],
                    mode='lines',
                    name=f"Benchmark: {benchmark_choice}",
                    line=dict(color=color_bench, width=2)
                ))
                
            fig_bench.update_layout(
                template=plotly_template,
                paper_bgcolor='rgba(0,0,0,0)',
                plot_bgcolor=plotly_bg,
                font=dict(color=text_primary),
                title=dict(
                    text=f"Andamento Storico Normalizzato vs {benchmark_choice}",
                    font=dict(color=text_primary, size=15)
                ),
                xaxis=dict(
                    title="Data",
                    color=text_primary,
                    tickfont=dict(color=text_secondary),
                    showgrid=True,
                    gridcolor="#e1e4e8" if not is_dark else "#30363d",
                    fixedrange=False
                ),
                yaxis=dict(
                    title="Rendimento Base 100",
                    color=text_primary,
                    tickfont=dict(color=text_secondary),
                    showgrid=True,
                    gridcolor="#e1e4e8" if not is_dark else "#30363d",
                    fixedrange=False
                ),
                dragmode="zoom",
                hovermode="x unified",
                height=440,
                margin=dict(l=20, r=20, t=50, b=20),
                legend=dict(font=dict(color=text_primary))
            )
            st.plotly_chart(fig_bench, width="stretch", config=PLOTLY_CONFIG)
            
            st.markdown("---")
            st.markdown("### 📊 Evoluzione del Valore Cumulativo per Singolo Asset")
            st.markdown(f"<p class='subtext'>Progressione temporale del capitale investito per ciascun asset in portafoglio. Visualizza l'accumulo cumulativo a strati oppure confronta le curve individuali.</p>", unsafe_allow_html=True)
            
            # Build cumulative asset cost basis time series
            asset_costs = {}
            records = []
            for _, row in df.iterrows():
                t_type = row.get('type')
                if t_type not in ['BUY', 'SELL', 'WARRANT_EXERCISE']:
                    continue
                sym = row.get('symbol')
                if pd.isna(sym):
                    continue
                name = row.get('name') if pd.notna(row.get('name')) and str(row.get('name')).strip() else sym
                amt = abs(float(row.get('amount', 0.0)))
                shares = abs(float(row.get('shares', 0.0)))
                
                if sym not in asset_costs:
                    asset_costs[sym] = {'name': name, 'shares': 0.0, 'total_cost': 0.0}
                    
                if t_type == 'BUY':
                    asset_costs[sym]['shares'] += shares
                    asset_costs[sym]['total_cost'] += amt
                elif t_type == 'SELL':
                    if asset_costs[sym]['shares'] > 0:
                        avg_cost = asset_costs[sym]['total_cost'] / asset_costs[sym]['shares']
                        cost_basis = avg_cost * min(shares, asset_costs[sym]['shares'])
                        asset_costs[sym]['shares'] -= shares
                        asset_costs[sym]['total_cost'] = max(0.0, asset_costs[sym]['total_cost'] - cost_basis)
                elif t_type == 'WARRANT_EXERCISE':
                    asset_costs[sym]['shares'] = 0.0
                    asset_costs[sym]['total_cost'] = 0.0
                    
                snap = {'datetime': row['datetime']}
                for s, d in asset_costs.items():
                    snap[d['name']] = d['total_cost']
                records.append(snap)

            snap_df = pd.DataFrame(records).fillna(0.0)
            if not snap_df.empty:
                snap_df = snap_df.drop_duplicates(subset=['datetime'], keep='last').reset_index(drop=True)
                latest_vals = snap_df.iloc[-1].drop('datetime')
                sorted_assets = latest_vals.sort_values(ascending=False).index.tolist()
            else:
                sorted_assets = []

            cap_chart_mode = st.radio(
                "Modalità grafico cumulativo:",
                [
                    "Area Cumulativa Impilata (Stacked)",
                    "Confronto Linee Singoli Asset",
                    "Totale Portafoglio Aggregato"
                ],
                horizontal=True,
                index=0,
                key="cap_chart_mode"
            )

            # High-contrast harmonious palette for assets
            asset_palette = [
                '#388bfd', '#2ea043', '#f0883e', '#a371f7', '#f778ba',
                '#56d4dd', '#d29922', '#bc8cff', '#58a6ff', '#3fb950',
                '#ec6547', '#db61a2'
            ] if is_dark else [
                '#0969da', '#1a7f37', '#bc4c00', '#8250df', '#bf3989',
                '#1f883d', '#9a6700', '#6e40c9', '#0550ae', '#116329',
                '#cf222e', '#8250df'
            ]

            fig_cum = go.Figure()

            if cap_chart_mode == "Area Cumulativa Impilata (Stacked)":
                for idx, asset in enumerate(sorted_assets):
                    if snap_df[asset].max() > 0:
                        fig_cum.add_trace(go.Scatter(
                            x=snap_df['datetime'],
                            y=snap_df[asset],
                            name=asset,
                            mode='lines',
                            stackgroup='one',
                            line=dict(width=1.5, color=asset_palette[idx % len(asset_palette)]),
                            hovertemplate='%{y:,.2f} €'
                        ))
                chart_title = "Evoluzione Cumulativa del Capitale per Singolo Asset (Area Impilata - €)"
            elif cap_chart_mode == "Confronto Linee Singoli Asset":
                for idx, asset in enumerate(sorted_assets):
                    if snap_df[asset].max() > 0:
                        fig_cum.add_trace(go.Scatter(
                            x=snap_df['datetime'],
                            y=snap_df[asset],
                            name=asset,
                            mode='lines',
                            line=dict(width=2, color=asset_palette[idx % len(asset_palette)]),
                            hovertemplate='%{y:,.2f} €'
                        ))
                chart_title = "Confronto Temporale del Capitale Investito per Singolo Asset (€)"
            else:
                fig_cum.add_trace(go.Scatter(
                    x=df_buys['datetime'],
                    y=df_buys['cum_invested'],
                    name="Totale Portafoglio",
                    mode='lines',
                    fill='tozeroy',
                    line=dict(color=color_cap_line, width=2),
                    fillcolor=color_cap_fill,
                    hovertemplate='%{y:,.2f} €'
                ))
                chart_title = "Evoluzione del Capitale Totale Investito nel Tempo (€)"

            fig_cum.update_layout(
                template=plotly_template,
                paper_bgcolor='rgba(0,0,0,0)',
                plot_bgcolor=plotly_bg,
                font=dict(color=text_primary),
                title=dict(
                    text=chart_title,
                    font=dict(color=text_primary, size=15)
                ),
                xaxis=dict(
                    title="Data",
                    color=text_primary,
                    tickfont=dict(color=text_secondary),
                    showgrid=True,
                    gridcolor="#e1e4e8" if not is_dark else "#30363d",
                    fixedrange=False
                ),
                yaxis=dict(
                    title="Capitale Investito (€)",
                    color=text_primary,
                    tickfont=dict(color=text_secondary),
                    showgrid=True,
                    gridcolor="#e1e4e8" if not is_dark else "#30363d",
                    fixedrange=False
                ),
                hoverlabel=dict(
                    bgcolor="#1c2128" if is_dark else "#ffffff",
                    font_color="#f0f6fc" if is_dark else "#1f2328"
                ),
                dragmode="zoom",
                hovermode="x unified",
                height=420,
                margin=dict(l=20, r=20, t=50, b=20),
                legend=dict(font=dict(color=text_primary))
            )
            st.plotly_chart(fig_cum, width="stretch", config=PLOTLY_CONFIG)

        # ---------------- TAB 3: ASSET ALLOCATION ----------------
        with tab3:
            st.markdown("### 🥧 Ripartizione del Portafoglio & Pesi")
            col_c1, col_c2 = st.columns([1, 1])
            
            palette = ['#58a6ff', '#bc8cff', '#3fb950', '#d29922'] if is_dark else ['#0969da', '#8250df', '#1a7f37', '#d29922']
            
            with col_c1:
                fig_class = px.pie(
                    df_holdings,
                    values='market_value',
                    names='asset_class',
                    hole=0.55,
                    title="Esposizione per Asset Class",
                    color_discrete_sequence=palette,
                    template=plotly_template
                )
                fig_class.update_traces(textposition='inside', textinfo='percent+label')
                fig_class.update_layout(
                    paper_bgcolor='rgba(0,0,0,0)',
                    font=dict(color=text_primary),
                    title=dict(font=dict(color=text_primary, size=15)),
                    legend=dict(font=dict(color=text_primary)),
                    height=380,
                    margin=dict(l=20, r=20, t=50, b=20)
                )
                st.plotly_chart(fig_class, width="stretch", config=PLOTLY_CONFIG)
                
            with col_c2:
                fig_inst = px.pie(
                    df_holdings,
                    values='market_value',
                    names='name',
                    hole=0.55,
                    title="Esposizione per Singolo Strumento",
                    template=plotly_template
                )
                fig_inst.update_traces(textposition='inside', textinfo='percent+label')
                fig_inst.update_layout(
                    paper_bgcolor='rgba(0,0,0,0)',
                    font=dict(color=text_primary),
                    title=dict(font=dict(color=text_primary, size=15)),
                    legend=dict(font=dict(color=text_primary)),
                    height=380,
                    margin=dict(l=20, r=20, t=50, b=20)
                )
                st.plotly_chart(fig_inst, width="stretch", config=PLOTLY_CONFIG)
                
            st.markdown("#### Riepilogo Dettagliato delle Posizioni Aperte")
            disp_holdings = df_holdings.copy().sort_values('market_value', ascending=False)
            
            table_df = pd.DataFrame({
                'Strumento': disp_holdings['name'],
                'Simbolo / ISIN': disp_holdings['symbol'],
                'Classe': disp_holdings['asset_class'],
                'Peso (%)': disp_holdings['weight'].apply(lambda x: f"{x:.2f}%"),
                'Quote': disp_holdings['shares'].apply(lambda x: f"{x:.4f}"),
                'PMC (€)': disp_holdings['pmc'].apply(lambda x: f"{x:,.2f} €"),
                'Prezzo Live (€)': disp_holdings['live_price'].apply(lambda x: f"{x:,.2f} €"),
                'Totale Investito': disp_holdings['total_cost'].apply(lambda x: f"{x:,.2f} €"),
                'Controvalore Attuale': disp_holdings['market_value'].apply(lambda x: f"{x:,.2f} €"),
                'Commissioni Spot': disp_holdings['spot_fees'].apply(lambda x: f"{x:,.2f} €"),
                'P&L Latente (€)': disp_holdings['unrealized_pnl'].apply(lambda x: f"{x:+,.2f} €"),
                'P&L Latente (%)': disp_holdings['unrealized_pnl_pct'].apply(lambda x: f"{x:+.2f}%")
            })
            st.dataframe(table_df, width="stretch", hide_index=True)

        # ---------------- TAB 4: RENDITA PASSIVA ----------------
        with tab4:
            st.markdown("### 💰 Flussi di Rendita Passiva & Liquidità")
            col_p1, col_p2, col_p3, col_p4 = st.columns(4)
            col_p1.metric("Interessi Liquidità Trade Republic", f"{total_interest:.2f} €", "Accreditati su conto")
            col_p2.metric("Dividendi Azionari Ricevuti", f"{total_dividends:.2f} €", "NVIDIA, ASML, ecc.")
            col_p3.metric("Rendita Passiva Totale", f"{(total_interest + total_dividends):.2f} €", "Cash generato")
            col_p4.metric("Commissioni Pagate (TR)", f"-{total_fees:.2f} €", f"Spot: -{total_spot_fees:.2f}€ ({total_spot_orders} ordini)", delta_color="off")
            
            df_passive = df[df['type'].isin(['INTEREST_PAYMENT', 'DIVIDEND'])].copy()
            if not df_passive.empty:
                df_passive['Tipo'] = df_passive['type'].map({'INTEREST_PAYMENT': 'Interessi Trade Republic', 'DIVIDEND': 'Dividendi'})
                df_passive['Mese'] = df_passive['date'].dt.strftime('%Y-%m')
                monthly_income = df_passive.groupby(['Mese', 'Tipo'])['amount'].sum().reset_index()
                
                color_interest = '#58a6ff' if is_dark else '#0969da'
                color_dividend = '#3fb950' if is_dark else '#1a7f37'
                
                fig_pass = px.bar(
                    monthly_income,
                    x='Mese',
                    y='amount',
                    color='Tipo',
                    barmode='stack',
                    title="Entrate da Rendita Passiva per Mese (€)",
                    labels={'amount': 'Importo Netto Accreditato (€)'},
                    template=plotly_template,
                    color_discrete_map={'Interessi Trade Republic': color_interest, 'Dividendi': color_dividend}
                )
                fig_pass.update_layout(
                    paper_bgcolor='rgba(0,0,0,0)',
                    plot_bgcolor=plotly_bg,
                    font=dict(color=text_primary),
                    title=dict(font=dict(color=text_primary, size=15)),
                    xaxis=dict(
                        color=text_primary,
                        tickfont=dict(color=text_secondary),
                        showgrid=True,
                        gridcolor="#e1e4e8" if not is_dark else "#30363d",
                        fixedrange=False
                    ),
                    yaxis=dict(
                        color=text_primary,
                        tickfont=dict(color=text_secondary),
                        showgrid=True,
                        gridcolor="#e1e4e8" if not is_dark else "#30363d",
                        fixedrange=False
                    ),
                    dragmode="zoom",
                    height=380,
                    legend=dict(font=dict(color=text_primary))
                )
                st.plotly_chart(fig_pass, width="stretch", config=PLOTLY_CONFIG)
                
                df_passive_show = df_passive[['date', 'Tipo', 'name', 'amount']].rename(columns={'date': 'Data', 'name': 'Descrizione', 'amount': 'Importo (€)'})
                df_passive_show['Data'] = df_passive_show['Data'].dt.strftime('%d/%m/%Y')
                df_passive_show['Importo (€)'] = df_passive_show['Importo (€)'].apply(lambda x: f"{x:.2f} €")
                st.dataframe(df_passive_show.iloc[::-1], width="stretch", hide_index=True)
            else:
                st.info("Nessuna entrata da dividendi o interessi registrata nel file.")

        # ---------------- TAB 5: REGISTRO TRANSAZIONI ----------------
        with tab5:
            st.markdown("### 📋 Registro Completo delle Operazioni")
            c_filter1, c_filter2 = st.columns([1, 2])
            with c_filter1:
                type_filter = st.multiselect("Filtra per Tipo Operazione:", options=df['type'].unique().tolist(), default=df['type'].unique().tolist())
            with c_filter2:
                search_query = st.text_input("Cerca per strumento, descrizione o ISIN:")
                
            filtered_df = df[df['type'].isin(type_filter)].copy()
            if search_query:
                query = search_query.lower()
                filtered_df = filtered_df[
                    filtered_df['name'].str.lower().fillna('').str.contains(query) |
                    filtered_df['symbol'].str.lower().fillna('').str.contains(query) |
                    filtered_df['description'].str.lower().fillna('').str.contains(query)
                ]
                
            disp_trans = filtered_df.copy()
            disp_trans['Data'] = disp_trans['datetime'].dt.strftime('%d/%m/%Y %H:%M')
            disp_trans['Tipo'] = disp_trans['type']
            disp_trans['Strumento'] = disp_trans['name'].fillna('-')
            disp_trans['Simbolo / ISIN'] = disp_trans['symbol'].fillna('-')
            disp_trans['Quote'] = disp_trans['shares'].apply(lambda x: f"{x:.4f}" if x != 0 else '-')
            disp_trans['Prezzo (€)'] = disp_trans['price'].apply(lambda x: f"{x:,.2f} €" if x != 0 else '-')
            disp_trans['Importo (€)'] = disp_trans['amount'].apply(lambda x: f"{x:,.2f} €")
            disp_trans['Commissioni (€)'] = disp_trans['fee'].apply(lambda x: f"{x:,.2f} €" if x != 0 else '-')
            disp_trans['Descrizione'] = disp_trans['description'].fillna('-')
            
            cols_to_show = ['Data', 'Tipo', 'Strumento', 'Simbolo / ISIN', 'Quote', 'Prezzo (€)', 'Importo (€)', 'Commissioni (€)', 'Descrizione']
            st.dataframe(disp_trans[cols_to_show].iloc[::-1], width="stretch", hide_index=True)
            
            csv_download = filtered_df.to_csv(index=False).encode('utf-8')
            st.download_button(
                label="Scarica Dati Filtrati in CSV 📥",
                data=csv_download,
                file_name="TradeRepublic_Transazioni_Filtrate.csv",
                mime="text/csv"
            )

    # Wrap in auto-refresh fragment if enabled (silent background execution)
    if auto_refresh:
        auto_fragment = st.fragment(run_every="30s")(render_content)
        auto_fragment()
    else:
        render_content()

if __name__ == '__main__':
    main()

"""
SN Rent Manager - Rental Property Management Software
Owner: Jai Bajrang Niwas
Developed by SN Softech Solutions | Smart Software Solutions for Growing Businesses
Contact: 9993199719

Features:
- Properties (Shop / Godown / House / Flat / Office / Land / Other)
- Tenants (name, mobile, rent, deposit, start date, opening balance)
- Rent receipts (amount, date, mode, month)
- Auto rent due calculation (month-wise), received and balance
- Property-wise and Tenant-wise full details + ledger
- Excel export, password login
- Cloud database: Supabase / any PostgreSQL via DATABASE_URL (falls back to local SQLite)
"""

import io
import hashlib
import secrets as pysecrets
from pathlib import Path
from urllib.parse import quote
from datetime import date, datetime

import pandas as pd
import streamlit as st
from sqlalchemy import create_engine, text

# ------------------------------------------------------------------
# PAGE CONFIG
# ------------------------------------------------------------------
_ICON = Path(__file__).parent / "assets" / "icon.png"
st.set_page_config(page_title="Jai Bajrang Niwas - Rent Manager",
                   page_icon=str(_ICON) if _ICON.exists() else "🏠", layout="wide")

PROPERTY_TYPES = ["Shop", "Godown", "House", "Flat", "Office", "Land / Plot", "Other"]
PAY_MODES = ["Cash", "UPI", "Bank Transfer", "Cheque", "Other"]


def secret(key, default=None):
    try:
        return st.secrets.get(key, default)
    except Exception:
        return default


_own = (secret("OWNER_NAME", "") or "").strip()
OWNER = _own if _own and _own.lower() not in ("friend ka naam", "owner") else "Jai Bajrang Niwas"

# ------------------------------------------------------------------
# DATABASE
# ------------------------------------------------------------------
@st.cache_resource
def get_engine():
    url = secret("DATABASE_URL")
    if url:
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql://", 1)
        return create_engine(url, pool_pre_ping=True, pool_size=3, max_overflow=2)
    return create_engine("sqlite:///rent_data.db", connect_args={"check_same_thread": False})


engine = get_engine()
IS_PG = engine.dialect.name == "postgresql"
PK = "SERIAL PRIMARY KEY" if IS_PG else "INTEGER PRIMARY KEY AUTOINCREMENT"


def init_db():
    with engine.begin() as c:
        c.execute(text(f"""
            CREATE TABLE IF NOT EXISTS properties (
                id {PK},
                name TEXT NOT NULL,
                ptype TEXT,
                address TEXT,
                notes TEXT,
                created_at TEXT
            )"""))
        c.execute(text(f"""
            CREATE TABLE IF NOT EXISTS tenants (
                id {PK},
                property_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                mobile TEXT,
                monthly_rent REAL DEFAULT 0,
                deposit REAL DEFAULT 0,
                opening_balance REAL DEFAULT 0,
                start_date TEXT,
                end_date TEXT,
                active INTEGER DEFAULT 1,
                notes TEXT,
                created_at TEXT
            )"""))
        c.execute(text(f"""
            CREATE TABLE IF NOT EXISTS payments (
                id {PK},
                tenant_id INTEGER NOT NULL,
                pay_date TEXT,
                amount REAL DEFAULT 0,
                mode TEXT,
                for_month TEXT,
                note TEXT,
                created_at TEXT
            )"""))
        c.execute(text("""
            CREATE TABLE IF NOT EXISTS app_settings (
                skey TEXT PRIMARY KEY,
                sval TEXT
            )"""))
        c.execute(text(f"""
            CREATE TABLE IF NOT EXISTS electric_bills (
                id {PK},
                property_id INTEGER NOT NULL,
                tenant_id INTEGER,
                bill_month TEXT,
                reading_date TEXT,
                meter_no TEXT,
                prev_reading REAL DEFAULT 0,
                curr_reading REAL DEFAULT 0,
                units REAL DEFAULT 0,
                rate REAL DEFAULT 0,
                fixed_charge REAL DEFAULT 0,
                other_charge REAL DEFAULT 0,
                bill_amount REAL DEFAULT 0,
                charge_to_tenant INTEGER DEFAULT 1,
                note TEXT,
                created_at TEXT
            )"""))


def q(sql, params=None):
    with engine.connect() as c:
        return pd.read_sql(text(sql), c, params=params or {})


def run(sql, params=None):
    with engine.begin() as c:
        c.execute(text(sql), params or {})


init_db()


def get_setting(k, default=None):
    d = q("SELECT sval FROM app_settings WHERE skey=:k", {"k": k})
    return d.iloc[0]["sval"] if not d.empty else default


def set_setting(k, v):
    with engine.begin() as c:
        c.execute(text("DELETE FROM app_settings WHERE skey=:k"), {"k": k})
        c.execute(text("INSERT INTO app_settings (skey, sval) VALUES (:k, :v)"), {"k": k, "v": v})


def hash_pwd(p, salt=None):
    salt = salt or pysecrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", p.encode("utf-8"), salt.encode("utf-8"), 200_000).hex()
    return f"{salt}${h}"


def check_pwd(p):
    stored = get_setting("pwd_hash")
    if stored and "$" in stored:
        salt = stored.split("$", 1)[0]
        return pysecrets.compare_digest(hash_pwd(p, salt), stored)
    return p == secret("APP_PASSWORD", "admin123")


# ------------------------------------------------------------------
# CALCULATIONS
# ------------------------------------------------------------------
def months_between(start, end):
    """Number of rent months from start month to end month (both included)."""
    if not start:
        return 0
    s = pd.to_datetime(start).date()
    e = pd.to_datetime(end).date() if end else date.today()
    if e < s:
        return 0
    return (e.year - s.year) * 12 + (e.month - s.month) + 1


def inr(x):
    try:
        x = float(x)
    except Exception:
        return "₹0"
    neg = x < 0
    x = abs(round(x))
    s = str(int(x))
    if len(s) > 3:
        last3, rest = s[-3:], s[:-3]
        parts = []
        while len(rest) > 2:
            parts.insert(0, rest[-2:])
            rest = rest[:-2]
        if rest:
            parts.insert(0, rest)
        s = ",".join(parts) + "," + last3
    return ("-₹" if neg else "₹") + s


def tenant_summary():
    """One row per tenant with rent due, received and balance."""
    t = q("""
        SELECT t.*, p.name AS property_name, p.ptype, p.address
        FROM tenants t LEFT JOIN properties p ON p.id = t.property_id
        ORDER BY p.name, t.name
    """)
    if t.empty:
        return t
    pay = q("SELECT tenant_id, SUM(amount) AS received, MAX(pay_date) AS last_paid FROM payments GROUP BY tenant_id")
    t = t.merge(pay, left_on="id", right_on="tenant_id", how="left")
    t["received"] = t["received"].fillna(0.0)
    t["months"] = [
        months_between(r.start_date, r.end_date if (not r.active and r.end_date) else None)
        for r in t.itertuples()
    ]
    t["rent_only"] = t["months"] * t["monthly_rent"].fillna(0) + t["opening_balance"].fillna(0)
    eb = q("""SELECT tenant_id, SUM(bill_amount) AS electric FROM electric_bills
              WHERE charge_to_tenant = 1 AND tenant_id IS NOT NULL GROUP BY tenant_id""")
    t = t.merge(eb.rename(columns={"tenant_id": "_etid"}), left_on="id", right_on="_etid", how="left").drop(columns="_etid")
    t["electric"] = t["electric"].fillna(0.0)
    t["rent_due"] = t["rent_only"] + t["electric"]
    t["balance"] = t["rent_due"] - t["received"]
    t["status"] = t["active"].map({1: "Active", 0: "Vacated"}).fillna("Active")
    return t


def tenant_ledger(tid):
    """Month-wise ledger: rent charged vs received, running balance."""
    tr = q("SELECT * FROM tenants WHERE id=:i", {"i": tid})
    if tr.empty:
        return pd.DataFrame()
    r = tr.iloc[0]
    rows = []
    if float(r.opening_balance or 0):
        rows.append({"Date": pd.to_datetime(r.start_date).date() if r.start_date else date.today(),
                     "Particulars": "Opening Balance (purana baki)", "Due": float(r.opening_balance), "Received": 0.0})
    if r.start_date:
        s = pd.to_datetime(r.start_date)
        n = months_between(r.start_date, r.end_date if (not r.active and r.end_date) else None)
        for i in range(n):
            m = (s + pd.DateOffset(months=i))
            rows.append({"Date": m.date(), "Particulars": f"Rent - {m.strftime('%b %Y')}",
                         "Due": float(r.monthly_rent or 0), "Received": 0.0})
    pay = q("SELECT * FROM payments WHERE tenant_id=:i", {"i": tid})
    for p in pay.itertuples():
        part = f"Received ({p.mode})"
        if p.for_month:
            part += f" for {p.for_month}"
        if p.note:
            part += f" - {p.note}"
        rows.append({"Date": pd.to_datetime(p.pay_date).date(), "Particulars": part,
                     "Due": 0.0, "Received": float(p.amount or 0)})
    eb = q("SELECT * FROM electric_bills WHERE tenant_id=:i AND charge_to_tenant=1", {"i": tid})
    for b in eb.itertuples():
        rows.append({"Date": pd.to_datetime(b.reading_date).date() if b.reading_date else date.today(),
                     "Particulars": f"⚡ Bijli Bill {b.bill_month or ''} ({b.prev_reading:g} → {b.curr_reading:g} = {b.units:g} units)",
                     "Due": float(b.bill_amount or 0), "Received": 0.0})
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["_o"] = df["Received"].gt(0).astype(int)
    df = df.sort_values(["Date", "_o"]).drop(columns="_o").reset_index(drop=True)
    df["Balance"] = (df["Due"] - df["Received"]).cumsum()
    return df


def to_excel(sheets: dict):
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        from openpyxl.styles import Font
        for name, df in sheets.items():
            df.to_excel(w, sheet_name=name[:31], index=False, startrow=3)
            ws = w.sheets[name[:31]]
            ws["A1"] = OWNER
            ws["A1"].font = Font(bold=True, size=16, color="4F46E5")
            ws["A2"] = f"{name}  |  Date: {date.today().strftime('%d-%m-%Y')}"
            ws["A2"].font = Font(bold=True, size=11, color="6B7280")
            for col in ws.iter_cols(min_row=4):
                width = max(len(str(c.value or "")) for c in col) + 2
                ws.column_dimensions[col[0].column_letter].width = min(max(width, 10), 45)
    return buf.getvalue()


_FONT_DIR = Path(__file__).parent / "assets" / "fonts"
_MONEY_WORDS = ("rent", "due", "total", "received", "balance", "baki", "amount", "deposit", "bill", "charge",
                "collection", "farak", "wapas")
_NOT_MONEY = ("units", "reading", "months", "bills", "tenants", "properties", "entries", "kitne")


def _pdf_txt(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    try:
        if pd.isna(v):
            return ""
    except (TypeError, ValueError):
        pass
    t = str(v)
    keep = "₹–—•→"
    return "".join(ch for ch in t if ord(ch) < 0x2000 or ch in keep).strip()


def _is_money(col, series):
    c = str(col).lower()
    if any(w in c for w in _NOT_MONEY):
        return False
    return pd.api.types.is_numeric_dtype(series) and any(w in c for w in _MONEY_WORDS)


def to_pdf(sheets: dict, title: str = "Report"):
    """All reports -> one PDF (landscape A4), with owner name, date, totals and page numbers."""
    from fpdf import FPDF

    class PDF(FPDF):
        def footer(self):
            self.set_y(-10)
            self.set_font("DV", "", 7)
            self.set_text_color(130, 130, 130)
            self.cell(0, 5, f"{OWNER}  |  SN Rent Manager by SN Softech Solutions (9993199719)  |  Page {self.page_no()}/{{nb}}",
                      align="C")

    pdf = PDF(orientation="L", unit="mm", format="A4")
    pdf.add_font("DV", "", str(_FONT_DIR / "DejaVuSans.ttf"))
    pdf.add_font("DV", "B", str(_FONT_DIR / "DejaVuSans-Bold.ttf"))
    pdf.set_auto_page_break(auto=True, margin=14)
    pdf.alias_nb_pages()
    W = pdf.w - 20  # usable width

    for sname, df in sheets.items():
        df = df.copy() if df is not None else pd.DataFrame()
        pdf.add_page()
        # ---- heading
        pdf.set_fill_color(79, 70, 229)
        pdf.rect(10, 8, W, 18, style="F")
        pdf.set_xy(14, 10)
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("DV", "B", 15)
        pdf.cell(W / 2, 7, _pdf_txt(OWNER))
        pdf.set_font("DV", "", 9)
        pdf.set_xy(10 + W / 2, 10)
        pdf.cell(W / 2 - 4, 7, f"Date: {date.today().strftime('%d-%m-%Y')}", align="R")
        pdf.set_xy(14, 18)
        pdf.set_font("DV", "B", 10)
        hdr = _pdf_txt(title) if sname in ("Report", title) else f"{_pdf_txt(title)} - {_pdf_txt(sname)}"
        pdf.cell(W - 8, 6, hdr)
        pdf.set_text_color(0, 0, 0)
        pdf.set_y(30)

        if df.empty:
            pdf.set_font("DV", "", 10)
            pdf.cell(0, 8, "Is report mein koi data nahi hai.")
            continue

        cols = list(df.columns)
        money = [c for c in cols if _is_money(c, df[c])]
        fs = 8 if len(cols) <= 10 else (7 if len(cols) <= 14 else 6)
        pdf.set_font("DV", "", fs)

        def fmt(c, v):
            if c in money:
                try:
                    return inr(float(v)) if not pd.isna(v) else ""
                except (TypeError, ValueError):
                    return _pdf_txt(v)
            if isinstance(v, float) and not pd.isna(v):
                return f"{v:g}"
            return _pdf_txt(v)

        rows = [[fmt(c, v) for c, v in zip(cols, r)] for r in df.itertuples(index=False)]
        total_row = None
        if money and len(rows) > 1:
            total_row = []
            for i, c in enumerate(cols):
                total_row.append(inr(pd.to_numeric(df[c], errors="coerce").fillna(0).sum()) if c in money else "")
            total_row[0] = total_row[0] or "TOTAL"

        # ---- column widths by content
        pdf.set_font("DV", "B", fs)
        need = []
        for i, c in enumerate(cols):
            wmax = pdf.get_string_width(_pdf_txt(c)) + 3
            pdf.set_font("DV", "", fs)
            for r in rows[:300]:
                wmax = max(wmax, pdf.get_string_width(r[i]) + 3)
            pdf.set_font("DV", "B", fs)
            need.append(min(wmax, 60))
        scale = W / sum(need)
        widths = [n * scale for n in need]
        lh = fs * 0.55 + 2.2

        def fit(txt, w):
            if pdf.get_string_width(txt) <= w - 1.5:
                return txt
            while txt and pdf.get_string_width(txt + "…") > w - 1.5:
                txt = txt[:-1]
            return txt + "…"

        def header():
            pdf.set_font("DV", "B", fs)
            pdf.set_fill_color(124, 58, 237)
            pdf.set_text_color(255, 255, 255)
            for c, w in zip(cols, widths):
                pdf.cell(w, lh + 1, fit(_pdf_txt(c), w), border=0, align="C", fill=True)
            pdf.ln()
            pdf.set_text_color(0, 0, 0)
            pdf.set_font("DV", "", fs)

        header()
        for n, r in enumerate(rows):
            if pdf.get_y() + lh > pdf.h - 14:
                pdf.add_page()
                pdf.set_y(12)
                header()
            pdf.set_fill_color(245, 243, 255) if n % 2 == 0 else pdf.set_fill_color(255, 255, 255)
            for c, w, v in zip(cols, widths, r):
                pdf.cell(w, lh, fit(v, w), border="B", align="R" if c in money else "L", fill=True)
            pdf.ln()
        if total_row:
            pdf.set_font("DV", "B", fs)
            pdf.set_fill_color(254, 243, 199)
            for c, w, v in zip(cols, widths, total_row):
                pdf.cell(w, lh + 1, fit(v, w), border="TB", align="R" if c in money else "L", fill=True)
            pdf.ln()
        pdf.ln(2)
        pdf.set_font("DV", "", 7)
        pdf.set_text_color(110, 110, 110)
        pdf.cell(0, 5, f"Kul entries: {len(rows)}")
        pdf.set_text_color(0, 0, 0)
    return bytes(pdf.output())


def download_buttons(sheets: dict, fname: str, title: str, key: str):
    """Excel + PDF download buttons side by side."""
    c1, c2 = st.columns(2)
    c1.download_button("⬇️ Excel download", to_excel(sheets), file_name=f"{fname}_{date.today().isoformat()}.xlsx",
                       key=f"xl_{key}", width="stretch")
    try:
        pdfb = to_pdf(sheets, title)
        c2.download_button("📄 PDF download", pdfb, file_name=f"{fname}_{date.today().isoformat()}.pdf",
                           mime="application/pdf", key=f"pdf_{key}", type="primary", width="stretch")
    except Exception as ex:  # never break the page because of PDF
        c2.caption(f"PDF nahi ban saka: {ex}")


# ------------------------------------------------------------------
# STYLE
# ------------------------------------------------------------------
st.markdown("""
<style>
.block-container {padding-top: 1.5rem;}
/* ---------- KPI cards ---------- */
.kpi {border-radius: 16px; padding: 16px 18px; color: #fff; position: relative; overflow: hidden;
      box-shadow: 0 6px 18px rgba(0,0,0,0.12); transition: transform .15s ease; min-height: 98px;}
.kpi:hover {transform: translateY(-3px);}
.kpi .l {font-size: 13px; opacity: .92; font-weight: 600; letter-spacing: .2px;}
.kpi .v {font-size: 26px; font-weight: 800; margin-top: 4px;}
.kpi .i {position: absolute; right: 12px; top: 8px; font-size: 38px; opacity: .28;}
.kpi.blue   {background: linear-gradient(135deg, #2563eb, #60a5fa);}
.kpi.purple {background: linear-gradient(135deg, #7c3aed, #c084fc);}
.kpi.orange {background: linear-gradient(135deg, #ea580c, #fbbf24);}
.kpi.pink   {background: linear-gradient(135deg, #db2777, #f472b6);}
.kpi.teal   {background: linear-gradient(135deg, #0d9488, #2dd4bf);}
.kpi.indigo {background: linear-gradient(135deg, #4338ca, #818cf8);}
.kpi.green  {background: linear-gradient(135deg, #15803d, #4ade80);}
.kpi.red    {background: linear-gradient(135deg, #dc2626, #fb7185);}
/* ---------- Page header ---------- */
.hero {background: linear-gradient(120deg, #4f46e5 0%, #9333ea 45%, #ec4899 100%); color: #fff;
       border-radius: 18px; padding: 20px 24px; margin-bottom: 18px; box-shadow: 0 8px 24px rgba(79,70,229,.25);}
.hero h2 {margin: 0; color: #fff; font-size: 28px;}
.owner-badge {display: inline-block; background: rgba(255,255,255,.2); border: 1px solid rgba(255,255,255,.35);
       border-radius: 999px; padding: 3px 12px; font-size: 13px; font-weight: 700; margin-bottom: 8px; letter-spacing: .3px;}
.owner-box {background: linear-gradient(90deg, #f59e0b, #ec4899); border-radius: 12px; padding: 10px 12px;
       text-align: center; margin: 4px 0 14px 0; box-shadow: 0 4px 12px rgba(0,0,0,.3);}
.owner-box .o1 {font-size: 11px; opacity: .9; letter-spacing: 1px;}
.owner-box .o2 {font-size: 18px; font-weight: 800;}
.hero p {margin: 4px 0 0 0; opacity: .9;}
.sec {font-size: 19px; font-weight: 700; margin: 22px 0 8px 0; padding-left: 10px; border-left: 5px solid #8b5cf6;}
.card {border: 1px solid #e6e9ef; border-left: 5px solid #8b5cf6; border-radius: 12px; padding: 14px 16px;
       margin-bottom: 10px; background: #faf5ff;}
.footer {text-align:center; color:#9ca3af; font-size:12px; margin-top:30px;}
/* ---------- Sidebar ---------- */
[data-testid="stSidebar"] {background: linear-gradient(180deg, #1e1b4b 0%, #312e81 55%, #4c1d95 100%);}
[data-testid="stSidebar"] * {color: #f5f3ff;}
[data-testid="stSidebar"] .footer {color: #c4b5fd;}
[data-testid="stSidebar"] hr {border-color: rgba(255,255,255,.2);}
[data-testid="stSidebar"] [data-testid="stRadio"], [data-testid="stSidebar"] [data-testid="stRadio"] > div {width: 100%;}
[data-testid="stSidebar"] [role="radiogroup"] {gap: 9px; width: 100%;}
[data-testid="stSidebar"] [role="radiogroup"] > div {width: 100%; border-radius: 12px; box-shadow: 0 3px 10px rgba(0,0,0,.28);
    transition: all .15s ease; border: 2px solid transparent;}
[data-testid="stSidebar"] [role="radiogroup"] [data-testid="stRadioOption"] {width: 100%; padding: 10px 14px; cursor: pointer; margin: 0;}
[data-testid="stSidebar"] [role="radiogroup"] [data-testid="stRadioOption"] > div > div:not([data-testid="stMarkdownContainer"]) {display: none;}
[data-testid="stSidebar"] [role="radiogroup"] [data-testid="stRadioOption"] p {font-weight: 700; font-size: 15px; color: #fff !important;}
[data-testid="stSidebar"] [role="radiogroup"] > div:hover {transform: translateX(4px); filter: brightness(1.12);}
[data-testid="stSidebar"] [role="radiogroup"] > div[data-selected="true"], [data-testid="stSidebar"] [role="radiogroup"] > div:has(input:checked) {
    border: 2px solid #fff; transform: translateX(6px);
    box-shadow: 0 0 0 3px rgba(255,255,255,.25), 0 6px 16px rgba(0,0,0,.4);}
[data-testid="stSidebar"] [role="radiogroup"] > div:nth-of-type(1) {background: linear-gradient(90deg, #2563eb, #3b82f6);}
[data-testid="stSidebar"] [role="radiogroup"] > div:nth-of-type(2) {background: linear-gradient(90deg, #7c3aed, #a855f7);}
[data-testid="stSidebar"] [role="radiogroup"] > div:nth-of-type(3) {background: linear-gradient(90deg, #db2777, #ec4899);}
[data-testid="stSidebar"] [role="radiogroup"] > div:nth-of-type(4) {background: linear-gradient(90deg, #16a34a, #22c55e);}
[data-testid="stSidebar"] [role="radiogroup"] > div:nth-of-type(5) {background: linear-gradient(90deg, #ea580c, #f59e0b);}
[data-testid="stSidebar"] [role="radiogroup"] > div:nth-of-type(6) {background: linear-gradient(90deg, #0d9488, #14b8a6);}
[data-testid="stSidebar"] [role="radiogroup"] > div:nth-of-type(7) {background: linear-gradient(90deg, #dc2626, #f43f5e);}
[data-testid="stSidebar"] [role="radiogroup"] > div:nth-of-type(8) {background: linear-gradient(90deg, #ca8a04, #eab308);}
[data-testid="stSidebar"] [role="radiogroup"] > div:nth-of-type(9) {background: linear-gradient(90deg, #475569, #64748b);}
[data-testid="stSidebar"] .stButton button {background: linear-gradient(90deg, #f43f5e, #fb923c); color: #fff;
    border: none; border-radius: 10px; font-weight: 700; width: 100%;}
/* ---------- Buttons & tables ---------- */
.stButton button[kind="primary"], [data-testid="stFormSubmitButton"] button[kind="primaryFormSubmit"],
[data-testid="stDownloadButton"] button {background: linear-gradient(90deg, #4f46e5, #9333ea); border: none; color: #fff; font-weight: 700;}
[data-testid="stDataFrame"] {border-radius: 12px; overflow: hidden; box-shadow: 0 2px 10px rgba(0,0,0,.06);}
[data-testid="stExpander"] {border-radius: 12px; border: 1px solid #e9d5ff;}
</style>
""", unsafe_allow_html=True)


def kpi(col, label, value, cls="blue", icon=""):
    col.markdown(f'<div class="kpi {cls}"><div class="i">{icon}</div><div class="l">{label}</div>'
                 f'<div class="v">{value}</div></div>', unsafe_allow_html=True)


def hero(title, sub=""):
    st.markdown(f'<div class="hero"><div class="owner-badge">🏠 {OWNER}</div><h2>{title}</h2><p>{sub}</p></div>',
                unsafe_allow_html=True)


def sec(text_):
    st.markdown(f'<div class="sec">{text_}</div>', unsafe_allow_html=True)


# ------------------------------------------------------------------
# LOGIN
# ------------------------------------------------------------------
def login():
    if st.session_state.get("ok"):
        return True
    st.markdown("""<style>
    [data-testid="stSidebar"], [data-testid="collapsedControl"] {display: none;}
    .block-container {padding-top: 4rem;}
    [data-testid="stForm"] {border-radius: 14px; box-shadow: 0 4px 18px rgba(0,0,0,0.06); background: #ffffff;}
    </style>""", unsafe_allow_html=True)
    _, mid, _ = st.columns([1, 1, 1])
    with mid:
        if _ICON.exists():
            import base64
            _b64 = base64.b64encode(_ICON.read_bytes()).decode()
            st.markdown(f"<div style='text-align:center'><img src='data:image/png;base64,{_b64}' "
                        "style='width:110px;border-radius:24px;box-shadow:0 6px 18px rgba(0,0,0,.18)'></div>",
                        unsafe_allow_html=True)
        st.markdown(f"<h2 style='text-align:center;margin-bottom:0;color:#4f46e5'>{OWNER}</h2>"
                    "<p style='text-align:center;color:#6b7280;margin-top:4px'>SN Rent Manager · Rental Property Management</p>",
                    unsafe_allow_html=True)
        with st.form("login"):
            p = st.text_input("Password", type="password")
            if st.form_submit_button("Login", type="primary", width="stretch"):
                if check_pwd(p):
                    st.session_state.ok = True
                    st.rerun()
                else:
                    st.error("Galat password")
        st.markdown('<div class="footer" style="margin-top:12px">SN Softech Solutions · 9993199719</div>',
                    unsafe_allow_html=True)
    return False


if not login():
    st.stop()

# ------------------------------------------------------------------
# SIDEBAR
# ------------------------------------------------------------------
st.sidebar.markdown("## 🏠 SN Rent Manager")
st.sidebar.markdown(f'<div class="owner-box"><div class="o1">PROPERTY OWNER</div><div class="o2">{OWNER}</div></div>',
                    unsafe_allow_html=True)
page = st.sidebar.radio("Menu", [
    "📊 Dashboard",
    "🏢 Property Wise",
    "👤 Tenant Wise",
    "💰 Rent Receive",
    "⚡ Bijli Bill",
    "➕ Property Add / Edit",
    "➕ Tenant Add / Edit",
    "📑 Reports & Export",
    "🔑 Password Change",
])
st.sidebar.markdown("---")
st.sidebar.caption("Database: " + ("☁️ Cloud (PostgreSQL)" if IS_PG else "💾 Local (SQLite)"))
if st.sidebar.button("Logout"):
    st.session_state.ok = False
    st.rerun()

_BAT = Path(__file__).parent / "SN_Rent_Manager_Desktop_Icon.bat"
if _BAT.exists():
    st.sidebar.markdown("---")
    st.sidebar.download_button("🖥️ Desktop Icon (Windows)", _BAT.read_bytes(),
                               file_name="SN_Rent_Manager_Desktop_Icon.bat", mime="application/octet-stream")
    st.sidebar.caption("Download karke file par double-click karein. Laptop ke Desktop par app ka icon ban jayega.")
st.sidebar.markdown('<div class="footer">SN Softech Solutions<br>Smart Software Solutions for Growing Businesses<br>📞 9993199719</div>',
                    unsafe_allow_html=True)

props = q("SELECT * FROM properties ORDER BY name")
summ = tenant_summary()

def electric_table(pid=None):
    sql = """SELECT e.id, p.name AS "Property", e.bill_month AS "Month", e.reading_date AS "Reading Date",
             e.meter_no AS "Meter No", t.name AS "Tenant", e.prev_reading AS "Last Reading",
             e.curr_reading AS "Current Reading", e.units AS "Units", e.rate AS "Rate/Unit",
             e.fixed_charge AS "Fixed Charge", e.other_charge AS "Other Charge", e.bill_amount AS "Bill Amount",
             CASE WHEN e.charge_to_tenant = 1 THEN 'Tenant se' ELSE 'Owner' END AS "Kaun Bharega", e.note AS "Note"
             FROM electric_bills e LEFT JOIN properties p ON p.id = e.property_id
             LEFT JOIN tenants t ON t.id = e.tenant_id"""
    if pid is not None:
        return q(sql + " WHERE e.property_id = :p ORDER BY e.reading_date DESC, e.id DESC", {"p": int(pid)})
    return q(sql + " ORDER BY e.reading_date DESC, e.id DESC")


def show_electric(df):
    d = df.drop(columns=["id"], errors="ignore")
    cfg = {c: st.column_config.NumberColumn(c, format="₹%.2f") for c in ["Rate/Unit"]}
    cfg.update({c: st.column_config.NumberColumn(c, format="₹%.0f") for c in ["Fixed Charge", "Other Charge", "Bill Amount"]})
    st.dataframe(d, width="stretch", hide_index=True, column_config=cfg)


DISPLAY_COLS = {
    "property_name": "Property", "ptype": "Type", "address": "Address", "name": "Tenant",
    "mobile": "Mobile", "monthly_rent": "Monthly Rent", "start_date": "Start Date",
    "months": "Months", "rent_only": "Rent Due", "electric": "Bijli Bill", "rent_due": "Total Due",
    "received": "Amount Received",
    "balance": "Balance", "last_paid": "Last Paid", "status": "Status",
}


def show_table(df, cols=None):
    cols = cols or list(DISPLAY_COLS.keys())
    d = df[[c for c in cols if c in df.columns]].rename(columns=DISPLAY_COLS)
    money = ["Monthly Rent", "Total Rent Due", "Total Due", "Bijli Bill", "Amount Received", "Balance", "Rent Due",
             "Received", "Deposit", "Bill Amount"]
    cfg = {c: st.column_config.NumberColumn(c, format="₹%.0f") for c in money if c in d.columns}
    st.dataframe(d, width="stretch", hide_index=True, column_config=cfg)


# ------------------------------------------------------------------
# DASHBOARD
# ------------------------------------------------------------------
if page == "📊 Dashboard":
    _ban = Path(__file__).parent / "assets" / "house_banner.jpg"
    if _ban.exists():
        import base64
        _bb = base64.b64encode(_ban.read_bytes()).decode()
        st.markdown(f"""
        <style>
        .dash-ban {{display:flex;border-radius:18px;overflow:hidden;margin-bottom:18px;
             box-shadow:0 8px 24px rgba(79,70,229,.25);min-height:280px;}}
        .dash-ban .txt {{flex:0 0 38%;background:linear-gradient(135deg,#4f46e5 0%,#9333ea 60%,#ec4899 100%);
             color:#fff;padding:26px;display:flex;flex-direction:column;justify-content:center;}}
        .dash-ban .pic {{flex:1;min-height:280px;background:url('data:image/jpeg;base64,{_bb}') center/cover no-repeat;}}
        @media (max-width: 700px) {{ .dash-ban {{flex-direction:column-reverse;}} .dash-ban .pic {{min-height:200px;}} }}
        </style>
        <div class="dash-ban">
          <div class="txt">
            <div><span class="owner-badge">🏠 {OWNER}</span></div>
            <div style="font-size:30px;font-weight:800;margin-top:4px">📊 Dashboard</div>
            <div style="opacity:.92;margin-top:6px">Aaj ki tareekh: {date.today().strftime('%d %B %Y')}</div>
            <div style="opacity:.92">Saari properties ka hisaab ek nazar mein</div>
          </div>
          <div class="pic"></div>
        </div>""", unsafe_allow_html=True)
    else:
        hero("📊 Dashboard", f"Aaj ki tareekh: {date.today().strftime('%d %B %Y')} · Saari properties ka hisaab ek nazar mein")
    act = summ[summ["active"] == 1] if not summ.empty else summ
    c = st.columns(4)
    kpi(c[0], "Total Properties", len(props), "blue", "🏢")
    kpi(c[1], "Active Tenants", len(act), "purple", "👥")
    kpi(c[2], "Monthly Rent (Active)", inr(act["monthly_rent"].sum() if not act.empty else 0), "teal", "📅")
    vacant = len(props) - (act["property_id"].nunique() if not act.empty else 0)
    kpi(c[3], "Vacant Properties", vacant, "orange", "🔑")
    st.write("")
    c = st.columns(4)
    kpi(c[3], "Bijli Bill (tenant se)", inr(summ["electric"].sum() if not summ.empty else 0), "orange", "⚡")
    kpi(c[0], "Total Due (Rent + Bijli)", inr(summ["rent_due"].sum() if not summ.empty else 0), "indigo", "🧾")
    kpi(c[1], "Total Received", inr(summ["received"].sum() if not summ.empty else 0), "green", "✅")
    kpi(c[2], "Total Balance (Baki)", inr(summ["balance"].sum() if not summ.empty else 0), "red", "⏳")

    # this month collection
    m0 = date.today().replace(day=1).isoformat()
    tm = q("SELECT COALESCE(SUM(amount),0) AS s FROM payments WHERE pay_date >= :d", {"d": m0}).iloc[0]["s"]
    st.write("")
    st.markdown(f'''<div style="background:linear-gradient(90deg,#fef3c7,#fce7f3,#e0e7ff);border-radius:14px;
        padding:14px 18px;font-size:16px;border:1px solid #f5d0fe">💵 Is mahine (<b>{date.today().strftime('%B %Y')}</b>)
        mein ab tak received: <b style="color:#7c3aed;font-size:20px">{inr(tm)}</b></div>''', unsafe_allow_html=True)

    sec("⚠️ Jinka balance baki hai")
    if summ.empty:
        st.write("Abhi koi tenant nahi hai. Pehle Property aur Tenant add karein.")
    else:
        due = summ[summ["balance"] > 0].sort_values("balance", ascending=False)
        if due.empty:
            st.success("Sabka rent clear hai 👍")
        else:
            show_table(due, ["property_name", "ptype", "name", "mobile", "monthly_rent", "rent_only", "electric", "rent_due", "received", "balance", "last_paid"])

    sec("🏢 Property wise summary")
    if not props.empty:
        ps = props.rename(columns={"id": "pid"})
        if not summ.empty:
            g = summ.groupby("property_id").agg(tenants=("id", "count"), rent=("monthly_rent", "sum"),
                                                 due=("rent_due", "sum"), rec=("received", "sum"),
                                                 bal=("balance", "sum")).reset_index()
            ps = ps.merge(g, left_on="pid", right_on="property_id", how="left").fillna({"tenants": 0, "rent": 0, "due": 0, "rec": 0, "bal": 0})
        else:
            ps[["tenants", "rent", "due", "rec", "bal"]] = 0
        d = ps[["name", "ptype", "address", "tenants", "due", "rec", "bal"]].rename(columns={
            "name": "Property", "ptype": "Type", "address": "Address", "tenants": "Tenants",
            "due": "Total Rent Due", "rec": "Amount Received", "bal": "Balance"})
        st.dataframe(d, width="stretch", hide_index=True, column_config={
            c: st.column_config.NumberColumn(c, format="₹%.0f") for c in ["Total Rent Due", "Amount Received", "Balance"]})

# ------------------------------------------------------------------
# PROPERTY WISE
# ------------------------------------------------------------------
elif page == "🏢 Property Wise":
    hero("🏢 Property Wise Details", "Har property ke tenant, rent aur baki")
    if props.empty:
        st.warning("Koi property nahi hai. '➕ Property Add / Edit' se add karein.")
    else:
        f1, f2 = st.columns([1, 2])
        tsel = f1.selectbox("Type filter", ["All"] + PROPERTY_TYPES)
        search = f2.text_input("Search (property name / address)")
        pp = props.copy()
        if tsel != "All":
            pp = pp[pp["ptype"] == tsel]
        if search:
            s = search.lower()
            pp = pp[pp["name"].str.lower().str.contains(s, na=False) | pp["address"].fillna("").str.lower().str.contains(s)]
        for p in pp.itertuples():
            ts = summ[summ["property_id"] == p.id] if not summ.empty else pd.DataFrame()
            act = ts[ts["active"] == 1] if not ts.empty else ts
            bal = ts["balance"].sum() if not ts.empty else 0
            tag = "🟢 Occupied" if not act.empty else "⚪ Vacant"
            with st.expander(f"**{p.name}** · {p.ptype or ''} · {tag} · Balance: {inr(bal)}"):
                st.write(f"📍 **Address:** {p.address or '-'}")
                if p.notes:
                    st.write(f"📝 {p.notes}")
                if ts.empty:
                    st.write("Is property par koi tenant nahi hai.")
                else:
                    c = st.columns(4)
                    kpi(c[0], "Monthly Rent", inr(act["monthly_rent"].sum() if not act.empty else 0), "teal", "📅")
                    kpi(c[1], "Total Due", inr(ts["rent_due"].sum()), "indigo", "🧾")
                    kpi(c[2], "Received", inr(ts["received"].sum()), "green", "✅")
                    kpi(c[3], "Balance", inr(bal), "red", "⏳")
                    st.write("")
                    show_table(ts, ["name", "mobile", "monthly_rent", "start_date", "months", "rent_only", "electric", "rent_due", "received", "balance", "last_paid", "status"])
                    tids = tuple(ts["id"].tolist())
                    ph = ",".join(f":t{i}" for i in range(len(tids)))
                    pays = q(f"""SELECT pm.pay_date AS "Date", t.name AS "Tenant", pm.amount AS "Amount",
                                pm.mode AS "Mode", pm.for_month AS "For Month", pm.note AS "Note"
                                FROM payments pm JOIN tenants t ON t.id = pm.tenant_id
                                WHERE pm.tenant_id IN ({ph}) ORDER BY pm.pay_date DESC""",
                             {f"t{i}": v for i, v in enumerate(tids)})
                    if not pays.empty:
                        st.markdown("**Payment history**")
                        st.dataframe(pays, width="stretch", hide_index=True,
                                     column_config={"Amount": st.column_config.NumberColumn(format="₹%.0f")})
                eb = electric_table(p.id)
                if not eb.empty:
                    st.markdown("**⚡ Bijli Bill history**")
                    show_electric(eb)

# ------------------------------------------------------------------
# TENANT WISE
# ------------------------------------------------------------------
elif page == "👤 Tenant Wise":
    hero("👤 Tenant Wise Details", "Har tenant ka poora hisaab aur ledger")
    if summ.empty:
        st.warning("Koi tenant nahi hai. '➕ Tenant Add / Edit' se add karein.")
    else:
        f1, f2 = st.columns([1, 2])
        stf = f1.selectbox("Status", ["All", "Active", "Vacated"])
        search = f2.text_input("Search (tenant name / mobile / property)")
        ts = summ.copy()
        if stf != "All":
            ts = ts[ts["status"] == stf]
        if search:
            s = search.lower()
            ts = ts[ts["name"].str.lower().str.contains(s, na=False)
                    | ts["mobile"].fillna("").str.contains(s)
                    | ts["property_name"].fillna("").str.lower().str.contains(s)]
        show_table(ts)

        st.markdown("---")
        sec("📒 Tenant Ledger (poori detail)")
        opts = {f"{r.name} — {r.property_name} ({r.mobile or ''})": r.id for r in summ.itertuples()}
        sel = st.selectbox("Tenant chunein", list(opts.keys()))
        tid = opts[sel]
        r = summ[summ["id"] == tid].iloc[0]
        st.markdown(f"""<div class="card">
        <b>👤 {r['name']}</b> &nbsp; 📞 {r['mobile'] or '-'} &nbsp; ({r['status']})<br>
        🏢 <b>{r['property_name']}</b> ({r['ptype'] or ''}) — {r['address'] or ''}<br>
        Monthly Rent: <b>{inr(r['monthly_rent'])}</b> &nbsp; | &nbsp; Deposit: <b>{inr(r['deposit'])}</b>
        &nbsp; | &nbsp; Start: <b>{r['start_date'] or '-'}</b>{(' &nbsp; | &nbsp; End: <b>' + str(r['end_date']) + '</b>') if r['end_date'] else ''}
        </div>""", unsafe_allow_html=True)
        c = st.columns(3)
        c = st.columns(4)
        kpi(c[0], "Rent Due", inr(r["rent_only"]), "indigo", "🧾")
        kpi(c[1], "Bijli Bill", inr(r["electric"]), "orange", "⚡")
        kpi(c[2], "Amount Received", inr(r["received"]), "green", "✅")
        kpi(c[3], "Balance", inr(r["balance"]), "red", "⏳")
        st.write("")
        led = tenant_ledger(tid)
        if not led.empty:
            st.dataframe(led, width="stretch", hide_index=True, column_config={
                c: st.column_config.NumberColumn(c, format="₹%.0f") for c in ["Due", "Received", "Balance"]})
            download_buttons({"Ledger": led}, f"Ledger_{r['name'].replace(' ', '_')}",
                             f"Tenant Ledger - {r['name']} ({r['property_name']})", f"led_{tid}")
        if r["mobile"] and r["balance"] > 0:
            msg = (f"Namaste {r['name']} ji, {r['property_name']} ka rent/bijli baki {inr(r['balance'])} hai. "
                   f"Kripya jald jama karein. Dhanyavad.\n- {OWNER}")
            mob = "".join(ch for ch in str(r["mobile"]) if ch.isdigit())[-10:]
            st.link_button("📲 WhatsApp reminder bhejein",
                           f"https://wa.me/91{mob}?text={quote(msg)}")

# ------------------------------------------------------------------
# RENT RECEIVE
# ------------------------------------------------------------------
elif page == "💰 Rent Receive":
    hero("💰 Rent Receive", "Payment entry karein")
    active = summ[summ["active"] == 1] if not summ.empty else summ
    if active.empty:
        st.warning("Koi active tenant nahi hai.")
    else:
        opts = {f"{r.name} — {r.property_name} | Baki: {inr(r.balance)}": r.id for r in active.itertuples()}
        with st.form("pay", clear_on_submit=True):
            sel = st.selectbox("Tenant", list(opts.keys()))
            c1, c2, c3 = st.columns(3)
            amt = c1.number_input("Amount (₹)", min_value=0.0, step=500.0)
            pdt = c2.date_input("Date", value=date.today(), format="DD/MM/YYYY")
            mode = c3.selectbox("Mode", PAY_MODES)
            c4, c5 = st.columns(2)
            fm = c4.text_input("Kis mahine ka (optional)", placeholder="e.g. Dec 2026")
            note = c5.text_input("Note (optional)")
            if st.form_submit_button("💾 Save Payment", type="primary"):
                if amt <= 0:
                    st.error("Amount 0 se zyada hona chahiye")
                else:
                    run("""INSERT INTO payments (tenant_id, pay_date, amount, mode, for_month, note, created_at)
                           VALUES (:t,:d,:a,:m,:f,:n,:c)""",
                        {"t": int(opts[sel]), "d": pdt.isoformat(), "a": amt, "m": mode, "f": fm, "n": note,
                         "c": datetime.now().isoformat(timespec="seconds")})
                    st.success(f"{inr(amt)} save ho gaya ✅")
                    st.rerun()

    sec("🧾 Recent payments")
    rp = q("""SELECT pm.id, pm.pay_date AS "Date", t.name AS "Tenant", p.name AS "Property",
              pm.amount AS "Amount", pm.mode AS "Mode", pm.for_month AS "For Month", pm.note AS "Note"
              FROM payments pm JOIN tenants t ON t.id=pm.tenant_id LEFT JOIN properties p ON p.id=t.property_id
              ORDER BY pm.pay_date DESC, pm.id DESC LIMIT 100""")
    if rp.empty:
        st.write("Abhi koi payment nahi hai.")
    else:
        st.dataframe(rp.drop(columns="id"), width="stretch", hide_index=True,
                     column_config={"Amount": st.column_config.NumberColumn(format="₹%.0f")})
        with st.expander("🗑️ Galat entry delete karein"):
            dopt = {f"#{r.id} | {r.Date} | {r.Tenant} | {inr(r.Amount)}": r.id for r in rp.itertuples()}
            ds = st.selectbox("Entry", list(dopt.keys()))
            if st.button("Delete payment", type="secondary"):
                run("DELETE FROM payments WHERE id=:i", {"i": int(dopt[ds])})
                st.success("Delete ho gaya")
                st.rerun()

# ------------------------------------------------------------------
# BIJLI BILL (ELECTRIC)
# ------------------------------------------------------------------
elif page == "⚡ Bijli Bill":
    hero("⚡ Bijli Bill", "Property wise meter reading, units aur bill amount")
    if props.empty:
        st.warning("Pehle property add karein.")
        st.stop()
    tab1, tab2, tab3 = st.tabs(["➕ Nayi Reading / Bill", "📋 Property wise Bills", "✏️ Edit / Delete"])

    with tab1:
        popts = {f"{r.name} ({r.ptype})": r.id for r in props.itertuples()}
        if st.session_state.get("eb_msg"):
            st.success(st.session_state.pop("eb_msg"))
        psel = st.selectbox("Property", list(popts.keys()), key="eb_prop")
        pid = int(popts[psel])
        last = q("""SELECT * FROM electric_bills WHERE property_id=:p
                    ORDER BY reading_date DESC, id DESC LIMIT 1""", {"p": pid})
        lr = last.iloc[0] if not last.empty else None
        if lr is not None:
            st.markdown(f"""<div class="card">⚡ Pichhli reading: <b>{lr['curr_reading']:g}</b>
            ({lr['bill_month'] or ''}, {lr['reading_date'] or ''}) &nbsp;|&nbsp; Pichhla bill: <b>{inr(lr['bill_amount'])}</b>
            ({lr['units']:g} units @ ₹{lr['rate']:g})</div>""", unsafe_allow_html=True)
        else:
            st.info("Is property ki pehli reading hai. Last meter reading khud bhar dein.")

        # tenant options for this property
        pt = summ[(summ["property_id"] == pid)] if not summ.empty else pd.DataFrame()
        topts = {"— Koi nahi (owner khud bharega) —": None}
        if not pt.empty:
            for r in pt.sort_values("active", ascending=False).itertuples():
                topts[f"{r.name} ({r.status})"] = int(r.id)
        tdefault = 1 if len(topts) > 1 else 0

        c1, c2, c3 = st.columns(3)
        today = date.today()
        bmonth = c1.text_input("Bill Month", value=today.strftime("%b %Y"), key=f"eb_m_{pid}")
        rdate = c2.date_input("Reading Date", value=today, format="DD/MM/YYYY", key=f"eb_d_{pid}")
        meter = c3.text_input("Meter No.", value=(lr["meter_no"] or "") if lr is not None else "", key=f"eb_mn_{pid}")

        c1, c2, c3 = st.columns(3)
        prev = c1.number_input("Last Meter Reading", min_value=0.0, step=1.0,
                               value=float(lr["curr_reading"]) if lr is not None else 0.0, key=f"eb_p_{pid}")
        curr = c2.number_input("Current Meter Reading", min_value=0.0, step=1.0, value=None,
                               placeholder="Abhi ki reading", key=f"eb_c_{pid}")
        rate = c3.number_input("Rate per Unit (₹)", min_value=0.0, step=0.5,
                               value=float(lr["rate"]) if lr is not None else 8.0, key=f"eb_r_{pid}")
        c1, c2, c3 = st.columns(3)
        fixed = c1.number_input("Fixed Charge (₹)", min_value=0.0, step=10.0,
                                value=float(lr["fixed_charge"]) if lr is not None else 0.0, key=f"eb_f_{pid}")
        other = c2.number_input("Other Charge / Tax (₹)", min_value=0.0, step=10.0, value=0.0, key=f"eb_o_{pid}")
        tsel = c3.selectbox("Tenant (kiske hisaab mein judega)", list(topts.keys()), index=tdefault, key=f"eb_t_{pid}")

        units = max((curr or 0) - prev, 0) if curr is not None else 0
        calc = round(units * rate + fixed + other, 2)
        manual = st.checkbox("Bill amount khud likhna hai (MSEB/actual bill ke hisaab se)", key=f"eb_man_{pid}")
        amount = st.number_input("Bill Amount (₹)", min_value=0.0, step=10.0, value=calc, key=f"eb_a_{pid}_{calc}") if manual else calc
        charge = st.checkbox("Ye bill tenant ke baki (balance) mein jodein", value=topts[tsel] is not None,
                             disabled=topts[tsel] is None, key=f"eb_ch_{pid}_{tsel}")
        note = st.text_input("Note (optional)", key=f"eb_n_{pid}")

        c = st.columns(3)
        kpi(c[0], "Total Consumption", f"{units:g} units", "blue", "🔌")
        kpi(c[1], "Rate", f"₹{rate:g} / unit", "purple", "💡")
        kpi(c[2], "Bill Amount", inr(amount), "orange", "⚡")
        st.write("")
        if curr is not None and curr < prev:
            st.error("Current reading, last reading se kam nahi ho sakti.")
        if st.button("💾 Save Bijli Bill", type="primary", key="eb_save"):
            if curr is None:
                st.error("Current meter reading bharein.")
            elif curr < prev:
                st.error("Current reading, last reading se kam hai. Check karein.")
            else:
                run("""INSERT INTO electric_bills (property_id, tenant_id, bill_month, reading_date, meter_no, prev_reading,
                       curr_reading, units, rate, fixed_charge, other_charge, bill_amount, charge_to_tenant, note, created_at)
                       VALUES (:p,:t,:m,:d,:mn,:pr,:cu,:u,:r,:f,:o,:a,:ch,:n,:c)""",
                    {"p": pid, "t": topts[tsel], "m": bmonth, "d": rdate.isoformat(), "mn": meter, "pr": prev, "cu": curr,
                     "u": units, "r": rate, "f": fixed, "o": other, "a": amount,
                     "ch": 1 if (charge and topts[tsel] is not None) else 0, "n": note,
                     "c": datetime.now().isoformat(timespec="seconds")})
                for k in [k for k in st.session_state.keys() if str(k).startswith("eb_") and k != "eb_prop"]:
                    del st.session_state[k]
                st.session_state["eb_msg"] = f"Bijli bill save ho gaya ✅  {units:g} units = {inr(amount)}"
                st.rerun()

    with tab2:
        allb = electric_table()
        if allb.empty:
            st.write("Abhi koi bijli bill nahi hai.")
        else:
            c = st.columns(3)
            kpi(c[0], "Total Bills", len(allb), "blue", "🧾")
            kpi(c[1], "Total Units", f"{allb['Units'].sum():g}", "purple", "🔌")
            kpi(c[2], "Total Bill Amount", inr(allb["Bill Amount"].sum()), "orange", "⚡")
            st.write("")
            sec("🏢 Property wise summary")
            ps = allb.groupby("Property").agg(Bills=("id", "count"), Units=("Units", "sum"),
                                              Amount=("Bill Amount", "sum"),
                                              Last_Reading=("Current Reading", "first")).reset_index()
            ps = ps.rename(columns={"Amount": "Bill Amount", "Last_Reading": "Latest Reading"})
            st.dataframe(ps, width="stretch", hide_index=True,
                         column_config={"Bill Amount": st.column_config.NumberColumn(format="₹%.0f")})
            sec("📋 Saare bills")
            pf = st.selectbox("Property filter", ["All"] + sorted(allb["Property"].dropna().unique().tolist()), key="eb_pf")
            show_electric(allb if pf == "All" else allb[allb["Property"] == pf])
            download_buttons({"Bijli Bills": allb.drop(columns="id")}, "Bijli_Bills", "Bijli Bills", "ebl")

    with tab3:
        allb = electric_table()
        if allb.empty:
            st.write("Abhi koi bijli bill nahi hai.")
        else:
            bopts = {f"#{r['id']} | {r['Property']} | {r['Month']} | {r['Last Reading']:g}→{r['Current Reading']:g} | "
                     f"{inr(r['Bill Amount'])}": int(r["id"]) for _, r in allb.iterrows()}
            bs = st.selectbox("Bill chunein", list(bopts.keys()), key="eb_es")
            b = q("SELECT * FROM electric_bills WHERE id=:i", {"i": bopts[bs]}).iloc[0]
            bid = int(b["id"])
            c1, c2, c3 = st.columns(3)
            em = c1.text_input("Bill Month", b["bill_month"] or "", key=f"ee_m_{bid}")
            ed = c2.date_input("Reading Date", value=pd.to_datetime(b["reading_date"]).date() if b["reading_date"] else date.today(),
                               format="DD/MM/YYYY", key=f"ee_d_{bid}")
            emn = c3.text_input("Meter No.", b["meter_no"] or "", key=f"ee_mn_{bid}")
            c1, c2, c3 = st.columns(3)
            ep = c1.number_input("Last Reading", min_value=0.0, value=float(b["prev_reading"] or 0), key=f"ee_p_{bid}")
            ec = c2.number_input("Current Reading", min_value=0.0, value=float(b["curr_reading"] or 0), key=f"ee_c_{bid}")
            er = c3.number_input("Rate per Unit", min_value=0.0, value=float(b["rate"] or 0), step=0.5, key=f"ee_r_{bid}")
            c1, c2, c3 = st.columns(3)
            ef = c1.number_input("Fixed Charge", min_value=0.0, value=float(b["fixed_charge"] or 0), key=f"ee_f_{bid}")
            eo = c2.number_input("Other Charge", min_value=0.0, value=float(b["other_charge"] or 0), key=f"ee_o_{bid}")
            eu = max(ec - ep, 0)
            ecalc = round(eu * er + ef + eo, 2)
            ea = c3.number_input("Bill Amount", min_value=0.0, value=float(b["bill_amount"] or 0), key=f"ee_a_{bid}",
                                 help=f"Calculation se: {inr(ecalc)} ({eu:g} units)")
            ech = st.checkbox("Tenant ke baki mein jodein", value=bool(b["charge_to_tenant"]),
                              disabled=b["tenant_id"] is None or pd.isna(b["tenant_id"]), key=f"ee_ch_{bid}")
            en = st.text_input("Note", b["note"] or "", key=f"ee_n_{bid}")
            st.caption(f"Readings ke hisaab se: {eu:g} units × ₹{er:g} + charges = {inr(ecalc)}")
            cc1, cc2, cc3 = st.columns(3)
            if cc1.button("🔄 Amount ko calculation se bharo", key=f"ee_rc_{bid}"):
                st.session_state[f"ee_a_{bid}"] = ecalc
                st.rerun()
            if cc2.button("💾 Update", type="primary", key=f"ee_up_{bid}"):
                if ec < ep:
                    st.error("Current reading, last reading se kam hai.")
                else:
                    run("""UPDATE electric_bills SET bill_month=:m, reading_date=:d, meter_no=:mn, prev_reading=:p,
                           curr_reading=:c, units=:u, rate=:r, fixed_charge=:f, other_charge=:o, bill_amount=:a,
                           charge_to_tenant=:ch, note=:n WHERE id=:i""",
                        {"m": em, "d": ed.isoformat(), "mn": emn, "p": ep, "c": ec, "u": eu, "r": er, "f": ef, "o": eo,
                         "a": ea, "ch": 1 if ech else 0, "n": en, "i": bid})
                    st.success("Update ho gaya ✅")
                    st.rerun()
            if cc3.button("🗑️ Delete", key=f"ee_del_{bid}"):
                run("DELETE FROM electric_bills WHERE id=:i", {"i": bid})
                st.success("Delete ho gaya")
                st.rerun()

# ------------------------------------------------------------------
# PROPERTY ADD / EDIT
# ------------------------------------------------------------------
elif page == "➕ Property Add / Edit":
    hero("➕ Property Add / Edit", "Nayi property jodein ya badlein")
    tab1, tab2 = st.tabs(["Nayi Property", "Edit / Delete"])
    with tab1:
        with st.form("addp", clear_on_submit=True):
            c1, c2 = st.columns(2)
            nm = c1.text_input("Property Name *", placeholder="e.g. Shop No. 3, Main Market")
            pt = c2.selectbox("Type", PROPERTY_TYPES)
            ad = st.text_area("Address")
            nt = st.text_input("Notes (optional)")
            if st.form_submit_button("💾 Save Property", type="primary"):
                if not nm.strip():
                    st.error("Property name zaroori hai")
                else:
                    run("INSERT INTO properties (name, ptype, address, notes, created_at) VALUES (:n,:t,:a,:o,:c)",
                        {"n": nm.strip(), "t": pt, "a": ad, "o": nt, "c": datetime.now().isoformat(timespec="seconds")})
                    st.success("Property save ho gayi ✅")
                    st.rerun()
    with tab2:
        if props.empty:
            st.write("Koi property nahi hai.")
        else:
            opts = {f"{r.name} ({r.ptype})": r.id for r in props.itertuples()}
            sel = st.selectbox("Property chunein", list(opts.keys()))
            p = props[props["id"] == opts[sel]].iloc[0]
            with st.form("editp"):
                c1, c2 = st.columns(2)
                nm = c1.text_input("Property Name", p["name"])
                pt = c2.selectbox("Type", PROPERTY_TYPES, index=PROPERTY_TYPES.index(p["ptype"]) if p["ptype"] in PROPERTY_TYPES else 0)
                ad = st.text_area("Address", p["address"] or "")
                nt = st.text_input("Notes", p["notes"] or "")
                if st.form_submit_button("💾 Update", type="primary"):
                    run("UPDATE properties SET name=:n, ptype=:t, address=:a, notes=:o WHERE id=:i",
                        {"n": nm, "t": pt, "a": ad, "o": nt, "i": int(p["id"])})
                    st.success("Update ho gaya ✅")
                    st.rerun()
            has_t = (not summ.empty) and (summ["property_id"] == p["id"]).any()
            if has_t:
                st.caption("Is property par tenant hain, isliye delete nahi ho sakti.")
            elif st.button("🗑️ Delete Property"):
                run("DELETE FROM electric_bills WHERE property_id=:i", {"i": int(p["id"])})
                run("DELETE FROM properties WHERE id=:i", {"i": int(p["id"])})
                st.success("Delete ho gayi")
                st.rerun()

# ------------------------------------------------------------------
# TENANT ADD / EDIT
# ------------------------------------------------------------------
elif page == "➕ Tenant Add / Edit":
    hero("➕ Tenant Add / Edit", "Naya tenant jodein, badlein ya vacate karein")
    if props.empty:
        st.warning("Pehle property add karein.")
        st.stop()
    popts = {f"{r.name} ({r.ptype})": r.id for r in props.itertuples()}
    tab1, tab2 = st.tabs(["Naya Tenant", "Edit / Vacate / Delete"])
    with tab1:
        with st.form("addt", clear_on_submit=True):
            ps = st.selectbox("Property *", list(popts.keys()))
            c1, c2 = st.columns(2)
            nm = c1.text_input("Tenant Name *")
            mb = c2.text_input("Mobile")
            c3, c4, c5 = st.columns(3)
            rent = c3.number_input("Monthly Rent (₹) *", min_value=0.0, step=500.0)
            dep = c4.number_input("Security Deposit (₹)", min_value=0.0, step=1000.0)
            ob = c5.number_input("Opening Balance / Purana Baki (₹)", min_value=0.0, step=500.0,
                                 help="Agar software shuru karne se pehle ka koi rent baki hai to yahan likhein")
            sd = st.date_input("Rent Start Date *", value=date.today().replace(day=1), format="DD/MM/YYYY",
                               help="Is mahine se har mahine ka rent judega")
            nt = st.text_input("Notes (optional)")
            if st.form_submit_button("💾 Save Tenant", type="primary"):
                if not nm.strip():
                    st.error("Tenant name zaroori hai")
                else:
                    run("""INSERT INTO tenants (property_id, name, mobile, monthly_rent, deposit, opening_balance,
                           start_date, active, notes, created_at) VALUES (:p,:n,:m,:r,:d,:o,:s,1,:nt,:c)""",
                        {"p": int(popts[ps]), "n": nm.strip(), "m": mb, "r": rent, "d": dep, "o": ob,
                         "s": sd.isoformat(), "nt": nt, "c": datetime.now().isoformat(timespec="seconds")})
                    st.success("Tenant save ho gaya ✅")
                    st.rerun()
    with tab2:
        if summ.empty:
            st.write("Koi tenant nahi hai.")
        else:
            topts = {f"{r.name} — {r.property_name} ({r.status})": r.id for r in summ.itertuples()}
            sel = st.selectbox("Tenant chunein", list(topts.keys()))
            t = q("SELECT * FROM tenants WHERE id=:i", {"i": int(topts[sel])}).iloc[0]
            pkeys = list(popts.keys())
            pidx = [popts[k] for k in pkeys].index(t["property_id"]) if t["property_id"] in popts.values() else 0
            with st.form("editt"):
                ps = st.selectbox("Property", pkeys, index=pidx)
                c1, c2 = st.columns(2)
                nm = c1.text_input("Tenant Name", t["name"])
                mb = c2.text_input("Mobile", t["mobile"] or "")
                c3, c4, c5 = st.columns(3)
                rent = c3.number_input("Monthly Rent (₹)", min_value=0.0, value=float(t["monthly_rent"] or 0), step=500.0)
                dep = c4.number_input("Deposit (₹)", min_value=0.0, value=float(t["deposit"] or 0), step=1000.0)
                ob = c5.number_input("Opening Balance (₹)", min_value=0.0, value=float(t["opening_balance"] or 0), step=500.0)
                c6, c7 = st.columns(2)
                sd = c6.date_input("Start Date", value=pd.to_datetime(t["start_date"]).date() if t["start_date"] else date.today(), format="DD/MM/YYYY")
                is_active = c7.checkbox("Active (abhi rehte hain)", value=bool(t["active"]))
                ed = st.date_input("Vacate / End Date (sirf vacate hone par)",
                                   value=pd.to_datetime(t["end_date"]).date() if t["end_date"] else date.today(), format="DD/MM/YYYY")
                nt = st.text_input("Notes", t["notes"] or "")
                if st.form_submit_button("💾 Update", type="primary"):
                    run("""UPDATE tenants SET property_id=:p, name=:n, mobile=:m, monthly_rent=:r, deposit=:d,
                           opening_balance=:o, start_date=:s, active=:a, end_date=:e, notes=:nt WHERE id=:i""",
                        {"p": int(popts[ps]), "n": nm, "m": mb, "r": rent, "d": dep, "o": ob, "s": sd.isoformat(),
                         "a": 1 if is_active else 0, "e": None if is_active else ed.isoformat(), "nt": nt, "i": int(t["id"])})
                    st.success("Update ho gaya ✅")
                    st.rerun()
            st.caption("Rent badhne par: purane tenant ko 'Vacated' karke (end date ke saath) usi naam se naya entry naye rent ke saath bana sakte hain.")
            with st.expander("🗑️ Tenant delete karein (saari payments bhi delete hongi)"):
                if st.checkbox("Haan, mujhe pakka delete karna hai"):
                    if st.button("Delete Tenant"):
                        run("DELETE FROM payments WHERE tenant_id=:i", {"i": int(t["id"])})
                        run("UPDATE electric_bills SET tenant_id=NULL, charge_to_tenant=0 WHERE tenant_id=:i", {"i": int(t["id"])})
                        run("DELETE FROM tenants WHERE id=:i", {"i": int(t["id"])})
                        st.success("Delete ho gaya")
                        st.rerun()

# ------------------------------------------------------------------
# REPORTS
# ------------------------------------------------------------------
elif page == "📑 Reports & Export":
    hero("📑 Reports & Export", "Saari reports ek jagah · har report ka Excel aur PDF download")
    MONEY_FMT = lambda cols: {c: st.column_config.NumberColumn(c, format="₹%.0f") for c in cols}

    def rep_download(df_or_dict, fname):
        sheets = df_or_dict if isinstance(df_or_dict, dict) else {"Report": df_or_dict}
        st.write("")
        download_buttons(sheets, fname, rsel.split(" ", 1)[1].split("(")[0].strip(), f"rep_{fname}")

    REPORTS = [
        "📅 Monthly Rent Report (mahine ka hisaab)",
        "👤 Tenant Report",
        "🏢 Property Details Report",
        "⚠️ Baki / Outstanding Report",
        "💵 Collection Report (date wise)",
        "⚡ Bijli Bill Report",
        "📈 Saal bhar ka Summary (month wise)",
        "🔐 Security Deposit Report",
        "🏚️ Vacant Property Report",
        "⬇️ Poora Data Excel (sab ek saath)",
    ]
    rsel = st.selectbox("Report chunein", REPORTS, key="rep_sel")
    st.write("")

    allpay = q("""SELECT pm.id, pm.tenant_id, pm.pay_date, pm.amount, pm.mode, pm.for_month, pm.note,
                  t.name AS tenant, t.mobile, p.id AS property_id, p.name AS property, p.ptype
                  FROM payments pm JOIN tenants t ON t.id=pm.tenant_id LEFT JOIN properties p ON p.id=t.property_id""")
    allpay["pay_date"] = pd.to_datetime(allpay["pay_date"], errors="coerce")
    alleb = q("""SELECT e.*, p.name AS property, t.name AS tenant FROM electric_bills e
                 LEFT JOIN properties p ON p.id=e.property_id LEFT JOIN tenants t ON t.id=e.tenant_id""")
    alleb["reading_date"] = pd.to_datetime(alleb["reading_date"], errors="coerce")

    def occupied_in(r, m_start, m_end):
        """Tenant was renting during this month?"""
        if not r["start_date"]:
            return False
        s = pd.to_datetime(r["start_date"])
        s_month = pd.Timestamp(s.year, s.month, 1)
        if s_month > m_start:
            return False
        if not r["active"] and r["end_date"]:
            e = pd.to_datetime(r["end_date"])
            if pd.Timestamp(e.year, e.month, 1) < m_start:
                return False
        return True

    def month_rows(m_start):
        m_end = m_start + pd.offsets.MonthEnd(0)
        rows = []
        if summ.empty:
            return pd.DataFrame()
        for _, r in summ.iterrows():
            occ = occupied_in(r, m_start, m_end)
            rent = float(r["monthly_rent"] or 0) if occ else 0.0
            ebm = alleb[(alleb["tenant_id"] == r["id"]) & (alleb["charge_to_tenant"] == 1)
                        & (alleb["reading_date"] >= m_start) & (alleb["reading_date"] <= m_end)]["bill_amount"].sum()
            rec = allpay[(allpay["tenant_id"] == r["id"]) & (allpay["pay_date"] >= m_start)
                         & (allpay["pay_date"] <= m_end)]["amount"].sum()
            if not occ and ebm == 0 and rec == 0:
                continue
            due = rent + ebm
            status = "✅ Paid" if rec >= due and due > 0 else ("🟡 Partial" if rec > 0 else ("➖" if due == 0 else "❌ Unpaid"))
            rows.append({"Property": r["property_name"], "Type": r["ptype"], "Tenant": r["name"], "Mobile": r["mobile"],
                         "Rent": rent, "Bijli Bill": float(ebm), "Total (is mahine)": due,
                         "Received (is mahine)": float(rec), "Is mahine ka baki": due - rec,
                         "Status": status, "Kul Balance (ab tak)": float(r["balance"])})
        return pd.DataFrame(rows)

    # ---------------------------------------------------------------
    if rsel.startswith("📅"):
        sec("📅 Monthly Rent Report")
        c1, c2 = st.columns(2)
        today = date.today()
        mnames = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        mm = c1.selectbox("Mahina", mnames, index=today.month - 1, key="mr_m")
        yy = c2.selectbox("Saal", list(range(today.year - 5, today.year + 2)), index=5, key="mr_y")
        ms = pd.Timestamp(int(yy), mnames.index(mm) + 1, 1)
        df = month_rows(ms)
        if df.empty:
            st.info("Is mahine ka koi data nahi hai.")
        else:
            c = st.columns(4)
            kpi(c[0], "Is mahine ka Rent", inr(df["Rent"].sum()), "blue", "🏠")
            kpi(c[1], "Bijli Bill", inr(df["Bijli Bill"].sum()), "orange", "⚡")
            kpi(c[2], "Received", inr(df["Received (is mahine)"].sum()), "green", "✅")
            kpi(c[3], "Is mahine ka baki", inr(df["Is mahine ka baki"].clip(lower=0).sum()), "red", "⏳")
            st.write("")
            paid = (df["Status"] == "✅ Paid").sum(); part = (df["Status"] == "🟡 Partial").sum(); unp = (df["Status"] == "❌ Unpaid").sum()
            st.markdown(f"**{mm} {yy}:** ✅ Paid: **{paid}** &nbsp; 🟡 Partial: **{part}** &nbsp; ❌ Unpaid: **{unp}**")
            st.dataframe(df, width="stretch", hide_index=True, column_config=MONEY_FMT(
                ["Rent", "Bijli Bill", "Total (is mahine)", "Received (is mahine)", "Is mahine ka baki", "Kul Balance (ab tak)"]))
            rep_download(df, f"Monthly_Rent_{mm}_{yy}")

    # ---------------------------------------------------------------
    elif rsel.startswith("👤"):
        sec("👤 Tenant Report")
        if summ.empty:
            st.info("Koi tenant nahi hai.")
        else:
            stf = st.radio("Status", ["All", "Active", "Vacated"], horizontal=True, key="tr_s")
            ts = summ if stf == "All" else summ[summ["status"] == stf]
            df = pd.DataFrame({
                "Tenant": ts["name"], "Mobile": ts["mobile"], "Property": ts["property_name"], "Type": ts["ptype"],
                "Address": ts["address"], "Monthly Rent": ts["monthly_rent"], "Deposit": ts["deposit"],
                "Start Date": ts["start_date"], "End Date": ts["end_date"], "Months": ts["months"],
                "Purana Baki": ts["opening_balance"], "Rent Due": ts["rent_only"], "Bijli Bill": ts["electric"],
                "Total Due": ts["rent_due"], "Received": ts["received"], "Balance": ts["balance"],
                "Last Paid": ts["last_paid"], "Status": ts["status"]})
            c = st.columns(4)
            kpi(c[0], "Tenants", len(df), "purple", "👥")
            kpi(c[1], "Total Due", inr(df["Total Due"].sum()), "indigo", "🧾")
            kpi(c[2], "Received", inr(df["Received"].sum()), "green", "✅")
            kpi(c[3], "Balance", inr(df["Balance"].sum()), "red", "⏳")
            st.write("")
            st.dataframe(df, width="stretch", hide_index=True, column_config=MONEY_FMT(
                ["Monthly Rent", "Deposit", "Purana Baki", "Rent Due", "Bijli Bill", "Total Due", "Received", "Balance"]))
            # all ledgers in one excel
            sheets = {"Tenant Report": df}
            for _, r in ts.iterrows():
                led = tenant_ledger(int(r["id"]))
                if not led.empty:
                    nm = f"{r['name']}"[:24]
                    key = nm; i = 2
                    while key in sheets:
                        key = f"{nm[:21]}_{i}"; i += 1
                    sheets[key] = led
            rep_download(sheets, "Tenant_Report")
            st.caption("Excel mein har tenant ka ledger alag sheet mein hai.")

    # ---------------------------------------------------------------
    elif rsel.startswith("🏢"):
        sec("🏢 Property Details Report")
        if props.empty:
            st.info("Koi property nahi hai.")
        else:
            rows = []
            for _, p in props.iterrows():
                ts = summ[summ["property_id"] == p["id"]] if not summ.empty else pd.DataFrame()
                act = ts[ts["active"] == 1] if not ts.empty else ts
                pe = alleb[alleb["property_id"] == p["id"]].sort_values("reading_date")
                rows.append({
                    "Property": p["name"], "Type": p["ptype"], "Address": p["address"],
                    "Status": "🟢 Occupied" if not act.empty else "⚪ Vacant",
                    "Current Tenant": ", ".join(act["name"].tolist()) if not act.empty else "-",
                    "Mobile": ", ".join([str(x) for x in act["mobile"].fillna("").tolist() if x]) if not act.empty else "",
                    "Monthly Rent": float(act["monthly_rent"].sum()) if not act.empty else 0.0,
                    "Deposit": float(act["deposit"].sum()) if not act.empty else 0.0,
                    "Kul Tenants (ab tak)": len(ts),
                    "Total Rent Due": float(ts["rent_only"].sum()) if not ts.empty else 0.0,
                    "Bijli Bill (tenant)": float(ts["electric"].sum()) if not ts.empty else 0.0,
                    "Received": float(ts["received"].sum()) if not ts.empty else 0.0,
                    "Balance": float(ts["balance"].sum()) if not ts.empty else 0.0,
                    "Meter No": (pe["meter_no"].dropna().iloc[-1] if not pe["meter_no"].dropna().empty else ""),
                    "Last Meter Reading": float(pe["curr_reading"].iloc[-1]) if not pe.empty else None,
                    "Notes": p["notes"],
                })
            df = pd.DataFrame(rows)
            tf = st.selectbox("Type filter", ["All"] + PROPERTY_TYPES, key="pr_t")
            if tf != "All":
                df = df[df["Type"] == tf]
            c = st.columns(4)
            kpi(c[0], "Properties", len(df), "blue", "🏢")
            kpi(c[1], "Occupied", (df["Status"] == "🟢 Occupied").sum(), "green", "🟢")
            kpi(c[2], "Vacant", (df["Status"] == "⚪ Vacant").sum(), "orange", "🔑")
            kpi(c[3], "Monthly Rent", inr(df["Monthly Rent"].sum()), "teal", "📅")
            st.write("")
            st.dataframe(df, width="stretch", hide_index=True, column_config=MONEY_FMT(
                ["Monthly Rent", "Deposit", "Total Rent Due", "Bijli Bill (tenant)", "Received", "Balance"]))
            tsum = df.groupby("Type").agg(Properties=("Property", "count"), Monthly_Rent=("Monthly Rent", "sum"),
                                          Balance=("Balance", "sum")).reset_index()
            st.markdown("**Type wise**")
            st.dataframe(tsum.rename(columns={"Monthly_Rent": "Monthly Rent"}), hide_index=True,
                         column_config=MONEY_FMT(["Monthly Rent", "Balance"]))
            rep_download({"Property Details": df, "Type wise": tsum}, "Property_Report")

    # ---------------------------------------------------------------
    elif rsel.startswith("⚠️"):
        sec("⚠️ Baki / Outstanding Report")
        if summ.empty:
            st.info("Koi tenant nahi hai.")
        else:
            ts = summ[summ["balance"] > 0].copy()
            if ts.empty:
                st.success("Kisi ka kuch baki nahi hai 👍")
            else:
                ts["Kitne mahine ka baki"] = (ts["balance"] / ts["monthly_rent"].replace(0, pd.NA)).astype(float).round(1)
                ts["Last Paid"] = ts["last_paid"].fillna("Kabhi nahi")
                df = pd.DataFrame({
                    "Tenant": ts["name"], "Mobile": ts["mobile"], "Property": ts["property_name"],
                    "Monthly Rent": ts["monthly_rent"], "Rent Due": ts["rent_only"], "Bijli Bill": ts["electric"],
                    "Total Due": ts["rent_due"], "Received": ts["received"], "Baki": ts["balance"],
                    "Kitne mahine ka baki": ts["Kitne mahine ka baki"], "Last Paid": ts["Last Paid"],
                    "Status": ts["status"]}).sort_values("Baki", ascending=False)
                c = st.columns(3)
                kpi(c[0], "Baki wale tenants", len(df), "orange", "👥")
                kpi(c[1], "Kul Baki", inr(df["Baki"].sum()), "red", "⏳")
                kpi(c[2], "3+ mahine baki", int((df["Kitne mahine ka baki"] >= 3).sum()), "pink", "🚨")
                st.write("")
                st.dataframe(df, width="stretch", hide_index=True, column_config=MONEY_FMT(
                    ["Monthly Rent", "Rent Due", "Bijli Bill", "Total Due", "Received", "Baki"]))
                rep_download(df, "Baki_Report")

    # ---------------------------------------------------------------
    elif rsel.startswith("💵"):
        sec("💵 Collection Report (date wise)")
        c1, c2 = st.columns(2)
        d1 = c1.date_input("From", value=date.today().replace(day=1), format="DD/MM/YYYY", key="cr_d1")
        d2 = c2.date_input("To", value=date.today(), format="DD/MM/YYYY", key="cr_d2")
        pf = st.selectbox("Property", ["All"] + props["name"].tolist(), key="cr_p")
        col = allpay[(allpay["pay_date"] >= pd.Timestamp(d1)) & (allpay["pay_date"] <= pd.Timestamp(d2))]
        if pf != "All":
            col = col[col["property"] == pf]
        col = col.sort_values("pay_date")
        df = pd.DataFrame({"Date": col["pay_date"].dt.strftime("%d-%m-%Y"), "Property": col["property"],
                           "Type": col["ptype"], "Tenant": col["tenant"], "Mobile": col["mobile"],
                           "Amount": col["amount"], "Mode": col["mode"], "For Month": col["for_month"], "Note": col["note"]})
        c = st.columns(3)
        kpi(c[0], "Total Collection", inr(df["Amount"].sum()), "green", "💵")
        kpi(c[1], "Entries", len(df), "blue", "🧾")
        kpi(c[2], "Cash", inr(df[df["Mode"] == "Cash"]["Amount"].sum()), "teal", "💴")
        st.write("")
        if df.empty:
            st.info("Is samay mein koi collection nahi hai.")
        else:
            st.dataframe(df, width="stretch", hide_index=True, column_config=MONEY_FMT(["Amount"]))
            mw = df.groupby("Mode")["Amount"].sum().reset_index()
            pw = df.groupby("Property")["Amount"].sum().reset_index()
            a, b = st.columns(2)
            a.markdown("**Mode wise**"); a.dataframe(mw, hide_index=True, column_config=MONEY_FMT(["Amount"]))
            b.markdown("**Property wise**"); b.dataframe(pw, hide_index=True, column_config=MONEY_FMT(["Amount"]))
            rep_download({"Collection": df, "Mode wise": mw, "Property wise": pw}, "Collection_Report")

    # ---------------------------------------------------------------
    elif rsel.startswith("⚡"):
        sec("⚡ Bijli Bill Report")
        c1, c2 = st.columns(2)
        d1 = c1.date_input("From", value=date(date.today().year, 1, 1), format="DD/MM/YYYY", key="er_d1")
        d2 = c2.date_input("To", value=date.today(), format="DD/MM/YYYY", key="er_d2")
        pf = st.selectbox("Property", ["All"] + props["name"].tolist(), key="er_p")
        eb = alleb[(alleb["reading_date"] >= pd.Timestamp(d1)) & (alleb["reading_date"] <= pd.Timestamp(d2))]
        if pf != "All":
            eb = eb[eb["property"] == pf]
        eb = eb.sort_values(["property", "reading_date"])
        df = pd.DataFrame({"Property": eb["property"], "Month": eb["bill_month"],
                           "Reading Date": eb["reading_date"].dt.strftime("%d-%m-%Y"), "Meter No": eb["meter_no"],
                           "Tenant": eb["tenant"].fillna("-"), "Last Reading": eb["prev_reading"],
                           "Current Reading": eb["curr_reading"], "Units": eb["units"], "Rate/Unit": eb["rate"],
                           "Fixed Charge": eb["fixed_charge"], "Other Charge": eb["other_charge"],
                           "Bill Amount": eb["bill_amount"],
                           "Kaun Bharega": eb["charge_to_tenant"].map({1: "Tenant se", 0: "Owner"})})
        c = st.columns(3)
        kpi(c[0], "Total Units", f"{df['Units'].sum():g}", "purple", "🔌")
        kpi(c[1], "Total Bill", inr(df["Bill Amount"].sum()), "orange", "⚡")
        kpi(c[2], "Tenant se vasool", inr(df[df["Kaun Bharega"] == "Tenant se"]["Bill Amount"].sum()), "green", "✅")
        st.write("")
        if df.empty:
            st.info("Is samay mein koi bijli bill nahi hai.")
        else:
            st.dataframe(df, width="stretch", hide_index=True,
                         column_config=MONEY_FMT(["Fixed Charge", "Other Charge", "Bill Amount"]))
            pw = df.groupby("Property").agg(Bills=("Units", "count"), Units=("Units", "sum"),
                                            Amount=("Bill Amount", "sum")).reset_index()
            pw["Avg Units / Bill"] = (pw["Units"] / pw["Bills"]).round(1)
            st.markdown("**Property wise bijli kharch**")
            st.dataframe(pw.rename(columns={"Amount": "Bill Amount"}), hide_index=True, width="stretch",
                         column_config=MONEY_FMT(["Bill Amount"]))
            rep_download({"Bijli Bills": df, "Property wise": pw}, "Bijli_Report")

    # ---------------------------------------------------------------
    elif rsel.startswith("📈"):
        sec("📈 Saal bhar ka Summary")
        today = date.today()
        yy = st.selectbox("Saal", list(range(today.year - 5, today.year + 1)), index=5, key="ys_y")
        rows = []
        for m in range(1, 13):
            ms = pd.Timestamp(int(yy), m, 1)
            if ms > pd.Timestamp(today):
                break
            md = month_rows(ms)
            rows.append({"Month": ms.strftime("%b %Y"),
                         "Rent": float(md["Rent"].sum()) if not md.empty else 0.0,
                         "Bijli Bill": float(md["Bijli Bill"].sum()) if not md.empty else 0.0,
                         "Collection": float(md["Received (is mahine)"].sum()) if not md.empty else 0.0})
        df = pd.DataFrame(rows)
        if df.empty:
            st.info("Data nahi hai.")
        else:
            df["Total Due"] = df["Rent"] + df["Bijli Bill"]
            df["Farak (Due - Collection)"] = df["Total Due"] - df["Collection"]
            c = st.columns(3)
            kpi(c[0], f"{yy} Rent + Bijli", inr(df["Total Due"].sum()), "indigo", "🧾")
            kpi(c[1], f"{yy} Collection", inr(df["Collection"].sum()), "green", "💵")
            kpi(c[2], "Farak", inr(df["Farak (Due - Collection)"].sum()), "red", "⏳")
            st.write("")
            st.bar_chart(df.set_index("Month")[["Total Due", "Collection"]], color=["#8b5cf6", "#22c55e"],
                         stack=False)
            st.dataframe(df, width="stretch", hide_index=True,
                         column_config=MONEY_FMT(["Rent", "Bijli Bill", "Collection", "Total Due", "Farak (Due - Collection)"]))
            rep_download(df, f"Year_Summary_{yy}")

    # ---------------------------------------------------------------
    elif rsel.startswith("🔐"):
        sec("🔐 Security Deposit Report")
        if summ.empty:
            st.info("Koi tenant nahi hai.")
        else:
            ts = summ[summ["deposit"].fillna(0) > 0]
            df = pd.DataFrame({"Tenant": ts["name"], "Mobile": ts["mobile"], "Property": ts["property_name"],
                               "Deposit": ts["deposit"], "Start Date": ts["start_date"], "Status": ts["status"],
                               "Abhi ka Baki": ts["balance"],
                               "Deposit - Baki (wapas dena)": ts["deposit"] - ts["balance"].clip(lower=0)})
            c = st.columns(2)
            kpi(c[0], "Kul Deposit (Active)", inr(ts[ts["active"] == 1]["deposit"].sum()), "teal", "🔐")
            kpi(c[1], "Tenants", len(df), "purple", "👥")
            st.write("")
            if df.empty:
                st.info("Kisi tenant ka deposit nahi hai.")
            else:
                st.dataframe(df, width="stretch", hide_index=True,
                             column_config=MONEY_FMT(["Deposit", "Abhi ka Baki", "Deposit - Baki (wapas dena)"]))
                rep_download(df, "Deposit_Report")

    # ---------------------------------------------------------------
    elif rsel.startswith("🏚️"):
        sec("🏚️ Vacant (Khali) Property Report")
        occ_ids = set(summ[summ["active"] == 1]["property_id"].tolist()) if not summ.empty else set()
        vac = props[~props["id"].isin(occ_ids)]
        rows = []
        for _, p in vac.iterrows():
            old = summ[summ["property_id"] == p["id"]] if not summ.empty else pd.DataFrame()
            last_end = old["end_date"].dropna().max() if not old.empty else None
            last_t = old.sort_values("end_date").iloc[-1] if not old.empty else None
            rows.append({"Property": p["name"], "Type": p["ptype"], "Address": p["address"],
                         "Khali kab se": last_end or "Kabhi rent par nahi di",
                         "Pichhla Tenant": last_t["name"] if last_t is not None else "-",
                         "Pichhla Rent": float(last_t["monthly_rent"]) if last_t is not None else 0.0})
        df = pd.DataFrame(rows)
        kpi(st.columns(3)[0], "Khali Properties", len(df), "orange", "🔑")
        st.write("")
        if df.empty:
            st.success("Saari properties rent par hain 👍")
        else:
            st.dataframe(df, width="stretch", hide_index=True, column_config=MONEY_FMT(["Pichhla Rent"]))
            rep_download(df, "Vacant_Report")

    # ---------------------------------------------------------------
    else:
        sec("⬇️ Poora Data Excel (sab ek saath)")
        if summ.empty and props.empty:
            st.write("Export ke liye data nahi hai.")
        else:
            tw = summ[list(DISPLAY_COLS.keys())].rename(columns=DISPLAY_COLS) if not summ.empty else pd.DataFrame()
            pw = summ.groupby(["property_name", "ptype", "address"], dropna=False).agg(
                Tenants=("id", "count"), Total_Due=("rent_due", "sum"),
                Received=("received", "sum"), Balance=("balance", "sum")).reset_index().rename(
                columns={"property_name": "Property", "ptype": "Type", "address": "Address"}) if not summ.empty else pd.DataFrame()
            ap = allpay.sort_values("pay_date")
            apd = pd.DataFrame({"Date": ap["pay_date"].dt.strftime("%d-%m-%Y"), "Property": ap["property"],
                                "Tenant": ap["tenant"], "Amount": ap["amount"], "Mode": ap["mode"],
                                "For Month": ap["for_month"], "Note": ap["note"]})
            st.write("Is Excel mein ye sheets hongi: Tenant Wise, Property Wise, All Payments, Bijli Bills, Properties.")
            rep_download({"Tenant Wise": tw, "Property Wise": pw, "All Payments": apd,
                          "Bijli Bills": electric_table().drop(columns=["id"], errors="ignore"),
                          "Properties": props.drop(columns=["id", "created_at"], errors="ignore")}, "Full_Rent_Report")



# ------------------------------------------------------------------
# PASSWORD CHANGE
# ------------------------------------------------------------------
elif page == "🔑 Password Change":
    hero("🔑 Password Change", "Login ka password badlein")
    _, mid, _ = st.columns([1, 2, 1])
    with mid:
        with st.form("pwd_change", clear_on_submit=True):
            old = st.text_input("Purana Password", type="password")
            new1 = st.text_input("Naya Password", type="password")
            new2 = st.text_input("Naya Password dobara", type="password")
            if st.form_submit_button("💾 Password badlein", type="primary", width="stretch"):
                if not check_pwd(old):
                    st.error("Purana password galat hai.")
                elif len(new1) < 4:
                    st.error("Naya password kam se kam 4 akshar ka hona chahiye.")
                elif new1 != new2:
                    st.error("Dono naye password match nahi ho rahe.")
                elif new1 == old:
                    st.error("Naya password purane se alag rakhein.")
                else:
                    set_setting("pwd_hash", hash_pwd(new1))
                    st.success("Password badal gaya ✅ Agli baar naye password se login karein.")
        st.caption("Password database mein surakshit (encrypted) roop mein save hota hai. "
                   "Password bhool jayein to SN Softech Solutions (9993199719) se sampark karein.")

st.markdown('<div class="footer">© SN Softech Solutions · Smart Software Solutions for Growing Businesses · 📞 9993199719</div>',
            unsafe_allow_html=True)

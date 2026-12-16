"""
SN Rent Manager - Rental Property Management Software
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
from urllib.parse import quote
from datetime import date, datetime

import pandas as pd
import streamlit as st
from sqlalchemy import create_engine, text

# ------------------------------------------------------------------
# PAGE CONFIG
# ------------------------------------------------------------------
st.set_page_config(page_title="SN Rent Manager", page_icon="🏠", layout="wide")

PROPERTY_TYPES = ["Shop", "Godown", "House", "Flat", "Office", "Land / Plot", "Other"]
PAY_MODES = ["Cash", "UPI", "Bank Transfer", "Cheque", "Other"]


def secret(key, default=None):
    try:
        return st.secrets.get(key, default)
    except Exception:
        return default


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


def q(sql, params=None):
    with engine.connect() as c:
        return pd.read_sql(text(sql), c, params=params or {})


def run(sql, params=None):
    with engine.begin() as c:
        c.execute(text(sql), params or {})


init_db()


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
    t["rent_due"] = t["months"] * t["monthly_rent"].fillna(0) + t["opening_balance"].fillna(0)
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
                     "Particulars": "Opening Balance (purana baki)", "Rent Due": float(r.opening_balance), "Received": 0.0})
    if r.start_date:
        s = pd.to_datetime(r.start_date)
        n = months_between(r.start_date, r.end_date if (not r.active and r.end_date) else None)
        for i in range(n):
            m = (s + pd.DateOffset(months=i))
            rows.append({"Date": m.date(), "Particulars": f"Rent - {m.strftime('%b %Y')}",
                         "Rent Due": float(r.monthly_rent or 0), "Received": 0.0})
    pay = q("SELECT * FROM payments WHERE tenant_id=:i", {"i": tid})
    for p in pay.itertuples():
        part = f"Received ({p.mode})"
        if p.for_month:
            part += f" for {p.for_month}"
        if p.note:
            part += f" - {p.note}"
        rows.append({"Date": pd.to_datetime(p.pay_date).date(), "Particulars": part,
                     "Rent Due": 0.0, "Received": float(p.amount or 0)})
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["_o"] = df["Received"].gt(0).astype(int)
    df = df.sort_values(["Date", "_o"]).drop(columns="_o").reset_index(drop=True)
    df["Balance"] = (df["Rent Due"] - df["Received"]).cumsum()
    return df


def to_excel(sheets: dict):
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for name, df in sheets.items():
            df.to_excel(w, sheet_name=name[:31], index=False)
            ws = w.sheets[name[:31]]
            for col in ws.columns:
                width = max(len(str(c.value or "")) for c in col) + 2
                ws.column_dimensions[col[0].column_letter].width = min(width, 45)
    return buf.getvalue()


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
    st.markdown(f'<div class="hero"><h2>{title}</h2><p>{sub}</p></div>', unsafe_allow_html=True)


def sec(text_):
    st.markdown(f'<div class="sec">{text_}</div>', unsafe_allow_html=True)


# ------------------------------------------------------------------
# LOGIN
# ------------------------------------------------------------------
def login():
    pwd = secret("APP_PASSWORD", "admin123")
    if st.session_state.get("ok"):
        return True
    st.markdown("""<style>
    [data-testid="stSidebar"], [data-testid="collapsedControl"] {display: none;}
    .block-container {padding-top: 4rem;}
    [data-testid="stForm"] {border-radius: 14px; box-shadow: 0 4px 18px rgba(0,0,0,0.06); background: #ffffff;}
    </style>""", unsafe_allow_html=True)
    _, mid, _ = st.columns([1, 1, 1])
    with mid:
        st.markdown("<h3 style='text-align:center;margin-bottom:0'>🏠 SN Rent Manager</h3>"
                    "<p style='text-align:center;color:#6b7280;margin-top:4px'>Rental Property Management Software</p>",
                    unsafe_allow_html=True)
        with st.form("login"):
            p = st.text_input("Password", type="password")
            if st.form_submit_button("Login", type="primary", width="stretch"):
                if p == pwd:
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
owner = secret("OWNER_NAME", "")
st.sidebar.markdown("## 🏠 SN Rent Manager")
if owner:
    st.sidebar.caption(f"Owner: {owner}")
page = st.sidebar.radio("Menu", [
    "📊 Dashboard",
    "🏢 Property Wise",
    "👤 Tenant Wise",
    "💰 Rent Receive",
    "➕ Property Add / Edit",
    "➕ Tenant Add / Edit",
    "📑 Reports & Export",
])
st.sidebar.markdown("---")
st.sidebar.caption("Database: " + ("☁️ Cloud (PostgreSQL)" if IS_PG else "💾 Local (SQLite)"))
if st.sidebar.button("Logout"):
    st.session_state.ok = False
    st.rerun()
st.sidebar.markdown('<div class="footer">SN Softech Solutions<br>Smart Software Solutions for Growing Businesses<br>📞 9993199719</div>',
                    unsafe_allow_html=True)

props = q("SELECT * FROM properties ORDER BY name")
summ = tenant_summary()

DISPLAY_COLS = {
    "property_name": "Property", "ptype": "Type", "address": "Address", "name": "Tenant",
    "mobile": "Mobile", "monthly_rent": "Monthly Rent", "start_date": "Start Date",
    "months": "Months", "rent_due": "Total Rent Due", "received": "Amount Received",
    "balance": "Balance", "last_paid": "Last Paid", "status": "Status",
}


def show_table(df, cols=None):
    cols = cols or list(DISPLAY_COLS.keys())
    d = df[[c for c in cols if c in df.columns]].rename(columns=DISPLAY_COLS)
    money = ["Monthly Rent", "Total Rent Due", "Amount Received", "Balance", "Rent Due", "Received", "Deposit"]
    cfg = {c: st.column_config.NumberColumn(c, format="₹%.0f") for c in money if c in d.columns}
    st.dataframe(d, width="stretch", hide_index=True, column_config=cfg)


# ------------------------------------------------------------------
# DASHBOARD
# ------------------------------------------------------------------
if page == "📊 Dashboard":
    hero("📊 Dashboard", f"Aaj ki tareekh: {date.today().strftime('%d %B %Y')} · Saari properties ka hisaab ek nazar mein")
    act = summ[summ["active"] == 1] if not summ.empty else summ
    c = st.columns(4)
    kpi(c[0], "Total Properties", len(props), "blue", "🏢")
    kpi(c[1], "Active Tenants", len(act), "purple", "👥")
    kpi(c[2], "Monthly Rent (Active)", inr(act["monthly_rent"].sum() if not act.empty else 0), "teal", "📅")
    vacant = len(props) - (act["property_id"].nunique() if not act.empty else 0)
    kpi(c[3], "Vacant Properties", vacant, "orange", "🔑")
    st.write("")
    c = st.columns(3)
    kpi(c[0], "Total Rent Due", inr(summ["rent_due"].sum() if not summ.empty else 0), "indigo", "🧾")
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
            show_table(due, ["property_name", "ptype", "name", "mobile", "monthly_rent", "rent_due", "received", "balance", "last_paid"])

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
                    show_table(ts, ["name", "mobile", "monthly_rent", "start_date", "months", "rent_due", "received", "balance", "last_paid", "status"])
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
        kpi(c[0], "Total Rent Due", inr(r["rent_due"]), "indigo", "🧾")
        kpi(c[1], "Amount Received", inr(r["received"]), "green", "✅")
        kpi(c[2], "Balance", inr(r["balance"]), "red", "⏳")
        st.write("")
        led = tenant_ledger(tid)
        if not led.empty:
            st.dataframe(led, width="stretch", hide_index=True, column_config={
                c: st.column_config.NumberColumn(c, format="₹%.0f") for c in ["Rent Due", "Received", "Balance"]})
            st.download_button("⬇️ Ledger Excel download", to_excel({"Ledger": led}),
                               file_name=f"Ledger_{r['name'].replace(' ', '_')}.xlsx")
        if r["mobile"] and r["balance"] > 0:
            msg = (f"Namaste {r['name']} ji, {r['property_name']} ka rent baki {inr(r['balance'])} hai. "
                   f"Kripya jald jama karein. Dhanyavad.")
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
                        run("DELETE FROM tenants WHERE id=:i", {"i": int(t["id"])})
                        st.success("Delete ho gaya")
                        st.rerun()

# ------------------------------------------------------------------
# REPORTS
# ------------------------------------------------------------------
elif page == "📑 Reports & Export":
    hero("📑 Reports & Export", "Collection report aur Excel download")
    sec("📅 Date wise collection report")
    c1, c2 = st.columns(2)
    d1 = c1.date_input("From", value=date.today().replace(day=1), format="DD/MM/YYYY")
    d2 = c2.date_input("To", value=date.today(), format="DD/MM/YYYY")
    col = q("""SELECT pm.pay_date AS "Date", p.name AS "Property", p.ptype AS "Type", t.name AS "Tenant",
               t.mobile AS "Mobile", pm.amount AS "Amount", pm.mode AS "Mode", pm.for_month AS "For Month", pm.note AS "Note"
               FROM payments pm JOIN tenants t ON t.id=pm.tenant_id LEFT JOIN properties p ON p.id=t.property_id
               WHERE pm.pay_date BETWEEN :a AND :b ORDER BY pm.pay_date""", {"a": d1.isoformat(), "b": d2.isoformat()})
    st.metric("Total collection", inr(col["Amount"].sum() if not col.empty else 0))
    if not col.empty:
        st.dataframe(col, width="stretch", hide_index=True,
                     column_config={"Amount": st.column_config.NumberColumn(format="₹%.0f")})
        st.markdown("**Mode wise**")
        st.dataframe(col.groupby("Mode")["Amount"].sum().reset_index(), hide_index=True,
                     column_config={"Amount": st.column_config.NumberColumn(format="₹%.0f")})

    st.markdown("---")
    sec("⬇️ Poora data Excel mein")
    if summ.empty:
        st.write("Export ke liye data nahi hai.")
    else:
        tw = summ[list(DISPLAY_COLS.keys())].rename(columns=DISPLAY_COLS)
        pw = summ.groupby(["property_name", "ptype", "address"], dropna=False).agg(
            Tenants=("id", "count"), Total_Rent_Due=("rent_due", "sum"),
            Received=("received", "sum"), Balance=("balance", "sum")).reset_index().rename(
            columns={"property_name": "Property", "ptype": "Type", "address": "Address"})
        allp = q("""SELECT pm.pay_date AS "Date", p.name AS "Property", t.name AS "Tenant", pm.amount AS "Amount",
                    pm.mode AS "Mode", pm.for_month AS "For Month", pm.note AS "Note"
                    FROM payments pm JOIN tenants t ON t.id=pm.tenant_id LEFT JOIN properties p ON p.id=t.property_id
                    ORDER BY pm.pay_date""")
        st.download_button("⬇️ Download Full Report (Excel)",
                           to_excel({"Tenant Wise": tw, "Property Wise": pw, "All Payments": allp,
                                     "Properties": props.drop(columns=["id", "created_at"], errors="ignore")}),
                           file_name=f"Rent_Report_{date.today().isoformat()}.xlsx", type="primary")

st.markdown('<div class="footer">© SN Softech Solutions · Smart Software Solutions for Growing Businesses · 📞 9993199719</div>',
            unsafe_allow_html=True)

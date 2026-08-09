import streamlit as st
import pandas as pd
import plotly.express as px
from datetime import datetime
from airtable_crm import (
    get_airtable_record_count,
    sync_follow_up_records,
    sync_leads_to_airtable,
    verify_airtable_connection,
)
from scraper import ScraperError, autonomous_market_deep_scrape, send_email_report
from advanced_engine import discover_cities, run_advanced_lead_generation
from follow_up import (
    cancel_replied_follow_ups,
    load_follow_up_records,
    mark_lead_replied,
    refresh_due_follow_ups,
    register_first_email_sent,
    save_follow_up_records,
    send_approved_follow_up,
)
from gsheet import save_advanced_leads_to_google_sheet, save_to_google_sheet
from outreach import prepare_outreach_for_leads, save_outreach_results, send_approved_outreach
from website_audit import audit_leads, generate_pdf_report

# Page Configuration
st.set_page_config(
    page_title="TECH ABC DIGITAL AGENCY Lead Intelligence",
    page_icon="⚡",
    layout="wide"
)

# Theme State
if "theme_mode" not in st.session_state:
    st.session_state.theme_mode = "Dark"

theme_mode = st.session_state.theme_mode
is_dark = theme_mode == "Dark"
palette = {
    "bg": "#0F172A" if is_dark else "#F4F7FB",
    "surface": "#111827" if is_dark else "#FFFFFF",
    "surface_2": "#172033" if is_dark else "#F8FAFC",
    "sidebar": "#0B1220" if is_dark else "#FFFFFF",
    "border": "#243244" if is_dark else "#E2E8F0",
    "text": "#E5E7EB" if is_dark else "#111827",
    "muted": "#94A3B8" if is_dark else "#64748B",
    "accent": "#14B8A6",
    "accent_2": "#2563EB",
    "success": "#22C55E",
    "warning": "#F59E0B",
    "danger": "#EF4444",
    "chart_bg": "#111827" if is_dark else "#FFFFFF",
}

# Custom TECH ABC DIGITAL AGENCY SaaS Theme & FontAwesome Integration
st.markdown(
    f"""
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.2/css/all.min.css">
    <style>
    :root {{
        --nx-bg: {palette["bg"]};
        --nx-surface: {palette["surface"]};
        --nx-surface-2: {palette["surface_2"]};
        --nx-sidebar: {palette["sidebar"]};
        --nx-border: {palette["border"]};
        --nx-text: {palette["text"]};
        --nx-muted: {palette["muted"]};
        --nx-accent: {palette["accent"]};
        --nx-accent-2: {palette["accent_2"]};
        --nx-success: {palette["success"]};
        --nx-warning: {palette["warning"]};
        --nx-danger: {palette["danger"]};
    }}
    .stApp {{ background: var(--nx-bg); color: var(--nx-text); }}
    .block-container {{ padding-top: 1.4rem; padding-bottom: 2.4rem; max-width: 1480px; }}
    [data-testid="stSidebar"] {{ background: var(--nx-sidebar); border-right: 1px solid var(--nx-border); }}
    [data-testid="stSidebar"] * {{ color: var(--nx-text); }}
    [data-testid="stMetric"] {{
        background: var(--nx-surface);
        border: 1px solid var(--nx-border);
        border-radius: 8px;
        padding: 14px 16px;
        box-shadow: 0 16px 35px rgba(15, 23, 42, 0.08);
    }}
    [data-testid="stMetricLabel"] p {{ color: var(--nx-muted); font-weight: 700; }}
    [data-testid="stMetricValue"] {{ color: var(--nx-text); }}
    div[data-testid="stDataFrame"] {{
        border: 1px solid var(--nx-border);
        border-radius: 8px;
        overflow: hidden;
        box-shadow: 0 16px 36px rgba(15, 23, 42, 0.08);
    }}
    div.stButton > button, div.stDownloadButton > button {{
        border-radius: 7px;
        border: 1px solid var(--nx-border);
        font-weight: 700;
        min-height: 40px;
    }}
    div.stButton > button[kind="primary"] {{
        background: linear-gradient(135deg, var(--nx-accent), var(--nx-accent-2));
        border: 0;
    }}
    [data-testid="stSidebar"] p.brand-title {{ display: none; }}
    .modern-brand {{ font-size: 21px; font-weight: 900; color: var(--nx-text); letter-spacing: 1.2px; margin: 8px 0 4px 0; }}
    .brand-title {{ font-size: 21px; font-weight: 900; color: var(--nx-text); letter-spacing: 1.2px; margin: 8px 0 4px 0; }}
    .brand-subtitle {{ color: var(--nx-muted); font-size: 12px; margin-bottom: 22px; }}
    .main-title {{ font-size: 28px; font-weight: 850; color: var(--nx-text); margin-bottom: 2px; letter-spacing: 0; }}
    .sub-title {{ color: var(--nx-muted); font-size: 14px; margin-bottom: 20px; }}
    .card-box {{
        background: var(--nx-surface);
        border: 1px solid var(--nx-border);
        padding: 18px;
        border-radius: 8px;
        box-shadow: 0 18px 38px rgba(15, 23, 42, 0.08);
    }}
    .pro-box {{
        background: linear-gradient(135deg, rgba(20, 184, 166, 0.12), rgba(37, 99, 235, 0.10));
        border: 1px solid rgba(20, 184, 166, 0.32);
        padding: 15px;
        border-radius: 8px;
        margin-top: 20px;
    }}
    .topbar {{
        background: var(--nx-surface);
        border: 1px solid var(--nx-border);
        border-radius: 8px;
        padding: 18px 20px;
        margin-bottom: 18px;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 18px;
        box-shadow: 0 18px 38px rgba(15, 23, 42, 0.08);
    }}
    .topbar-title {{ font-size: 22px; font-weight: 850; color: var(--nx-text); margin: 0; }}
    .topbar-meta {{ color: var(--nx-muted); font-size: 12px; margin-top: 4px; }}
    .topbar-actions {{ display: flex; gap: 8px; flex-wrap: wrap; justify-content: flex-end; }}
    .pill {{
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 6px 10px;
        border-radius: 999px;
        background: var(--nx-surface-2);
        border: 1px solid var(--nx-border);
        color: var(--nx-muted);
        font-size: 12px;
        font-weight: 700;
    }}
    .section-head {{ display: flex; align-items: center; justify-content: space-between; margin: 24px 0 10px 0; }}
    .section-title {{ color: var(--nx-text); font-size: 15px; font-weight: 850; letter-spacing: 0; }}
    .section-kicker {{ color: var(--nx-muted); font-size: 12px; }}
    .status-badge {{
        display: inline-block;
        padding: 4px 9px;
        border-radius: 999px;
        font-size: 11px;
        font-weight: 800;
        border: 1px solid var(--nx-border);
        background: var(--nx-surface-2);
        color: var(--nx-muted);
    }}
    .status-success {{ color: var(--nx-success); border-color: rgba(34, 197, 94, 0.35); }}
    .status-warning {{ color: var(--nx-warning); border-color: rgba(245, 158, 11, 0.35); }}
    .status-danger {{ color: var(--nx-danger); border-color: rgba(239, 68, 68, 0.35); }}
    .progress-track {{ height: 8px; border-radius: 999px; background: var(--nx-surface-2); border: 1px solid var(--nx-border); overflow: hidden; }}
    .progress-fill {{ height: 100%; background: linear-gradient(90deg, var(--nx-accent), var(--nx-accent-2)); border-radius: 999px; }}
    .platform-card {{
        background: var(--nx-surface);
        border: 1px solid var(--nx-border);
        padding: 18px;
        border-radius: 8px;
        text-align: center;
        transition: all 0.3s ease;
        margin-bottom: 15px;
        min-height: 148px;
        box-shadow: 0 16px 35px rgba(15, 23, 42, 0.08);
    }}
    .platform-card:hover {{ border-color: var(--nx-accent); transform: translateY(-2px); box-shadow: 0 18px 42px rgba(15, 23, 42, 0.14); }}
    .brand-icon {{
        font-size: 28px;
        margin-bottom: 10px;
        height: 35px;
        display: flex;
        align-items: center;
        justify-content: center;
    }}
    .glow-btn {{
        background: linear-gradient(135deg, var(--nx-accent), var(--nx-accent-2));
        color: white !important;
        padding: 6px 14px;
        font-size: 12px;
        font-weight: 700;
        border-radius: 7px;
        border: none;
        cursor: pointer;
        text-decoration: none;
        display: inline-block;
        margin-top: 10px;
    }}
    .glow-btn:hover {{ filter: brightness(1.06); }}
    @keyframes nxPulse {{
        0% {{ opacity: 0.55; transform: scale(0.96); }}
        50% {{ opacity: 1; transform: scale(1); }}
        100% {{ opacity: 0.55; transform: scale(0.96); }}
    }}
    .live-dot {{
        display: inline-block;
        width: 8px;
        height: 8px;
        border-radius: 50%;
        background: var(--nx-success);
        animation: nxPulse 1.4s ease-in-out infinite;
    }}
    @media (max-width: 760px) {{
        .topbar {{ align-items: flex-start; flex-direction: column; }}
        .main-title {{ font-size: 23px; }}
    }}
    </style>
    """,
    unsafe_allow_html=True
)

def section_header(title: str, detail: str = ""):
    st.markdown(
        f"""
        <div class="section-head">
            <div>
                <div class="section-title">{title}</div>
                <div class="section-kicker">{detail}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def searchable_dataframe(dataframe: pd.DataFrame, key: str, height: int = 320):
    query = st.text_input("Search table", placeholder="Search rows...", key=key, label_visibility="collapsed")
    view = dataframe.copy()
    if query.strip() and not view.empty:
        mask = view.astype(str).apply(lambda col: col.str.contains(query.strip(), case=False, na=False)).any(axis=1)
        view = view[mask]
    st.dataframe(view, use_container_width=True, height=height)


def _score_value(row: dict) -> str:
    return str(row.get("AI Score") or row.get("AI Lead Score") or "").strip()


def _score_reason(row: dict) -> str:
    return str(row.get("AI Score Reason") or row.get("Score Explanation") or "").strip()


def render_ai_score_card(row: dict):
    score_text = _score_value(row)
    reason = _score_reason(row)
    if not score_text and not reason:
        return
    try:
        score = max(0, min(100, int(float(score_text))))
    except ValueError:
        score = 0
    color = "#22C55E" if score >= 80 else "#F59E0B" if score >= 60 else "#EF4444"
    st.markdown(
        f"""
        <div class="card-box" style="margin: 10px 0;">
            <div style="display:flex; justify-content:space-between; align-items:center; gap:12px;">
                <span style="font-weight:850; color:var(--nx-text);">AI Score</span>
                <span style="font-size:22px; font-weight:900; color:{color};">{score} / 100</span>
            </div>
            <div class="progress-track" style="margin:8px 0 10px 0;">
                <div class="progress-fill" style="width:{score}%; background:{color};"></div>
            </div>
            <div style="color:var(--nx-muted); font-size:13px; line-height:1.45;">{reason}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

# Session State Initialization
if 'live_leads_df' not in st.session_state:
    st.session_state.live_leads_df = pd.DataFrame()

if 'active_platform_url' not in st.session_state:
    st.session_state.active_platform_url = ""

if 'outreach_drafts' not in st.session_state:
    st.session_state.outreach_drafts = []

if 'advanced_leads_df' not in st.session_state:
    st.session_state.advanced_leads_df = pd.DataFrame()

if 'follow_up_records' not in st.session_state:
    st.session_state.follow_up_records = []

if 'airtable_sync_status' not in st.session_state:
    st.session_state.airtable_sync_status = {
        "connected": False,
        "total_records": 0,
        "last_sync_time": "",
        "sync_errors": "",
        "created": 0,
        "updated": 0,
    }

if 'website_audits' not in st.session_state:
    st.session_state.website_audits = []

if 'website_audit_reports' not in st.session_state:
    st.session_state.website_audit_reports = []

# Platform URL mapping dictionary
platform_urls = {
    "Facebook": "https://www.facebook.com",
    "Instagram": "https://www.instagram.com",
    "LinkedIn": "https://www.linkedin.com",
    "TikTok": "https://www.tiktok.com",
    "X": "https://twitter.com",
    "YouTube": "https://www.youtube.com",
    "Google": "https://maps.google.com",
    "Multi": "https://www.google.com"
}

# ----------------- SIDEBAR WITH REAL BRANDED ICONS -----------------
with st.sidebar:
    st.markdown('<p class="modern-brand">TECH ABC</p><p class="brand-subtitle">Digital Agency Lead Intelligence</p>', unsafe_allow_html=True)
    st.session_state.theme_mode = st.radio(
        "Theme",
        ["Dark", "Light"],
        index=["Dark", "Light"].index(st.session_state.theme_mode),
        horizontal=True,
        label_visibility="collapsed",
    )
    st.markdown('<p class="brand-title">TECH ABC</p>', unsafe_allow_html=True)
    
    st.caption("SCRAPPING RESULTS")
    selected_platform = st.radio(
        "Platform Nav",
        [
            " Scrappings Results", 
            " Facebook", 
            " Instagram", 
            " LinkedIn", 
            " TikTok", 
            " X (Twitter)", 
            "▶ YouTube", 
            " Google", 
            " Job Titles", 
            " Multi Channel"
        ],
        label_visibility="collapsed"
    )
    
    st.markdown("<br>", unsafe_allow_html=True)
    st.caption("REAL ESTATE SCRAPER")
    st.selectbox("Property Filter", ["Homeowners (Beta)"], label_visibility="collapsed")
    
    st.caption("JOB MANAGER SEARCH")
    st.text_input("Filter Jobs", placeholder="Search roles...", label_visibility="collapsed")
    
    st.markdown("""
        <div class="pro-box">
            <span style="color: #FFFFFF; font-weight: 700; font-size: 13px;">Unlock More Power</span><br>
            <span style="color: #8A99AD; font-size: 11px; line-height: 1.3;">Get higher limits, faster processing, and exclusive features with Pro.</span>
        </div>
    """, unsafe_allow_html=True)

platform_labels = {
    " Scrappings Results": "Public web",
    " Facebook": "Facebook",
    " Instagram": "Instagram",
    " LinkedIn": "LinkedIn",
    " TikTok": "TikTok",
    " X (Twitter)": "X (Twitter)",
    "â–¶ YouTube": "YouTube",
    " Google": "Google",
    " Job Titles": "Job Titles",
    " Multi Channel": "Multi Channel",
}
platform_clean = platform_labels.get(selected_platform, selected_platform.strip())
if "scrapping" in platform_clean.lower():
    platform_clean = "Public web"
elif "youtube" in platform_clean.lower():
    platform_clean = "YouTube"

# ----------------- TOP NAVBAR & CONTROLS -----------------
current_leads_count = len(st.session_state.live_leads_df)
verified_contacts_count = 0
if not st.session_state.live_leads_df.empty and "Status" in st.session_state.live_leads_df.columns:
    verified_contacts_count = int((st.session_state.live_leads_df["Status"] == "Verified public contact").sum())
outreach_ready_count = sum(1 for draft in st.session_state.outreach_drafts if draft.get("status") == "Prepared")
sent_outreach_count = sum(1 for draft in st.session_state.outreach_drafts if draft.get("status") == "Sent")

st.markdown(
    f"""
    <div class="topbar">
        <div>
            <p class="topbar-title">TECH ABC DIGITAL AGENCY Dashboard</p>
            <div class="topbar-meta">CRM-style lead operations across scraping, outreach, reporting, and follow-up.</div>
        </div>
        <div class="topbar-actions">
            <span class="pill"><span class="live-dot"></span>Live workspace</span>
            <span class="pill"><i class="fa-solid fa-database"></i>{current_leads_count:,} leads</span>
            <span class="pill"><i class="fa-solid fa-envelope-circle-check"></i>{sent_outreach_count:,} sent</span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

top_c1, top_c2, top_c3, top_c4 = st.columns([2.2, 1.5, 1, 1])
with top_c1:
    search_query_input = st.text_input("Business or service", placeholder="e.g. Real estate agency", label_visibility="collapsed")
with top_c2:
    location_input = st.text_input("Location", placeholder="e.g. Dubai", label_visibility="collapsed")
with top_c3:
    trigger_scrape = st.button(" Start Live Scrape", use_container_width=True, type="primary")
with top_c4:
    df_export = st.session_state.live_leads_df
    csv_data = df_export.to_csv(index=False).encode('utf-8') if not df_export.empty else b""
    st.download_button(" Export CSV", data=csv_data, file_name="nxsurge_live_leads.csv", mime="text/csv", use_container_width=True)

email_col, send_col = st.columns([3, 1])
with email_col:
    report_recipient = st.text_input("Email report to", placeholder="you@example.com")
with send_col:
    st.write("")
    send_report = st.button("Send Gmail report", use_container_width=True)

if send_report:
    recipient = report_recipient.strip()
    if not recipient or "@" not in recipient:
        st.warning("Enter a valid recipient email address.")
    else:
        with st.spinner("Sending report through Gmail..."):
            sent, email_message = send_email_report(st.session_state.live_leads_df, recipient)
        if sent:
            st.success(email_message)
        else:
            st.error(email_message)

st.markdown('<p class="main-title">Your data, delivered!</p>', unsafe_allow_html=True)
st.markdown('<p class="sub-title">Instantly access and manage your extracted assets across all channels.</p>', unsafe_allow_html=True)

kpi_col_1, kpi_col_2, kpi_col_3, kpi_col_4 = st.columns(4)
kpi_col_1.metric("Total Leads", f"{current_leads_count:,}")
kpi_col_2.metric("Verified Contacts", f"{verified_contacts_count:,}")
kpi_col_3.metric("Outreach Ready", f"{outreach_ready_count:,}")
kpi_col_4.metric("Emails Sent", f"{sent_outreach_count:,}")

verification_rate = int((verified_contacts_count / current_leads_count) * 100) if current_leads_count else 0
st.markdown(
    f"""
    <div class="card-box" style="margin: 14px 0 10px 0;">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
            <span style="font-weight:800;">Lead Verification Progress</span>
            <span class="status-badge status-success">{verification_rate}% verified</span>
        </div>
        <div class="progress-track"><div class="progress-fill" style="width:{verification_rate}%;"></div></div>
    </div>
    """,
    unsafe_allow_html=True,
)

# Trigger scraping, embed target platform view & update dashboard state
if trigger_scrape and search_query_input:
    kw = search_query_input.strip()
    loc = location_input.strip()
    
    # Results are sourced from public business websites, not a logged-in social feed.
    st.session_state.active_platform_url = ""
    
    status_container = st.empty()
    with status_container.container():
        st.info(f"Searching public business websites for **{search_query_input} {location_input}** and checking only published contacts...")
    
    with st.spinner("Finding public business websites and checking published contacts..."):
        scrape_error = None
        try:
            fresh_data = autonomous_market_deep_scrape(platform_clean, kw, loc)
        except ScraperError as exc:
            fresh_data = []
            scrape_error = str(exc)
            status_container.error(str(exc))
        if fresh_data:
            with st.spinner("Preparing professional outreach emails and AI website scores from public pages..."):
                st.session_state.outreach_drafts = prepare_outreach_for_leads(fresh_data)
                outreach_saved, outreach_message = save_outreach_results(st.session_state.outreach_drafts)
            st.session_state.live_leads_df = pd.DataFrame(fresh_data)
            sheet_saved, sheet_message = save_to_google_sheet(fresh_data)
            verified = sum(item["Status"] == "Verified public contact" for item in fresh_data)
            message = f"Checked {len(fresh_data)} real public websites; {verified} have a published email or phone number."
            if sheet_saved:
                status_container.success(message + " Google Sheets sync completed.")
                airtable_saved, airtable_status = sync_leads_to_airtable(
                    fresh_data,
                    google_sheets_status=sheet_message,
                    gmail_status="Report pending",
                )
                st.session_state.airtable_sync_status = airtable_status
                if airtable_saved:
                    st.info(
                        f"Airtable sync completed: {airtable_status.get('created', 0)} created, "
                        f"{airtable_status.get('updated', 0)} updated."
                    )
                else:
                    st.warning(f"Airtable sync issue: {airtable_status.get('sync_errors', '')}")
                sent, email_message = send_email_report(fresh_data)
                if sent:
                    _, airtable_status = sync_leads_to_airtable(
                        fresh_data,
                        google_sheets_status=sheet_message,
                        gmail_status=email_message,
                    )
                    st.session_state.airtable_sync_status = airtable_status
                if sent:
                    st.success(email_message)
                else:
                    st.error(email_message)
                if outreach_saved:
                    st.info(outreach_message)
                else:
                    st.warning(outreach_message)
            else:
                status_container.warning(message + f" Google Sheets was not updated: {sheet_message}")
        elif scrape_error is None:
            status_container.warning("No public business websites matched this search. Try a more specific business type or location.")
elif trigger_scrape:
    st.warning("Enter a business or service before starting the scrape.")

# ----------------- LIVE EMBEDDED PLATFORM VIEW (IF ACTIVE) -----------------
if st.session_state.active_platform_url:
    st.markdown("<br>", unsafe_allow_html=True)
    st.markdown(f"""
        <div class="card-box" style="border-color: #10B981; margin-bottom: 20px;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px;">
                <span style="color: #10B981; font-weight: 700; font-size: 14px;"><i class='fa-solid fa-satellite-dish'></i> Live Target Extraction Window: {st.session_state.active_platform_url}</span>
                <span style="color: #8A99AD; font-size: 11px;">Active Live Stream</span>
            </div>
            <iframe src="{st.session_state.active_platform_url}" width="100%" height="350px" style="border: none; border-radius: 8px;"></iframe>
        </div>
    """, unsafe_allow_html=True)

# ----------------- REAL BRANDED ICONS HUB SECTION -----------------
st.markdown("<br>", unsafe_allow_html=True)
section_header("Channels Hub", "Quick access to acquisition channels and public lead sources.")

p_col1, p_col2, p_col3, p_col4 = st.columns(4)

platforms_info = [
    {"name": "Facebook", "icon": "<i class='fa-brands fa-facebook' style='color: #1877F2;'></i>", "desc": "Meta Graph Nodes", "url": "https://www.facebook.com"},
    {"name": "Instagram", "icon": "<i class='fa-brands fa-instagram' style='color: #E4405F;'></i>", "desc": "Visual Media Feed", "url": "https://www.instagram.com"},
    {"name": "LinkedIn", "icon": "<i class='fa-brands fa-linkedin' style='color: #0A66C2;'></i>", "desc": "B2B Professional Leads", "url": "https://www.linkedin.com"},
    {"name": "TikTok", "icon": "<i class='fa-brands fa-tiktok' style='color: #EE1D52;'></i>", "desc": "Short-Form Creator Graph", "url": "https://www.tiktok.com"},
    {"name": "X (Twitter)", "icon": "<i class='fa-brands fa-x-twitter' style='color: #FFFFFF;'></i>", "desc": "Real-time Feed Stream", "url": "https://twitter.com"},
    {"name": "YouTube", "icon": "<i class='fa-brands fa-youtube' style='color: #FF0000;'></i>", "desc": "Video Channel Extractor", "url": "https://www.youtube.com"},
    {"name": "Google Maps", "icon": "<i class='fa-solid fa-map-location-dot' style='color: #4285F4;'></i>", "desc": "Geo Local Business Hub", "url": "https://maps.google.com"},
    {"name": "Multi Channel", "icon": "<i class='fa-solid fa-network-wired' style='color: #10B981;'></i>", "desc": "Aggregated Data Node", "url": "https://www.google.com"}
]

cols = [p_col1, p_col2, p_col3, p_col4]

for i, p in enumerate(platforms_info):
    with cols[i % 4]:
        st.markdown(f"""
            <div class="platform-card">
                <div class="brand-icon">{p['icon']}</div>
                <div style="font-weight: 800; color: var(--nx-text); font-size: 15px;">{p['name']}</div>
                <div style="color: var(--nx-muted); font-size: 11px; margin-bottom: 10px;">{p['desc']}</div>
                <a href="{p['url']}" target="_blank" class="glow-btn"> Open Platform</a>
            </div>
        """, unsafe_allow_html=True)

st.markdown("<br>", unsafe_allow_html=True)

# ----------------- METRICS & CHARTS ROW -----------------
col_m1, col_m2 = st.columns([1, 1.5])

with col_m1:
    current_leads_count = len(st.session_state.live_leads_df)
    
    st.markdown(f"""
        <div class="card-box" style="margin-bottom: 15px;">
            <div style="display: flex; justify-content: space-between; align-items: center;">
                <span style="color: var(--nx-muted); font-size: 13px;">Total Scraped</span>
                <span class="status-badge status-success">Live Sync</span>
            </div>
            <h2 style="color: var(--nx-text); margin: 6px 0 4px 0; font-size: 26px;">{current_leads_count:,}</h2>
            <span style="color: var(--nx-muted); font-size: 11px;">Results from the current verified scrape</span>
        </div>
    """, unsafe_allow_html=True)
    
    st.markdown("""
        <div class="card-box">
            <span style="color: var(--nx-muted); font-size: 13px;">Available Credits</span>
            <h2 style="color: var(--nx-text); margin: 6px 0 4px 0; font-size: 26px;">1,998,674</h2>
            <span style="color: var(--nx-muted); font-size: 11px;">Unlimited enterprise node access</span>
        </div>
    """, unsafe_allow_html=True)

with col_m2:
    st.markdown('<div class="card-box" style="padding: 12px 15px 8px 15px;">', unsafe_allow_html=True)
    st.caption("Real-Time Extraction Activity")
    
    df_chart = st.session_state.live_leads_df.copy()
    if not df_chart.empty:
        df_chart['IndexStep'] = range(1, len(df_chart) + 1)
        fig = px.area(
            df_chart, x='IndexStep', y='IndexStep', markers=True,
            color_discrete_sequence=['#10B981']
        )
        fig.update_layout(
            paper_bgcolor=palette["chart_bg"], plot_bgcolor=palette["chart_bg"],
            font=dict(color=palette["text"]), height=190,
            margin=dict(l=10, r=10, t=5, b=10),
            xaxis_title="Streamed Nodes", yaxis_title="Count"
        )
        st.plotly_chart(fig, use_container_width=True, config={'displayModeBar': False})
    else:
        zero_df = pd.DataFrame({'Step': [0], 'Val': [0]})
        fig_z = px.line(zero_df, x='Step', y='Val')
        fig_z.update_layout(
            paper_bgcolor=palette["chart_bg"], plot_bgcolor=palette["chart_bg"],
            font=dict(color=palette["text"]), height=190,
            margin=dict(l=10, r=10, t=5, b=10),
            xaxis_title="Awaiting Live Scrape...", yaxis_title=""
        )
        st.plotly_chart(fig_z, use_container_width=True, config={'displayModeBar': False})
    st.markdown('</div>', unsafe_allow_html=True)

st.markdown("<br>", unsafe_allow_html=True)

# ----------------- DATA TABLE QUEUE SECTION -----------------
section_header("Live Extraction Queue", "Search, scan, and export the current verified scrape.")

if not st.session_state.live_leads_df.empty:
    searchable_dataframe(st.session_state.live_leads_df, "live_leads_search", height=340)
    with st.expander("Lead AI Score details", expanded=False):
        for row in st.session_state.live_leads_df.to_dict("records"):
            st.write(f"**{row.get('Business Name', 'Unknown business')}**")
            render_ai_score_card(row)
else:
    st.info("Enter a business/service and location, then click **Start Live Scrape**. Only publicly traceable website data is shown—no demo leads or guessed contacts.")
st.markdown("<br>", unsafe_allow_html=True)
# ----------------- WEBSITE AUDIT SECTION -----------------
section_header("Website Audit", "Enterprise audit reports for scraped public websites.")

with st.expander("Website Audit", expanded=False):
    audit_source = st.radio(
        "Audit source",
        ["Live leads", "Advanced leads"],
        horizontal=True,
        label_visibility="collapsed",
        key="website_audit_source",
    )
    source_df = st.session_state.live_leads_df if audit_source == "Live leads" else st.session_state.advanced_leads_df
    if source_df.empty:
        st.info("Run a scrape first, then return here to generate website audits.")
    else:
        st.write(f"Ready to audit {len(source_df)} scraped website(s).")
        if st.button("Generate Website Audit", use_container_width=True):
            leads_to_audit = source_df.to_dict("records")
            with st.spinner("Auditing public websites and generating PDF reports..."):
                audits = audit_leads(leads_to_audit)
                report_paths = [generate_pdf_report(audit) for audit in audits]
                if audit_source == "Live leads":
                    st.session_state.live_leads_df = pd.DataFrame(leads_to_audit)
                    sheet_saved, sheet_message = save_to_google_sheet(leads_to_audit)
                else:
                    st.session_state.advanced_leads_df = pd.DataFrame(leads_to_audit)
                    sheet_saved, sheet_message = save_advanced_leads_to_google_sheet(leads_to_audit)
                airtable_saved, airtable_status = sync_leads_to_airtable(
                    leads_to_audit,
                    google_sheets_status=sheet_message,
                    gmail_status="Not started",
                )
                st.session_state.website_audits = audits
                st.session_state.website_audit_reports = report_paths
                st.session_state.airtable_sync_status = airtable_status
            if sheet_saved and airtable_saved:
                st.success("Website audits generated, saved, and synced.")
            elif sheet_saved:
                st.warning(f"Website audits saved to Google Sheets. Airtable sync issue: {airtable_status.get('sync_errors', '')}")
            else:
                st.warning(sheet_message)

    if st.session_state.website_audits:
        for index, audit in enumerate(st.session_state.website_audits):
            st.write(f"**{audit.get('Company', 'Unknown business')}**")
            st.metric("Audit Score", f"{audit.get('Audit Score', 0)} / 100")
            st.write("Strengths: " + ("; ".join(audit.get("Strengths", [])[:3]) or "None detected"))
            st.write("High Priority Fixes: " + ("; ".join(audit.get("High Priority Fixes", [])[:3]) or "None"))
            if index < len(st.session_state.website_audit_reports):
                report_path = st.session_state.website_audit_reports[index]
                try:
                    with open(report_path, "rb") as report_file:
                        st.download_button(
                            "Download PDF Report",
                            data=report_file.read(),
                            file_name=report_path.split("\\")[-1].split("/")[-1],
                            mime="application/pdf",
                            key=f"website_audit_pdf_{index}",
                        )
                except OSError:
                    st.caption("PDF report is not available on disk.")

st.markdown("<br>", unsafe_allow_html=True)
# ----------------- SEPARATE ADVANCED AI LEAD ENGINE -----------------
section_header("AI Lead Engine", "Advanced public business discovery with company research.")

with st.expander("Advanced public business discovery", expanded=False):
    adv_c1, adv_c2, adv_c3 = st.columns(3)
    with adv_c1:
        advanced_country = st.text_input("Country", placeholder="Pakistan", key="advanced_country")
    with adv_c2:
        advanced_state = st.text_input("State/Province", placeholder="Optional", key="advanced_state")
    with adv_c3:
        advanced_city = st.text_input("City", placeholder="Leave blank for intelligent city search", key="advanced_city")

    adv_c4, adv_c5, adv_c6 = st.columns([2, 2, 1])
    with adv_c4:
        advanced_category = st.text_input("Business Category", placeholder="Software House", key="advanced_category")
    with adv_c5:
        advanced_keyword = st.text_input("Keyword", placeholder="Optional extra keyword", key="advanced_keyword")
    with adv_c6:
        st.write("")
        run_advanced = st.button("Run Advanced Search", use_container_width=True)

    if run_advanced:
        try:
            cities = discover_cities(advanced_country, advanced_state, advanced_city)
            st.info("Searching real public websites across: " + ", ".join(cities[:18]))
            with st.spinner("Discovering websites, validating contacts, and generating company research..."):
                advanced_leads = run_advanced_lead_generation(
                    advanced_country,
                    advanced_state,
                    advanced_city,
                    advanced_category,
                    advanced_keyword,
                )
        except ScraperError as exc:
            advanced_leads = []
            st.error(str(exc))
        if advanced_leads:
            st.session_state.advanced_leads_df = pd.DataFrame(advanced_leads)
            saved, message = save_advanced_leads_to_google_sheet(advanced_leads)
            airtable_saved, airtable_status = sync_leads_to_airtable(
                advanced_leads,
                google_sheets_status=message,
                gmail_status="Not started",
            )
            st.session_state.airtable_sync_status = airtable_status
            if saved:
                st.success(message)
            else:
                st.warning(message)
            if airtable_saved:
                st.info(
                    f"Airtable sync completed: {airtable_status.get('created', 0)} created, "
                    f"{airtable_status.get('updated', 0)} updated."
                )
            else:
                st.warning(f"Airtable sync issue: {airtable_status.get('sync_errors', '')}")
        else:
            st.session_state.advanced_leads_df = pd.DataFrame()
            st.warning("No verified public business data found.")

    if not st.session_state.advanced_leads_df.empty:
        searchable_dataframe(st.session_state.advanced_leads_df, "advanced_leads_search", height=360)
        with st.expander("Advanced lead AI Score details", expanded=False):
            for row in st.session_state.advanced_leads_df.to_dict("records"):
                st.write(f"**{row.get('Business Name', 'Unknown business')}**")
                render_ai_score_card(row)
    else:
        st.info("Advanced search will show only verified public business data. No dummy records are created.")

st.markdown("<br>", unsafe_allow_html=True)
section_header("Outreach Preparation", "Review AI-prepared first emails before sending.")

if st.session_state.outreach_drafts:
    prepared_count = sum(1 for draft in st.session_state.outreach_drafts if draft.get("status") == "Prepared")
    sent_count = sum(1 for draft in st.session_state.outreach_drafts if draft.get("status") == "Sent")
    no_email_count = sum(1 for draft in st.session_state.outreach_drafts if draft.get("status") == "No public email found")
    st.write(f"Prepared: {prepared_count} | Sent: {sent_count} | No public email found: {no_email_count}")

    for index, draft in enumerate(st.session_state.outreach_drafts):
        company = draft.get("company_name") or "Unknown company"
        status = draft.get("status", "")
        with st.expander(f"{company} - {status}", expanded=status == "Prepared"):
            st.write(f"Website: {draft.get('website', '')}")
            st.write(f"Email: {draft.get('email') or 'No public email found'}")
            source_lead = next(
                (
                    row
                    for row in st.session_state.live_leads_df.to_dict("records")
                    if row.get("Website", "").rstrip("/") == draft.get("website", "").rstrip("/")
                    or row.get("Business Name", "") == company
                ),
                {},
            )
            render_ai_score_card(source_lead)
            if draft.get("subject"):
                st.text_input("Subject", value=draft.get("subject", ""), key=f"outreach_subject_{index}", disabled=True)
            if draft.get("body"):
                st.text_area("Email draft", value=draft.get("body", ""), height=220, key=f"outreach_body_{index}", disabled=True)
            if draft.get("learned"):
                st.write("Website details used:")
                for learned_item in draft.get("learned", []):
                    st.write(f"- {learned_item}")
            if draft.get("error_message"):
                st.error(draft.get("error_message"))
            st.write("Log: " + " -> ".join(draft.get("log", [])))
            if status == "Prepared":
                if st.button("Approve & Send", key=f"approve_outreach_{index}"):
                    with st.spinner(f"Sending approved outreach to {draft.get('email', '')}..."):
                        result = send_approved_outreach(draft)
                        st.session_state.outreach_drafts[index] = result
                        save_outreach_results([result])
                        if result.get("status") == "Sent":
                            follow_saved, follow_message = register_first_email_sent(result)
                            if not follow_saved:
                                st.warning(follow_message)
                            records, follow_error = load_follow_up_records()
                            if not follow_error:
                                st.session_state.follow_up_records = records
                                _, airtable_status = sync_follow_up_records(records)
                                st.session_state.airtable_sync_status = airtable_status
                    if result.get("status") == "Sent":
                        st.success(f"Sent to {result.get('email')}.")
                    else:
                        st.error(result.get("error_message", "Outreach send failed."))
                    st.rerun()
else:
    st.info("Run a live scrape to prepare outreach emails for businesses with public email addresses.")

st.markdown("<br>", unsafe_allow_html=True)
section_header("Airtable Sync", "CRM sync status for scraped leads, AI research, Gmail, and follow-ups.")

airtable_col_1, airtable_col_2, airtable_col_3, airtable_col_4, airtable_col_5 = st.columns([1, 1, 1, 1, 1])
airtable_status = st.session_state.airtable_sync_status

with airtable_col_1:
    st.metric("Airtable Connected", "Yes" if airtable_status.get("connected") else "No")
with airtable_col_2:
    st.metric("Total Airtable Records", airtable_status.get("total_records", 0))
with airtable_col_3:
    st.metric("Last Sync Time", airtable_status.get("last_sync_time") or "Not synced")
with airtable_col_4:
    st.write("")
    verify_airtable = st.button("Verify Airtable", use_container_width=True)
with airtable_col_5:
    st.write("")
    manual_airtable_sync = st.button("Manual Airtable Sync", use_container_width=True)

if verify_airtable:
    with st.spinner("Verifying Airtable connection..."):
        verified, verify_status = verify_airtable_connection()
        if verified:
            _, count_status = get_airtable_record_count()
            verify_status["total_records"] = count_status.get("total_records", verify_status.get("total_records", 0))
        st.session_state.airtable_sync_status = verify_status
    if verified:
        st.success("Airtable connection verified successfully.")
    else:
        st.error(st.session_state.airtable_sync_status.get("sync_errors", "Airtable verification failed."))

if manual_airtable_sync:
    with st.spinner("Syncing current real leads and follow-up statuses to Airtable..."):
        sync_messages = []
        latest_status = None
        verified, latest_status = verify_airtable_connection()
        if not verified:
            st.session_state.airtable_sync_status = latest_status
        elif not st.session_state.live_leads_df.empty:
            lead_rows = st.session_state.live_leads_df.to_dict("records")
            _, latest_status = sync_leads_to_airtable(lead_rows, google_sheets_status="Manual dashboard sync")
            sync_messages.append("live leads")
        if verified and not st.session_state.advanced_leads_df.empty:
            advanced_rows = st.session_state.advanced_leads_df.to_dict("records")
            _, latest_status = sync_leads_to_airtable(advanced_rows, google_sheets_status="Manual dashboard sync")
            sync_messages.append("advanced leads")
        if verified and st.session_state.follow_up_records:
            _, latest_status = sync_follow_up_records(st.session_state.follow_up_records)
            sync_messages.append("follow-ups")
        if verified and latest_status is None:
            _, latest_status = get_airtable_record_count()
        st.session_state.airtable_sync_status = latest_status
    if st.session_state.airtable_sync_status.get("sync_errors"):
        st.warning(f"Airtable sync issue: {st.session_state.airtable_sync_status.get('sync_errors')}")
    else:
        st.success("Airtable sync completed for " + (", ".join(sync_messages) if sync_messages else "record count check") + ".")

if airtable_status.get("sync_errors"):
    st.error(airtable_status.get("sync_errors"))
else:
    st.info("No Airtable sync errors reported.")

st.markdown("<br>", unsafe_allow_html=True)
section_header("Follow-up Manager", "Approve due follow-ups, monitor replies, and close completed leads.")

manager_c1, manager_c2, manager_c3 = st.columns([1, 1, 1])
with manager_c1:
    load_followups = st.button("Refresh Follow-ups", use_container_width=True)
with manager_c2:
    check_replies = st.button("Check Replies", use_container_width=True)
with manager_c3:
    st.write("")

if load_followups or check_replies or not st.session_state.follow_up_records:
    records, follow_error = load_follow_up_records()
    if follow_error:
        st.warning(follow_error)
    else:
        if check_replies:
            records = cancel_replied_follow_ups(records)
        records = refresh_due_follow_ups(records)
        saved, message = save_follow_up_records(records)
        st.session_state.follow_up_records = records
        if saved:
            _, airtable_status = sync_follow_up_records(records)
            st.session_state.airtable_sync_status = airtable_status
        if check_replies and saved:
            st.success("Reply check completed and follow-up statuses were updated.")
        elif load_followups and saved:
            st.info(message)
        elif not saved:
            st.warning(message)

follow_up_records = st.session_state.follow_up_records
pending_1 = [item for item in follow_up_records if item.get("follow_up_1_status") == "Pending Approval" and item.get("lead_status") == "Active"]
pending_2 = [item for item in follow_up_records if item.get("follow_up_2_status") == "Pending Approval" and item.get("lead_status") == "Active"]
sent_followups = [
    item for item in follow_up_records
    if item.get("follow_up_1_status") == "Sent" or item.get("follow_up_2_status") == "Sent"
]
replied_leads = [item for item in follow_up_records if item.get("lead_status") == "Replied"]
completed_leads = [item for item in follow_up_records if item.get("lead_status") == "Completed"]

fm1, fm2, fm3, fm4, fm5 = st.columns(5)
fm1.metric("Pending Follow-up #1", len(pending_1))
fm2.metric("Pending Follow-up #2", len(pending_2))
fm3.metric("Sent Follow-ups", len(sent_followups))
fm4.metric("Replied Leads", len(replied_leads))
fm5.metric("Completed Leads", len(completed_leads))

def _save_manager_records(records_to_save):
    saved, message = save_follow_up_records(records_to_save)
    if saved:
        st.session_state.follow_up_records = records_to_save
        _, airtable_status = sync_follow_up_records(records_to_save)
        st.session_state.airtable_sync_status = airtable_status
    return saved, message


if follow_up_records:
    tabs = st.tabs([
        "Pending Follow-up #1",
        "Pending Follow-up #2",
        "Sent Follow-ups",
        "Replied Leads",
        "Completed Leads",
    ])

    with tabs[0]:
        if pending_1:
            for record in pending_1:
                original_index = follow_up_records.index(record)
                with st.expander(f"{record.get('company_name', 'Unknown company')} - Follow-up #1", expanded=True):
                    st.write(f"Website: {record.get('website', '')}")
                    st.write(f"Email: {record.get('email', '')}")
                    edited_subject = st.text_input("Subject", value=record.get("follow_up_1_subject", ""), key=f"fu1_subject_{original_index}")
                    edited_body = st.text_area("Email draft", value=record.get("follow_up_1_body", ""), height=220, key=f"fu1_body_{original_index}")
                    send_col_1, reply_col_1 = st.columns(2)
                    with send_col_1:
                        if st.button("Approve & Send Follow-up #1", key=f"send_fu1_{original_index}"):
                            with st.spinner("Sending approved follow-up #1..."):
                                record["follow_up_1_subject"] = edited_subject
                                record["follow_up_1_body"] = edited_body
                                follow_up_records[original_index] = send_approved_follow_up(record, 1)
                                saved, message = _save_manager_records(follow_up_records)
                            if saved and follow_up_records[original_index].get("follow_up_1_status") == "Sent":
                                st.success("Follow-up #1 sent.")
                            else:
                                st.error(follow_up_records[original_index].get("error_message", message))
                            st.rerun()
                    with reply_col_1:
                        if st.button("Mark Replied", key=f"reply_fu1_{original_index}"):
                            follow_up_records[original_index] = mark_lead_replied(record)
                            _save_manager_records(follow_up_records)
                            st.rerun()
        else:
            st.info("No leads are ready for Follow-up #1 approval.")

    with tabs[1]:
        if pending_2:
            for record in pending_2:
                original_index = follow_up_records.index(record)
                with st.expander(f"{record.get('company_name', 'Unknown company')} - Follow-up #2", expanded=True):
                    st.write(f"Website: {record.get('website', '')}")
                    st.write(f"Email: {record.get('email', '')}")
                    edited_subject = st.text_input("Subject", value=record.get("follow_up_2_subject", ""), key=f"fu2_subject_{original_index}")
                    edited_body = st.text_area("Email draft", value=record.get("follow_up_2_body", ""), height=220, key=f"fu2_body_{original_index}")
                    send_col_2, reply_col_2 = st.columns(2)
                    with send_col_2:
                        if st.button("Approve & Send Follow-up #2", key=f"send_fu2_{original_index}"):
                            with st.spinner("Sending approved follow-up #2..."):
                                record["follow_up_2_subject"] = edited_subject
                                record["follow_up_2_body"] = edited_body
                                follow_up_records[original_index] = send_approved_follow_up(record, 2)
                                saved, message = _save_manager_records(follow_up_records)
                            if saved and follow_up_records[original_index].get("follow_up_2_status") == "Sent":
                                st.success("Follow-up #2 sent.")
                            else:
                                st.error(follow_up_records[original_index].get("error_message", message))
                            st.rerun()
                    with reply_col_2:
                        if st.button("Mark Replied", key=f"reply_fu2_{original_index}"):
                            follow_up_records[original_index] = mark_lead_replied(record)
                            _save_manager_records(follow_up_records)
                            st.rerun()
        else:
            st.info("No leads are ready for Follow-up #2 approval.")

    with tabs[2]:
        if sent_followups:
            searchable_dataframe(pd.DataFrame(sent_followups), "sent_followups_search", height=260)
        else:
            st.info("No follow-up emails have been sent yet.")

    with tabs[3]:
        if replied_leads:
            searchable_dataframe(pd.DataFrame(replied_leads), "replied_leads_search", height=260)
        else:
            st.info("No replied leads are marked yet.")

    with tabs[4]:
        if completed_leads:
            searchable_dataframe(pd.DataFrame(completed_leads), "completed_leads_search", height=260)
        else:
            st.info("No leads have completed the two-follow-up sequence yet.")
else:
    st.info("Send an approved first outreach email to start follow-up tracking.")

"""Glass-style Streamlit screen for the SME Energy Advisor.

Keep this file in the project root (next to the app/ and agent/ folders) and run:
    streamlit run glass_app.py

"Check a bill" calls the tariff engine directly, so it needs no API or database.
"Ask the advisor" needs the agent environment (.venv-agent) and AWS credentials.
"""
import os
import sys
from datetime import date
from pathlib import Path

# Project root first, so `app` means the app/ package and never dashboard/app.py
sys.path.insert(0, str(Path(__file__).resolve().parent))

import streamlit as st

from cloud_client import call_lambda, upload_and_wait
from app.forecasting.baseline import forecast_next_month
from app.recommendations.rules import generate_suggestions
from app.tariff_engine.calculator import calculate_bill
from app.tariff_engine.carbon import calculate_carbon_kg
from app.tariff_engine.loader import load_tariff_for_date

st.set_page_config(page_title="SME Energy Advisor", page_icon="⚡", layout="wide")

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:wght@500;700&family=Manrope:wght@400;500;600&display=swap');
:root{--glass:rgba(255,255,255,.12);--edge:rgba(255,255,255,.24);--ink:#eef4fb;--mute:#a9bdd3;--amber:#f2b36b;--mint:#7fe0c3;}
html,body,.stApp,.stApp *{font-family:'Manrope',sans-serif;}
.stApp{color:var(--ink);background:
 radial-gradient(60rem 40rem at 6% 4%,rgba(38,148,168,.55),transparent 60%),
 radial-gradient(50rem 38rem at 96% 10%,rgba(90,82,214,.45),transparent 62%),
 radial-gradient(55rem 40rem at 70% 108%,rgba(242,179,107,.30),transparent 60%),
 radial-gradient(34rem 26rem at 66% 30%,rgba(242,179,107,.26),transparent 65%),#06142a;
 background-attachment:fixed;}
header[data-testid="stHeader"]{background:transparent;}
.block-container{max-width:1150px;padding-top:2.5rem;}
h1,h2,h3{font-family:'Bricolage Grotesque',sans-serif!important;letter-spacing:-.025em;color:var(--ink);}
h1{font-size:3rem!important;font-weight:700;line-height:1.05;}
[data-testid="stCaptionContainer"],label,.stMarkdown p{color:var(--mute);}
div[data-testid="stVerticalBlockBorderWrapper"]{background:var(--glass);border:1px solid var(--edge);
 border-radius:22px;backdrop-filter:blur(20px) saturate(140%);-webkit-backdrop-filter:blur(20px) saturate(140%);
 box-shadow:0 18px 50px rgba(0,0,0,.28),inset 0 1px 0 rgba(255,255,255,.22);padding:.4rem .6rem;}
[data-testid="stMetric"]{background:var(--glass);border:1px solid var(--edge);border-radius:16px;padding:.8rem 1rem;
 backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);}
[data-testid="stMetricValue"]{color:var(--ink);font-family:'Bricolage Grotesque',sans-serif;font-size:1.7rem!important;}
[data-testid="stMetricValue"] div{overflow:visible!important;text-overflow:clip!important;white-space:normal!important;}
[data-testid="stMetricLabel"]{color:var(--mute);}
[data-testid="stMetricLabel"] div,[data-testid="stMetricLabel"] p{overflow:visible!important;text-overflow:clip!important;white-space:normal!important;}
div[data-baseweb="input"],div[data-baseweb="select"]>div,div[data-baseweb="base-input"]{background:rgba(255,255,255,.07)!important;
 border-color:var(--edge)!important;border-radius:12px!important;}
input,textarea{color:var(--ink)!important;}
.stTabs [data-baseweb="tab-list"]{gap:.4rem;border-bottom:1px solid var(--edge);}
.stTabs [data-baseweb="tab"]{color:var(--mute);border-radius:12px 12px 0 0;padding:.6rem 1.1rem;}
.stTabs [aria-selected="true"]{color:var(--ink);background:var(--glass);}
[data-testid="stChatMessage"]{background:var(--glass);border:1px solid var(--edge);border-radius:18px;
 backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);}
.big{font-family:'Bricolage Grotesque',sans-serif;font-size:4.2rem;font-weight:700;line-height:1;letter-spacing:-.03em;color:var(--mint);}
.big.warn{color:var(--amber);}
.verdict{font-size:1.1rem;color:var(--ink);margin:.4rem 0 .8rem;}
.tip{border-left:3px solid var(--amber);padding:.1rem 0 .1rem .8rem;margin:.7rem 0;color:var(--ink);}
.tip b{display:block;margin-bottom:.15rem;}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)

st.title("Is your electricity bill right?")
st.caption("Check a Sri Lankan business bill against the official tariff, see its carbon cost, and find ways to save.")

tab_check, tab_ask, tab_cloud, tab_upload = st.tabs(["Check a bill", "Ask the advisor", "Cloud data", "Upload bills"])

with tab_check:
    left, right = st.columns([1, 1.3], gap="large")

    with left, st.container(border=True):
        category = st.selectbox(
            "Business type",
            ["general_purpose", "industrial", "hotel"],
            format_func=lambda c: c.replace("_", " ").title(),
        )
        month = st.date_input("Billing month", value=date(2026, 6, 1))
        kwh = st.number_input("Units used (kWh)", min_value=0.0, value=190.0, step=1.0)
        charged = st.number_input("Amount charged (LKR)", min_value=0.0, value=9000.0, step=100.0)
        history_text = st.text_input("Earlier months in kWh, oldest first (optional)", placeholder="150, 170, 185")

    try:
        earlier = [float(x) for x in history_text.split(",") if x.strip()]
    except ValueError:
        earlier = []
        left.warning("Earlier months should be numbers separated by commas.")

    tariff = load_tariff_for_date(month)
    result = calculate_bill(category, kwh, tariff)
    diff = charged - result.total
    series = earlier + [kwh]

    with right:
        with st.container(border=True):
            st.markdown("Official bill for this usage")
            over = diff > 1
            st.markdown(f'<div class="big {"warn" if over else ""}">LKR {result.total:,.0f}</div>', unsafe_allow_html=True)
            if abs(diff) <= 1:
                verdict = "Your bill matches the tariff."
            elif over:
                verdict = f"You were charged LKR {diff:,.0f} more than the tariff says."
            else:
                verdict = f"You were charged LKR {-diff:,.0f} less than the tariff says."
            st.markdown(f'<div class="verdict">{verdict}</div>', unsafe_allow_html=True)

            c1, c2, c3 = st.columns(3)
            c1.metric("CO₂ this month", f"{calculate_carbon_kg(kwh):,.0f} kg")
            c2.metric("Rate band", "Higher" if result.band_used == "high" else "Lower")
            if len(series) >= 2:
                c3.metric("Next month", f"{forecast_next_month(series).predicted_kwh:,.0f} kWh")
            else:
                c3.metric("Next month (add history)", "–")

        with st.container(border=True):
            st.markdown("**Ways to save**")
            tips = generate_suggestions(
                kwh=kwh,
                category=category,
                tariff=tariff,
                recent_kwh=series if len(series) >= 3 else None,
                mismatch=result.total - charged,
                calculated_amount=result.total,
            )
            if not tips:
                st.markdown("No quick wins found for this month.")
            for t in tips:
                st.markdown(f'<div class="tip"><b>{t.title}</b>{t.detail}</div>', unsafe_allow_html=True)

with tab_ask:
    @st.cache_resource
    def load_agent():
        from agent.main import agent
        return agent

    if "chat" not in st.session_state:
        st.session_state.chat = []

    for role, text in st.session_state.chat:
        with st.chat_message(role):
            st.markdown(text)

    prompt = st.chat_input("Describe your bill, for example: 190 kWh in June 2026, charged 9,000 rupees")
    if prompt:
        st.session_state.chat.append(("user", prompt))
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            try:
                with st.spinner("Checking the tariff..."):
                    reply = str(load_agent()(prompt))
            except Exception as e:  # show the real reason instead of a blank screen
                reply = f"The advisor could not answer: {e}. Run this from .venv-agent and check your AWS sign-in."
            st.markdown(reply)
        st.session_state.chat.append(("assistant", reply))

with tab_cloud:
    BUSINESSES = {
        "sunrise-bakery": "Sunrise Bakery", "colombo-print-shop": "Colombo Print Shop",
        "galle-fashion-store": "Galle Fashion Store", "kandy-textiles": "Kandy Textile Works",
        "galle-auto-repair": "Galle Auto Repair", "lakeview-guesthouse": "Lakeview Guesthouse",
    }
    st.caption("Bills stored in DynamoDB (Sydney) and read through a signed AWS Lambda Function URL. "
               "The demo businesses use synthetic data.")
    col_url, col_biz = st.columns([1.4, 1], gap="large")
    cloud_url = col_url.text_input("Function URL", value=os.environ.get("SME_LAMBDA_URL", ""),
                                   placeholder="https://xxxxxxxx.lambda-url.ap-southeast-2.on.aws/")
    OTHER = "__other__"
    picked = col_biz.selectbox("Business", list(BUSINESSES) + [OTHER],
                               format_func=lambda k: "Another business..." if k == OTHER else BUSINESSES[k])
    slug = (col_biz.text_input("Business id", placeholder="demo-cafe (name in lowercase, with hyphens)")
            .strip().lower() if picked == OTHER else picked)

    if st.button("Load from AWS"):
        if not cloud_url.strip():
            st.warning("Paste your Function URL, or set SME_LAMBDA_URL before starting the app.")
        elif not slug:
            st.warning("Type the business id, for example demo-cafe.")
        else:
            try:
                with st.spinner("Calling AWS Lambda..."):
                    st.session_state["cloud"] = call_lambda(cloud_url.strip(), {"business": slug}) + (slug,)
            except Exception as exc:  # show the real reason instead of a blank screen
                st.session_state["cloud"] = None
                st.error(f"Could not reach AWS: {exc}")

    cloud = st.session_state.get("cloud")
    if cloud:
        status, data, ms, shown = cloud
        if status != 200:
            st.error(f"AWS answered {status}: {data.get('Message') or data.get('error') or data}")
        else:
            bills = data["bills"]
            with st.container(border=True):
                m1, m2, m3 = st.columns(3)
                m1.metric("Answered in", f"{ms:,.0f} ms")
                m2.metric("Forecast next month", f"{data.get('forecast_next_month_kwh', 0):,.0f} kWh")
                m3.metric("Possible overcharges", len(data["possible_overcharges"]))
                st.dataframe(
                    [{"Month": b["month"], "kWh": b["kwh"], "Our calc (LKR)": b["our_calc_lkr"],
                      "Charged (LKR)": b["charged_lkr"], "Difference (LKR)": b["difference_lkr"]} for b in bills],
                    width="stretch", hide_index=True,
                )
                st.line_chart({"kWh": [b["kwh"] for b in bills]})
            for b in bills:
                if (b["difference_lkr"] or 0) > 1:
                    st.markdown(f'<div class="tip"><b>{b["month"]}: charged LKR {b["difference_lkr"]:,.0f} more than the tariff</b>'
                                f'Our calculation was LKR {b["our_calc_lkr"]:,.0f}; the bill said LKR {b["charged_lkr"]:,.0f}.</div>',
                                unsafe_allow_html=True)
            st.caption(f"Data source: {bills[0].get('source', 'unknown')}")

with tab_upload:
    SAMPLE_CSV = (
        "business,category,month,kwh,charged_lkr,source\n"
        "Demo Cafe,general_purpose,2026-06,160,4820,synthetic\n"
        "Demo Cafe,general_purpose,2026-07,175,5225,synthetic\n"
        "Demo Cafe,general_purpose,2026-08,185,8260,synthetic\n"
    )
    st.caption("Send a CSV of bills to AWS. A Lambda function checks every row, calculates it against the tariff, "
               "and stores the good rows in DynamoDB. Mark invented test data as `synthetic` in the source column.")
    up_bucket = st.text_input("Uploads bucket", value=os.environ.get("SME_UPLOADS_BUCKET", ""),
                              placeholder="sme-advisor-uploads-...")
    st.download_button("Download a sample CSV", SAMPLE_CSV, file_name="sample_upload.csv", mime="text/csv")
    csv_file = st.file_uploader("Choose a CSV file", type=["csv"])

    if st.button("Send to AWS", disabled=csv_file is None):
        if not up_bucket.strip():
            st.warning("Enter the uploads bucket name, or set SME_UPLOADS_BUCKET before starting the app.")
        elif csv_file.size > 1_000_000:
            st.error("That file is over 1 MB, which is the limit.")
        else:
            try:
                with st.spinner("Uploading, then waiting for the report..."):
                    st.session_state["upload"] = upload_and_wait(up_bucket.strip(), csv_file.name, csv_file.getvalue())
            except Exception as exc:  # show the real reason instead of a blank screen
                st.session_state["upload"] = None
                st.error(f"Upload failed: {exc}")

    result = st.session_state.get("upload")
    if result:
        stored_name, report, waited = result
        if report is None:
            st.warning(f"No report after {waited:.0f} seconds. The file was uploaded as {stored_name}, so it may still be "
                       "processing, or the processor may have failed. Check its logs and the alarm email.")
        elif report.get("error"):
            st.error(f"The file could not be processed: {report['error']}")
        else:
            with st.container(border=True):
                u1, u2, u3, u4 = st.columns(4)
                u1.metric("Rows read", report["rows_read"])
                u2.metric("Stored", report["rows_written"])
                u3.metric("Rejected", len(report["rows_rejected"]))
                u4.metric("Report in", f"{waited:.1f} s")
                if report["rows_rejected"]:
                    st.markdown("**Rejected rows** (row 1 is the header)")
                    st.dataframe(report["rows_rejected"], width="stretch", hide_index=True)
                if report["not_calculated"]:
                    st.info(f"{len(report['not_calculated'])} row(s) were stored without a calculated amount "
                            "because no tariff is on file for that month.")
            st.caption("Open the Cloud data tab, choose Another business, and type the name in lowercase with hyphens.")
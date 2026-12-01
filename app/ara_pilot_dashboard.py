"""ARA pilot: per-user Supabase authentication and institution-scoped RPCs.

Deploy separately from the legacy demonstration dashboard.
Required Render environment: SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY.
Never configure a service_role/secret key here.
"""
import os
import hashlib
from decimal import Decimal, InvalidOperation
import uuid
from html import escape
import requests
import streamlit as st

st.set_page_config(page_title="ARA Institutional Pilot", page_icon="🛡️", layout="wide")
BASE = os.getenv("SUPABASE_URL", "").rstrip("/")
KEY = os.getenv("SUPABASE_PUBLISHABLE_KEY", "")
if not BASE.startswith("https://") or not KEY or not KEY.startswith("sb_publishable_"):
    st.error("Configure SUPABASE_URL and a Supabase publishable key in Render.")
    st.stop()

def call(method, path, token=None, payload=None, quiet=False):
    headers = {"apikey": KEY, "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        response = requests.request(method, BASE + path, headers=headers,
                                    json=payload, timeout=20)
        if response.status_code in (400, 401, 403) and path.startswith("/auth/v1/token"):
            if not quiet:
                st.error("Supabase rejected the sign-in. Check your credentials or use account recovery.")
            return None
        if response.status_code in (401, 403):
            if not quiet:
                st.error("Access denied. Your account may lack the required institution permission or your session may have expired.")
            return None
        if not response.ok and path.startswith("/rest/v1/rpc/"):
            try:
                detail = response.json()
                message = str(detail.get("message", "")) if isinstance(detail, dict) else ""
            except ValueError:
                message = ""
            safe_messages = {
                "Decision reason required": "A written decision reason is required.",
                "Current independently accepted evidence required": "Completion requires current independently accepted evidence.",
                "Already completed; reopen first": "This assignment is already completed. Reopen it before another completion.",
                "Completed assignment required": "Only an assignment with a prior completion decision can be reopened.",
                "Eligibility recheck required": "This obligation is not currently eligible for completion.",
                "Independent reviewer role required": "An independent reviewer role is required.",
                "Institution role required": "Your institution role does not permit this action.",
                "Unauthorized institution": "Your account is not authorized for this institution.",
                "Evidence already has a review decision; submit new evidence for reconsideration": "This evidence has already been reviewed. Submit new evidence for reconsideration.",
            }
            if not quiet:
                st.error(safe_messages.get(message, "The database rejected this action. No successful decision was returned."))
            return None
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        if not quiet:
            st.error("Request failed: " + type(exc).__name__)
        return None


def render_signed_savings_summary(entity_id, token):
    """Display reviewed financial results without implying actual verified savings or payable fees."""
    records = call("POST", "/rest/v1/rpc/ara_savings_financial_summary",
                   token, {"p_entity": int(entity_id)})
    if not isinstance(records, list):
        st.warning("Financial summary unavailable. No savings values are assumed.")
        return
    if not records:
        st.info("No financial measurement periods recorded for this institution.")
        return

    def fmt(value, suffix="", prefix=""):
        if value is None:
            return "Not available"
        try:
            amount = Decimal(str(value))
            if not amount.is_finite():
                return "Not available"
            return ("-" if amount < 0 else "") + prefix + f"{abs(amount):,.2f}" + suffix
        except (InvalidOperation, ValueError, TypeError):
            return "Not available"

    status_labels = {
        "awaiting_baseline_acceptance": "Awaiting baseline acceptance",
        "awaiting_measurement": "Awaiting measurement",
        "awaiting_independent_review": "Awaiting independent review",
        "rejected": "Measurement rejected",
        "review_accepted_reference_only": "Review accepted — references only",
    }
    st.caption("Amounts are USD, per measurement period. Supporting documents are not independently authenticated. Fees are simulated, not payable.")
    for record in records:
        if not isinstance(record, dict):
            continue
        status = record.get("measurement_status")
        with st.container(border=True):
            st.write("Measurement period: " + str(record.get("period_start", "")) +
                     " to " + str(record.get("period_end", "")))
            st.caption(status_labels.get(status, "Unknown measurement status"))
            if status != "review_accepted_reference_only":
                st.info("Financial results withheld until independent review accepts the measurement.")
                continue
            st.metric("Net cash savings before fee", fmt(record.get("signed_net_cash_savings"), prefix="$"))
            st.metric("Customer cash savings after simulated fee", fmt(record.get("signed_customer_cash_savings_after_fee"), prefix="$"))
            st.metric("Simulated performance fee", fmt(record.get("simulated_performance_fee"), prefix="$"))
            st.metric("Net savings percentage", fmt(record.get("net_savings_percent"), suffix="%"))
            st.metric("Recovered employee hours (not cash)", fmt(record.get("recovered_hours")))
            st.caption("Reference review is not proof of source-document authenticity or production fee authorization.")

st.markdown("""<style>
.stApp {background:#f5f7fb;color:#172b4d}
[data-testid="stHeader"] {background:#f5f7fb}
.block-container {max-width:1080px;padding-top:2rem}
h1,h2,h3 {color:#142b4e!important;letter-spacing:-.02em}
div[data-testid="stVerticalBlockBorderWrapper"] {background:#fff;border-radius:14px}
.stButton button[kind="primary"] {background:#164b85;color:#fff}
</style>""", unsafe_allow_html=True)
st.title("JH III | ARA Compliance")
st.caption("V1.0 controlled-pilot release candidate · Fictional institutional data only · Human decisions required · Not a compliance certification")

def clear_session():
    # Clear all widget and application state, including unsubmitted form text.
    for k in list(st.session_state.keys()):
        del st.session_state[k]

if st.sidebar.button("Sign out"):
    logout_token = st.session_state.get("ara_token")
    revoked = False
    if logout_token:
        try:
            response = requests.post(BASE + "/auth/v1/logout?scope=local",
                                     headers={"apikey": KEY, "Authorization": "Bearer " + logout_token},
                                     timeout=10, allow_redirects=False)
            revoked = response.status_code in (200, 204)
        except requests.RequestException:
            pass
    clear_session()
    st.session_state["ara_logout_notice"] = ("Signed out of this session." if revoked or not logout_token
        else "Local session cleared. Server sign-out could not be confirmed.")
    st.rerun()

if st.session_state.get("ara_logout_notice"):
    st.info(st.session_state.pop("ara_logout_notice"))

if not st.session_state.get("ara_token"):
    with st.form("login"):
        email = st.text_input("Account email")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in")
    if submitted:
        result = call("POST", "/auth/v1/token?grant_type=password",
                      payload={"email": email.strip().lower(), "password": password}, quiet=True)
        if isinstance(result, dict) and result.get("access_token"):
            st.session_state.ara_token = result["access_token"]
            st.session_state.ara_refresh = result.get("refresh_token")
            st.rerun()
        else:
            st.error("Supabase rejected this sign-in. Check the exact account email and password. If needed, use password recovery. Do not share passwords here.")
    st.stop()

token = st.session_state.ara_token
access = call("POST", "/rest/v1/rpc/ara_my_access", token, {})
if access is None and st.session_state.get("ara_refresh"):
    refreshed = call("POST", "/auth/v1/token?grant_type=refresh_token",
                     payload={"refresh_token": st.session_state.ara_refresh})
    if isinstance(refreshed, dict) and refreshed.get("access_token"):
        st.session_state.ara_token = refreshed["access_token"]
        st.session_state.ara_refresh = refreshed.get("refresh_token")
        token = st.session_state.ara_token
        access = call("POST", "/rest/v1/rpc/ara_my_access", token, {})
if access is None:
    clear_session()
    st.session_state["ara_logout_notice"] = "Session unavailable. Local session data cleared; sign in again."
    st.rerun()
# Clear sensitive cached downloads whenever the authenticated identity changes.
if st.session_state.get("ara_document_session_token") != token:
    st.session_state.pop("ara_verified_download", None)
    st.session_state.pop("ara_documents", None)
    st.session_state.pop("ara_document_scope", None)
    st.session_state["ara_document_session_token"] = token
st.caption("Secure institutional workspace")
st.subheader("Workspace overview")
memberships = access.get("memberships", []) if isinstance(access, dict) else []
entities = [int(m["entity_id"]) for m in memberships if isinstance(m, dict) and m.get("entity_id")]
# Discard prepared document bytes and listings if current permissions change.
permission_fingerprint = repr(sorted(
    (int(m["entity_id"]), tuple(sorted(m.get("roles", []))))
    for m in memberships if isinstance(m, dict) and m.get("entity_id")
))
if st.session_state.get("ara_permission_fingerprint") != permission_fingerprint:
    for cache_key in list(st.session_state.keys()):
        if cache_key.startswith("ara_") and cache_key not in ("ara_token", "ara_refresh", "ara_document_session_token"):
            st.session_state.pop(cache_key, None)
    st.session_state["ara_permission_fingerprint"] = permission_fingerprint
col_a, col_b, col_c = st.columns(3)
col_a.metric("Authorized institutions", len(entities))
col_b.metric("Account type", "Platform admin" if access.get("platform_admin") else "Institutional")
col_c.metric("Review decisions", "Permission checked")
with st.expander("View my assigned roles"):
    for membership in memberships:
        st.write("Institution", membership.get("entity_id"), "—", ", ".join(membership.get("roles", [])) or "Member")

if access.get("platform_admin"):
    st.divider()
    st.subheader("ARA savings calculator — illustrative sales estimate")
    st.caption("Estimates are not verified cash savings, contractual terms or invoices. Enter non-sensitive aggregate figures only.")
    with st.form("ara_savings_estimator"):
        staff = st.number_input("Relevant employees", min_value=0, max_value=100000, value=8)
        hours = st.number_input("Relevant hours per employee per week", min_value=0.0, max_value=80.0, value=10.0)
        hourly = st.number_input("Fully loaded hourly cost (USD)", min_value=0.0, max_value=10000.0, value=75.0)
        weeks = st.number_input("Working weeks per year", min_value=1, max_value=52, value=48)
        reduction = st.slider("Estimated time reduction (%)", 0, 100, 40)
        cash = st.number_input("Separately estimated annual cash savings (USD)", min_value=0.0, max_value=100000000000.0, value=0.0)
        extra = st.number_input("Other annual implementation-related cash costs (USD)", min_value=0.0, max_value=100000000000.0, value=0.0)
        annual_subscription = st.number_input("Annual subscription (USD)", min_value=0.0, max_value=100000000000.0, value=36000.0)
        implementation = st.number_input("Implementation fee (USD)", min_value=0.0, max_value=100000000000.0, value=10000.0)
        rate = st.number_input("Proposed performance fee (%)", min_value=0.0, max_value=100.0, value=15.0)
        estimate = st.form_submit_button("Calculate illustrative savings")
    if estimate:
        recovered = staff * hours * weeks * reduction / 100
        productivity = recovered * hourly
        net = cash - extra - annual_subscription - implementation
        fee = max(net, 0) * rate / 100
        c1,c2 = st.columns(2)
        c1.metric("Estimated annual hours recovered", f"{recovered:,.0f}")
        c2.metric("Productivity capacity value (not cash)", f"${productivity:,.2f}")
        c1.metric("Estimated net cash benefit before performance fee", f"${net:,.2f}")
        c2.metric("Illustrative performance fee", f"${fee:,.2f}")
        st.metric("Customer net cash benefit after all modeled fees", f"${net-fee:,.2f}")
        st.caption("Do not add productivity capacity to cash savings. Avoid double counting; all actual fees require accepted evidence and contractual terms.")
    st.divider()
    st.subheader("Propose contractual savings baseline")
    st.caption("Use only fictional evaluation figures. Allocate subscription and implementation costs once to the measured period. Record the agreed comparable cost methodology and contract references.")
    if st.button("Load institutions for savings proposals"):
        st.session_state["ara_savings_institutions_loaded"] = True
    if st.session_state.get("ara_savings_institutions_loaded"):
        commercial_institutions = call("POST", "/rest/v1/rpc/ara_license_admin_overview", token, {})
        if isinstance(commercial_institutions, list) and commercial_institutions:
            savings_labels = {int(x["entity_id"]):str(x["name"]) for x in commercial_institutions}
            savings_entity = st.selectbox("Institution for savings agreement", list(savings_labels), format_func=lambda x: f"{x} — {savings_labels[x]}")
            with st.form("ara_propose_baseline"):
                start = st.date_input("Measurement period begins")
                end = st.date_input("Measurement period ends")
                base_cash = st.number_input("Agreed comparable baseline cash cost (USD)", min_value=0.0, max_value=100000000000.0)
                sub_cost = st.number_input("Allocated subscription cost (USD)", min_value=0.0, max_value=100000000000.0)
                impl_cost = st.number_input("Allocated implementation cost (USD)", min_value=0.0, max_value=100000000000.0)
                fee_pct = st.number_input("Contractual performance fee (%)", min_value=0.0, max_value=100.0, value=15.0)
                baseline_scope = st.text_area("Comparable period, workflows, normalization and cost scope", max_chars=2000)
                baseline_evidence = st.text_input("Baseline supporting evidence reference", max_chars=200)
                agreement = st.text_input("Signed agreement / methodology reference", max_chars=200)
                confirm_baseline = st.checkbox("I confirm the institution and proposed terms; no invoice is generated.")
                propose = st.form_submit_button("Record proposed baseline")
            if propose:
                if not confirm_baseline or len(baseline_scope.strip()) < 20 or len(baseline_evidence.strip()) < 3 or len(agreement.strip()) < 3 or end < start:
                    st.error("Confirm the proposal and supply valid terms, references and dates.")
                else:
                    bid = call("POST", "/rest/v1/rpc/ara_propose_savings_baseline", token,
                               {"p_entity":savings_entity,"p_start":start.isoformat(),"p_end":end.isoformat(),
                                "p_cash":round(base_cash,2),"p_subscription":round(sub_cost,2),"p_implementation":round(impl_cost,2),"p_rate":round(fee_pct,2),
                                "p_scope":baseline_scope.strip(),"p_evidence":baseline_evidence.strip(),"p_agreement":agreement.strip()})
                    if bid is not None:
                        st.success("Proposed baseline #" + str(bid) + " — awaiting institutional acceptance.")
            if st.button("Load signed financial summary", key="ara_admin_signed_savings"):
                render_signed_savings_summary(savings_entity, token)
            if st.button("Load institution savings register", key="ara_admin_savings_register"):
                records = call("POST", "/rest/v1/rpc/ara_savings_register", token, {"p_entity":savings_entity})
                if isinstance(records,list):
                    st.caption(str(len(records)) + " baseline(s)")
                    for rec in records:
                        with st.expander("Baseline #" + str(rec["baseline_id"]) + " — " + str(rec["baseline_status"])):
                            st.json(rec)
    st.divider()
    st.subheader("Billing and payment management — TEST ONLY")
    st.warning("Simulation only. Do not send these records as real invoices or enter actual bank settlement information. No payment processor is connected.")
    if st.button("Load institutions for test billing"):
        st.session_state["ara_billing_loaded"] = True
    if st.session_state.get("ara_billing_loaded"):
        billing_institutions = call("POST", "/rest/v1/rpc/ara_license_admin_overview", token, {})
        if isinstance(billing_institutions, list) and billing_institutions:
            billing_labels = {int(x["entity_id"]):str(x["name"]) for x in billing_institutions}
            billing_entity = st.selectbox("Billing institution", list(billing_labels), format_func=lambda x: f"{x} — {billing_labels[x]}")
            with st.form(f"ara_test_invoice_draft_{billing_entity}"):
                category = st.selectbox("Charge category", ["evaluation","implementation","subscription","performance"])
                charge = st.text_input("Unique contractual charge reference", max_chars=200)
                agreement_ref = st.text_input("Agreement reference (fictional)", max_chars=200)
                amount = st.number_input("Fixed charge (USD); ignored for performance invoices", min_value=0.0, max_value=100000000000.0, value=5000.0)
                savings_result = st.number_input("Accepted savings result ID (performance only)", min_value=1, step=1)
                due = st.date_input("Test invoice due date")
                confirm = st.checkbox("I confirm the selected institution, charge and simulation-only purpose.")
                draft = st.form_submit_button("Create test invoice draft")
            if draft:
                if not confirm or len(charge.strip()) < 3 or len(agreement_ref.strip()) < 3:
                    st.error("Confirmation and references required.")
                else:
                    draft_id = call("POST", "/rest/v1/rpc/ara_draft_invoice", token, {"p_entity":billing_entity,"p_category":category,"p_charge":charge.strip(),"p_agreement":agreement_ref.strip(),"p_amount":None if category=="performance" else round(amount,2),"p_result":int(savings_result) if category=="performance" else None,"p_due":due.isoformat()})
                    if draft_id is not None:
                        st.session_state["ara_billing_notice"] = "Test invoice draft #" + str(draft_id) + " recorded."
                        st.rerun()
            if st.session_state.get("ara_billing_notice"):
                st.success(st.session_state.pop("ara_billing_notice"))
            invoices = call("POST", "/rest/v1/rpc/ara_invoice_register", token, {"p_entity":billing_entity})
            if isinstance(invoices,list):
                st.caption(f"{len(invoices)} test invoice record(s); latest 100 only.")
                issued = [x for x in invoices if x["status"] not in ("draft","voided")]
                m1,m2,m3 = st.columns(3)
                m1.metric("Simulated issued amount (shown records)", f"${sum(float(x['amount']) for x in issued):,.2f}")
                m2.metric("Simulated receipts (shown records)", f"${sum(float(x['recorded_test_receipts']) for x in issued):,.2f}")
                m3.metric("Simulated receivables (shown records)", f"${sum(float(x['outstanding_test_balance']) for x in issued):,.2f}")
                for inv in invoices:
                    iid=int(inv["invoice_id"])
                    status=inv["status"]
                    with st.expander(str(inv["invoice_number"]) + " — " + str(inv["category"]) + " — " + status):
                        st.json({k:v for k,v in inv.items() if k!="receipts"})
                        if status=="draft":
                            with st.form(f"ara_test_issue_{iid}"):
                                ref=st.text_input("Test issue authorization reference", max_chars=200)
                                confirmed=st.checkbox("I confirm internal simulated issuance only.")
                                issue=st.form_submit_button("Record simulated issue")
                            if issue and confirmed:
                                if call("POST","/rest/v1/rpc/ara_record_invoice_issue",token,{"p_invoice":iid,"p_reference":ref.strip()}) is not None:
                                    st.rerun()
                        if status in ("test_issued","test_partial"):
                            with st.form(f"ara_test_payment_{iid}"):
                                paid=st.number_input("Simulated receipt amount (USD)",min_value=0.0,max_value=100000000000.0)
                                ref=st.text_input("Unique fictional settlement reference",max_chars=200)
                                received=st.date_input("Simulated receipt date")
                                confirmed=st.checkbox("This is a simulated receipt, not verified funds.")
                                record=st.form_submit_button("Record simulated receipt")
                            if record and confirmed:
                                if call("POST","/rest/v1/rpc/ara_record_invoice_receipt",token,{"p_invoice":iid,"p_amount":round(paid,2),"p_reference":ref.strip(),"p_received":received.isoformat()}) is not None:
                                    st.rerun()
                        for receipt in inv.get("receipts",[]):
                            rid=int(receipt["receipt_id"])
                            st.json(receipt)
                            if not receipt.get("reversed"):
                                with st.form(f"ara_test_reverse_{rid}"):
                                    ref=st.text_input("Fictional reversal reference",max_chars=200)
                                    reason=st.text_area("Reversal justification",max_chars=2000)
                                    confirmed=st.checkbox("I confirm reversal of this simulated receipt.")
                                    reverse=st.form_submit_button("Reverse simulated receipt")
                                if reverse and confirmed:
                                    if call("POST","/rest/v1/rpc/ara_reverse_invoice_receipt",token,{"p_receipt":rid,"p_reference":ref.strip(),"p_reason":reason.strip()}) is not None:
                                        st.rerun()
                        if status!="voided" and float(inv["recorded_test_receipts"])==0:
                            with st.form(f"ara_test_void_{iid}"):
                                reason=st.text_area("Void justification",max_chars=2000)
                                confirmed=st.checkbox("I confirm voiding this test invoice.")
                                void=st.form_submit_button("Void test invoice")
                            if void and confirmed:
                                if call("POST","/rest/v1/rpc/ara_void_invoice",token,{"p_invoice":iid,"p_reason":reason.strip()}) is not None:
                                    st.rerun()
    st.divider()
    st.subheader("Subscription conversion and renewals — TEST ONLY")
    st.warning("Simulation only. Accepted test terms and simulated receipts never change real institutional access.")
    if st.button("Load institutions for subscription conversion"):
        st.session_state["ara_subscription_loaded"] = True
    if st.session_state.get("ara_subscription_loaded"):
        subscription_entities = call("POST", "/rest/v1/rpc/ara_license_admin_overview", token, {})
        if isinstance(subscription_entities, list) and subscription_entities:
            subscription_labels = {int(x["entity_id"]):str(x["name"]) for x in subscription_entities}
            subscription_entity = st.selectbox("Subscription institution", list(subscription_labels), format_func=lambda x: f"{x} — {subscription_labels[x]}")
            with st.form(f"ara_test_term_{subscription_entity}"):
                invoice = st.number_input("Test subscription invoice ID", min_value=1, step=1)
                prior = st.number_input("Previous subscription term ID (0 for first term)", min_value=0, step=1)
                starts = st.date_input("Subscription start date")
                ends = st.date_input("Subscription end date (exclusive)")
                grace = st.number_input("Read-only grace days", min_value=0, max_value=14, value=7)
                confirmed = st.checkbox("I confirm the institution and simulated subscription terms.")
                propose = st.form_submit_button("Propose test subscription")
            if propose:
                if not confirmed or ends <= starts:
                    st.error("Confirm terms and enter a valid date range.")
                elif call("POST", "/rest/v1/rpc/ara_propose_test_subscription", token, {"p_entity":subscription_entity,"p_invoice":int(invoice),"p_prior":int(prior) if prior else None,"p_start":starts.isoformat(),"p_end":ends.isoformat(),"p_grace":int(grace)}) is not None:
                    st.rerun()
            terms = call("POST", "/rest/v1/rpc/ara_test_subscription_register", token, {"p_entity":subscription_entity})
            if isinstance(terms,list):
                st.caption(f"{len(terms)} simulated terms. Actual access shown separately.")
                for term in terms:
                    tid = int(term["term_id"])
                    with st.expander(f"Test subscription #{tid} — {term['test_status']}"):
                        st.json(term)
                        if term["test_status"]=="awaiting_simulated_activation":
                            with st.form(f"ara_test_activation_{tid}"):
                                ref = st.text_input("Simulated activation authorization reference",max_chars=200)
                                confirm = st.checkbox("I confirm this is a simulation and not a production license.")
                                activate = st.form_submit_button("Activate simulated subscription")
                            if activate and confirm:
                                if call("POST","/rest/v1/rpc/ara_activate_test_subscription",token,{"p_term":tid,"p_reference":ref.strip()}) is not None:
                                    st.rerun()
    st.divider()
    st.subheader("Sales pipeline — prospect applications")
    st.caption("Private business inquiries. Verify organization and decision-maker before onboarding. A sales status does not create an institution, authorize a trial or confirm revenue.")
    if st.button("Load prospect applications"):
        st.session_state["ara_prospects_loaded"] = True
    if st.session_state.pop("ara_prospect_notice",None):
        st.success("Prospect register updated.")
    if st.session_state.get("ara_prospects_loaded"):
        prospects = call("POST","/rest/v1/rpc/ara_prospect_register",token,{"p_limit":200})
        if isinstance(prospects,list):
            st.caption("Latest 200 applications only. Counts reflect returned records, not lifetime totals.")
            p1,p2,p3 = st.columns(3)
            p1.metric("Applications",len(prospects))
            p2.metric("New",sum(x.get("status")=="new" for x in prospects))
            p3.metric("Trial invited",sum(x.get("status")=="trial_invited" for x in prospects))
            selected_industry = st.selectbox("Filter prospects by industry",["All","Banking","Manufacturing","Mining","Insurance","Healthcare","Energy"])
            selected_status = st.selectbox("Filter by sales status",["All","new","contacted","qualified","demo_scheduled","trial_invited","converted","declined","closed"])
            filtered = [x for x in prospects if (selected_industry=="All" or x.get("industry")==selected_industry) and (selected_status=="All" or x.get("status")==selected_status)]
            if not filtered:
                st.info("No matching applications.")
            for prospect in filtered:
                pid = str(prospect["id"])
                revision = int(prospect["revision"])
                with st.expander(str(prospect["organization"]) + " — " + str(prospect["industry"]) + " — " + str(prospect["status"])):
                    for field in ["contact_name","work_email","position","jurisdiction","request_type","goal","created_at","consent_version","status_reason","status_recorded_at"]:
                        st.text(field.replace("_"," ").title() + ": " + str(prospect.get(field) or "—"))
                    with st.form(f"ara_prospect_status_{pid}_{revision}"):
                        next_status=st.selectbox("Record sales status",["Select status","contacted","qualified","demo_scheduled","trial_invited","converted","declined","closed"])
                        reason=st.text_area("Reason / follow-up notes (no confidential records)",max_chars=1000)
                        update=st.form_submit_button("Save sales status")
                    if update:
                        if next_status=="Select status" or len(reason.strip())<10:
                            st.error("Select a status and enter a substantive reason.")
                        elif call("POST","/rest/v1/rpc/ara_record_prospect_status",token,{"p_id":pid,"p_revision":revision,"p_status":next_status,"p_reason":reason.strip()}) is not None:
                            st.session_state["ara_prospect_notice"]=True
                            st.rerun()
                    with st.form(f"ara_prospect_erase_{pid}"):
                        st.caption("Permanent removal of this prospect and status notes from the live register. Backups and independently created records may remain.")
                        erase_confirmation=st.text_input("Type ERASE to confirm this specific application")
                        erase=st.form_submit_button("Erase prospect record")
                    if erase:
                        if erase_confirmation!="ERASE":
                            st.error("Explicit confirmation required.")
                        elif call("POST","/rest/v1/rpc/ara_erase_prospect",token,{"p_id":pid,"p_confirm":True}) is True:
                            st.session_state["ara_prospect_notice"]=True
                            st.rerun()
        elif prospects is not None:
            st.error("Unexpected prospect register response.")
    st.divider()
    st.subheader("Institution onboarding — restricted evaluation")
    st.caption("Register a prospective US institution. Do not enter confidential records. Registration does not grant a license, user access or commercial approval.")
    with st.form("ara_onboarding_create"):
        legal_name = st.text_input("Legal institution name", max_chars=150)
        sector = st.selectbox("Industry", ["BANKING", "MANUFACTURING", "MINING", "INSURANCE", "HEALTHCARE", "ENERGY"])
        activities = st.text_area("Business activities and scope", max_chars=2000)
        jurisdictions = st.multiselect("US operating states / DC", "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split())
        team = st.number_input("Compliance team size", min_value=0, max_value=100000, value=0)
        cost_known = st.checkbox("Annual compliance expenditure estimate available")
        annual_cost = st.number_input("Estimated annual compliance expenditure (USD)", min_value=0.0, max_value=100000000000.0, step=1000.0)
        regulators = st.text_area("Known regulators and jurisdiction notes", max_chars=2000)
        onboarding_ref = st.text_input("Commercial discovery / authorization reference", max_chars=200)
        confirmed = st.checkbox("I confirm this registration is authorized and contains no confidential records.")
        create = st.form_submit_button("Register institution — pending payment")
    if create:
        if not confirmed or len(legal_name.strip()) < 3 or len(activities.strip()) < 10 or not jurisdictions or len(onboarding_ref.strip()) < 3:
            st.error("Complete required details and confirm authorization.")
        else:
            new_id = call("POST", "/rest/v1/rpc/ara_create_onboarding", token,
                          {"p_name": legal_name.strip(), "p_industry": sector, "p_activities": activities.strip(),
                           "p_states": jurisdictions, "p_team": int(team), "p_cost": float(annual_cost) if cost_known else None,
                           "p_regulators": regulators.strip(), "p_reference": onboarding_ref.strip()})
            if new_id is not None:
                st.success("Institution registered: " + str(new_id) + ". Pending payment; no access granted.")
    if st.button("Load onboarding register"):
        profiles = call("POST", "/rest/v1/rpc/ara_onboarding_overview", token, {})
        if isinstance(profiles, list):
            st.caption(str(len(profiles)) + " onboarding profile(s)")
            for profile in profiles:
                with st.expander(str(profile["name"]) + " — " + str(profile["industry"])):
                    st.json(profile)
    st.divider()
    st.subheader("Industry modules — source catalog and draft controls")
    st.caption("Source catalog and review-required controls. Catalog sources are not connected to live ingestion. Industry-specific workflow validation and legal review are required before commercial use.")
    if st.button("Load industry modules", key="ara_load_industry_modules"):
        st.session_state["ara_industry_catalog_loaded"] = True
    if st.session_state.get("ara_industry_catalog_loaded"):
        modules = call("POST", "/rest/v1/rpc/ara_industry_catalog_overview", token, {})
        if isinstance(modules, list):
            st.metric("Industry modules", len(modules))
            for module in modules:
                with st.expander(str(module["name"]) + " — " + str(len(module.get("sources", []))) + " reference sources"):
                    st.write("Validation: " + str(module["validation_stage"]).replace("_", " "))
                    st.write("Commercial approval: " + ("Approved" if module.get("approved_for_commercial_use") else "Not approved"))
                    st.caption(str(module.get("scope_note", "")))
                    pipeline = module.get("pipeline", {})
                    st.caption("Agency-screened counts may overlap industries and do not establish legal applicability.")
                    p1, p2, p3 = st.columns(3)
                    p1.metric("Screened documents", pipeline.get("screened_documents", 0))
                    p2.metric("Extraction published", pipeline.get("published_documents", 0))
                    p3.metric("Pending review", pipeline.get("pending_candidates", 0))
                    st.caption("Queued documents: " + str(pipeline.get("queued_documents", 0)) + " | Verified candidates: " + str(pipeline.get("verified_candidates", 0)) + " | Total candidates: " + str(pipeline.get("total_candidates", 0)))
                    if module.get("external_evaluation_allowed"):
                        st.info("Controlled external evaluation permitted, subject to individual onboarding and trial authorization. Not production certification.")
                    else:
                        st.warning("Internal testing only. External evaluation blocked by database readiness gate.")
                    controls = module.get("control_templates", [])
                    st.write("Draft regulatory controls: " + str(len(controls)))
                    if controls:
                        st.warning("Review-required templates only. Not accepted obligations, automated legal determinations, or commercial approval.")
                    for control in controls:
                        st.markdown("**" + str(control["control_code"]) + " — " + str(control["title"]) + "**")
                        st.caption(str(control["citation"]) + " | Source checked: " + str(control["source_checked_on"]))
                        for key, label in [("applicability", "Applicability"), ("control_summary", "Control"), ("timing_note", "Timing"), ("suggested_owner", "Suggested owner"), ("evidence_expectation", "Expected evidence")]:
                            st.write(label + ": " + str(control[key]))
                        st.write(str(control["source_url"]))
                        st.divider()
                    for source in module.get("sources", []):
                        st.write(str(source["name"]))
                        st.caption(str(source["jurisdiction"]) + " | " + str(source["type"]).replace("_", " ") + " | Catalog monitoring: " + ("Active" if source.get("catalog_active") else "Inactive"))
                        st.write(str(source["url"]))
        elif modules is not None:
            st.error("Unexpected industry catalog response.")
    st.divider()
    st.subheader("Platform administration — 30-day free trials")
    st.caption("One free 30-day trial per eligible registered institution. Requires industry readiness, completed onboarding, a designated compliance officer and trial authorization. Fictional or non-sensitive test data only; no automatic billing or renewal.")
    if st.button("Load institution licenses"):
        st.session_state["ara_license_admin_loaded"] = True
    if st.session_state.pop("ara_license_admin_notice", None):
        st.success("License decision recorded. Current status refreshed below.")
    if st.session_state.get("ara_license_admin_loaded"):
        licenses = call("POST", "/rest/v1/rpc/ara_license_admin_overview", token, {})
        if isinstance(licenses, list):
            for lic in licenses:
                eid = int(lic["entity_id"])
                revision = int(lic["license_revision"])
                with st.container(border=True):
                    st.write("**" + str(lic["name"]) + "** — Institution " + str(eid))
                    st.write("License state: " + str(lic["state"]))
                    st.write("Access: " + str(lic["access_mode"]))
                    st.caption("Expires: " + str(lic.get("ends_at") or "Not activated / no fixed end") + " | Revision: " + str(revision))
                    st.caption("Authorized memberships: " + str(lic.get("active_members", 0)))
                    if lic.get("commercial_reference"):
                        st.write("Commercial authorization reference: " + str(lic["commercial_reference"]))
                    if lic.get("reason"):
                        st.caption(str(lic["reason"]))
                    with st.form(f"ara_license_admin_{eid}_{revision}"):
                        decision = st.selectbox("License action", ["Select action", "pending_payment", "evaluation", "suspended", "terminated"])
                        days = 30
                        st.caption("Free trial duration: 30 days, once per institution.")
                        reference = st.text_input("Signed trial terms / authorization reference (required for free trial)", max_chars=200)
                        reason = st.text_area("Reason for license decision", max_chars=2000)
                        confirm = st.checkbox(f"I confirm the license action applies to Institution {eid}. No confidential banking data is authorized.")
                        submit = st.form_submit_button(f"Record license decision — Institution {eid}")
                    if submit:
                        if decision == "Select action" or not confirm or len(reason.strip()) < 20:
                            st.error("Select an action, confirm the institution and provide a substantive reason.")
                        elif decision == "evaluation" and len(reference.strip()) < 3:
                            st.error("Free trial requires an agreed trial authorization reference.")
                        else:
                            result = call("POST", "/rest/v1/rpc/ara_record_license", token,
                                          {"p_entity": eid, "p_expected_revision": revision,
                                           "p_state": decision, "p_days": int(days) if decision == "evaluation" else None,
                                           "p_reference": reference.strip() or None, "p_reason": reason.strip()})
                            if result is not None:
                                st.session_state["ara_license_admin_notice"] = True
                                st.rerun()
        elif licenses is not None:
            st.error("Unexpected license overview response.")

st.divider()
st.subheader("Institution records")
if not entities:
    st.info("No active institution membership is assigned to this account.")
    st.stop()
entity = st.selectbox("Authorized institution", entities)
license_info = call("POST", "/rest/v1/rpc/ara_my_license", token, {"p_entity": int(entity)})
if not isinstance(license_info, dict):
    st.error("Institution license could not be confirmed.")
    st.stop()
st.caption("License: " + str(license_info.get("state")) + " | Access: " + str(license_info.get("access_mode")))
if license_info.get("ends_at"):
    st.caption("Trial or pilot ends (UTC): " + str(license_info["ends_at"]))
if any("compliance_officer" in m.get("roles",[]) for m in memberships if int(m.get("entity_id",0))==int(entity)):
    st.subheader("Subscription terms — TEST ONLY")
    st.caption("Review and accept proposed simulated terms. Acceptance does not extend the actual license or authorize payment.")
    if st.button("Load subscription terms", key=f"ara_client_terms_{entity}"):
        st.session_state[f"ara_terms_loaded_{entity}"] = True
    if st.session_state.get(f"ara_terms_loaded_{entity}"):
        terms = call("POST","/rest/v1/rpc/ara_test_subscription_register",token,{"p_entity":int(entity)})
        if isinstance(terms,list):
            if not terms:
                st.info("No test subscription terms registered.")
            for term in terms:
                tid = int(term["term_id"])
                with st.expander(f"Test term #{tid} — {term['test_status']}"):
                    st.write("Agreement: " + str(term["agreement_ref"]))
                    st.write("Term: " + str(term["term_start"]) + " to " + str(term["term_end_exclusive"]) + " (exclusive)")
                    st.write("Simulated subscription amount (USD): " + str(term["amount"]))
                    st.write("Actual access mode: " + str(term["actual_access_mode"]))
                    if term["test_status"]=="awaiting_acceptance":
                        with st.form(f"ara_accept_test_term_{tid}"):
                            ref = st.text_input("Authorized simulated acceptance reference",max_chars=200)
                            confirm = st.checkbox("I accept the selected simulated terms only.")
                            accept = st.form_submit_button("Accept test subscription terms")
                        if accept and confirm:
                            if call("POST","/rest/v1/rpc/ara_accept_test_subscription",token,{"p_term":tid,"p_reference":ref.strip()}) is not None:
                                st.rerun()
if license_info.get("access_mode") == "blocked":
    st.warning("Operational access has not been activated. Contact JH III Compliance.")
    st.stop()
if license_info.get("access_mode") == "read_only":
    st.warning("Operational license unavailable. Existing institutional records remain accessible; guarded operational writes are denied.")

kind = st.selectbox("Record type", ["assessments", "obligations", "evidence", "evidence_reviews", "decisions"])
if st.button("Load authorized records", type="primary"):
    rows = call("POST", "/rest/v1/rpc/ara_institution_records", token,
                {"p_entity": int(entity), "p_kind": kind, "p_after": 0, "p_limit": 25})
    if rows is not None:
        st.session_state["ara_records"] = rows
        st.session_state["ara_record_scope"] = (entity, kind)
if st.session_state.get("ara_record_scope") == (entity, kind):
    records = st.session_state.get("ara_records", [])
    st.caption(f"{len(records)} {kind.replace('_',' ')} record(s)")
    if not records:
        st.info("No records found for this institution and category.")
    for record in records:
        with st.container(border=True):
            st.markdown(f"**{kind.replace('_',' ').title()} #{record.get('id', '—')}**")
            fields = [(k.replace("_", " ").title(), v) for k, v in record.items()
                      if k not in ("id", "reviewer_user_id", "user_id") and v is not None]
            for label, value in fields:
                if isinstance(value, (dict, list)):
                    with st.expander(label):
                        st.json(value)
                else:
                    st.write(f"**{label}:** {str(value)[:1000]}")

st.divider()
st.subheader("Submit obligation evidence")
st.caption("Submit evidence references here; attach fictional supporting files in the separate document section below.")
selected_membership = next((m for m in memberships if m.get("entity_id") == entity), {})
roles = selected_membership.get("roles", [])
if "evidence_contributor" in roles:
    if st.button("Load my institution's obligations"):
        obligations = call("POST", "/rest/v1/rpc/ara_institution_records", token,
                           {"p_entity": int(entity), "p_kind": "obligations", "p_after": 0, "p_limit": 100})
        if obligations is not None:
            st.session_state["ara_obligations"] = obligations
            st.session_state["ara_obligation_entity"] = entity
    if st.session_state.get("ara_obligation_entity") == entity:
        obligations = st.session_state.get("ara_obligations", [])
        if not obligations:
            st.info("No assigned obligations available.")
        else:
            choices = {str(o["id"]): o for o in obligations if o.get("id") is not None}
            with st.form("submit_evidence", clear_on_submit=True):
                assignment = st.selectbox("Obligation assignment ID", list(choices.keys()))
                st.caption("Owner: " + str(choices[assignment].get("responsible_owner") or "Not assigned"))
                reference = st.text_input("Evidence reference", max_chars=250,
                                          placeholder="Internal document or case reference")
                description = st.text_area("Evidence description", max_chars=2000)
                submit = st.form_submit_button("Submit evidence", type="primary")
            if submit:
                if not reference.strip() or not description.strip():
                    st.error("Both evidence fields are required.")
                else:
                    result = call("POST", "/rest/v1/rpc/ara_submit_assignment_evidence", token,
                                  {"p_assignment": int(assignment), "p_reference": reference.strip(),
                                   "p_description": description.strip()})
                    if result is not None:
                        st.success("Evidence submitted. Record ID: " + str(result))
else:
    st.info("Only an authorized evidence contributor can submit evidence for this institution.")


st.divider()
st.subheader("Attach supporting document")
st.caption("TEST FILES ONLY. Private storage pilot; file-integrity and custody controls are not yet independently certified.")
if "evidence_contributor" in roles:
    if st.button("Load evidence available for attachment"):
        available_evidence = call("POST", "/rest/v1/rpc/ara_institution_records", token,
                                  {"p_entity": int(entity), "p_kind": "evidence", "p_after": 0, "p_limit": 100})
        review_history = call("POST", "/rest/v1/rpc/ara_institution_records", token,
                              {"p_entity": int(entity), "p_kind": "evidence_reviews", "p_after": 0, "p_limit": 100})
        if available_evidence is not None and review_history is not None:
            reviewed = {int(r["evidence_id"]) for r in review_history if r.get("evidence_id") is not None}
            st.session_state["ara_attach_options"] = [e for e in available_evidence if int(e["id"]) not in reviewed]
            st.session_state["ara_attach_entity"] = entity
    if st.session_state.get("ara_attach_entity") == entity:
        candidates = st.session_state.get("ara_attach_options", [])
        if candidates:
            evidence_choice = st.selectbox("Evidence record", [int(e["id"]) for e in candidates],
                                           format_func=lambda i: "Evidence #" + str(i))
            file = st.file_uploader("Supporting document (PDF, PNG or JPEG; maximum 10 MB)",
                                    type=["pdf", "png", "jpg", "jpeg"], key="ara_document_upload")
            if st.button("Upload fictional test document"):
                if file is None:
                    st.error("Choose a test document.")
                else:
                    contents = file.getvalue()
                    mime = {"pdf":"application/pdf", "png":"image/png", "jpg":"image/jpeg", "jpeg":"image/jpeg"}.get(file.name.rsplit(".",1)[-1].lower())
                    if not contents or len(contents)>10485760 or mime is None:
                        st.error("Invalid document type or size.")
                    else:
                        suffix = file.name.rsplit(".",1)[-1].lower()
                        path = f"{int(entity)}/{int(evidence_choice)}/{uuid.uuid4()}/document.{suffix}"
                        headers = {"apikey": KEY, "Authorization": "Bearer " + token,
                                   "Content-Type": mime, "x-upsert": "false"}
                        try:
                            upload = requests.post(BASE + "/storage/v1/object/ara-evidence-private/" + path,
                                                   headers=headers, data=contents, timeout=40)
                            if not upload.ok:
                                st.error("Private storage rejected the upload. No evidence document was registered.")
                            else:
                                document_id = call("POST", "/rest/v1/rpc/ara_register_evidence_document", token,
                                    {"p_evidence": int(evidence_choice), "p_path": path,
                                     "p_file_name": file.name[:255], "p_mime_type": mime,
                                     "p_size": len(contents), "p_sha256": hashlib.sha256(contents).hexdigest()})
                                if document_id is None:
                                    st.error("Upload succeeded but registration failed. Contact the administrator to reconcile the orphaned test file.")
                                else:
                                    st.success("Test document registered. Document ID: " + str(document_id))
                                    st.session_state.pop("ara_attach_options", None)
                        except requests.RequestException:
                            st.error("Upload connection failed. Check storage before retrying.")
        else:
            st.info("No unreviewed evidence in the first 100 records. Submit a new fictional evidence record.")
else:
    st.info("Only an authorized evidence contributor may attach documents.")


st.divider()
st.subheader("Review stored supporting documents")
st.caption("Authenticated document access only. Use fictional test files until custody testing is complete.")
if any(role in roles for role in ("independent_reviewer", "compliance_officer", "evidence_contributor")):
    evidence_number = st.number_input("Evidence record ID to inspect", min_value=1, step=1, value=6)
    if st.button("Load registered documents"):
        documents = call("POST", "/rest/v1/rpc/ara_list_evidence_documents", token,
                         {"p_entity": int(entity), "p_evidence": int(evidence_number)})
        st.session_state["ara_documents"] = documents if isinstance(documents, list) else []
        st.session_state["ara_document_scope"] = (entity, int(evidence_number))
    if st.session_state.get("ara_document_scope") == (entity, int(evidence_number)):
        docs = st.session_state.get("ara_documents", [])
        if not docs:
            st.info("No registered documents are available to this account for this evidence record.")
        for doc in docs:
            st.write("**Document #" + str(doc["document_id"]) + ": " + str(doc["file_name"]) + "**")
            st.caption("Size: " + str(doc["size_bytes"]) + " bytes · SHA-256 recorded: " + str(doc["sha256_hex"]))
            if st.button("Verify and prepare download #" + str(doc["document_id"]), key="ara_get_doc_" + str(doc["document_id"])):
                try:
                    response = requests.get(BASE + "/storage/v1/object/authenticated/ara-evidence-private/" + doc["storage_path"],
                                            headers={"apikey": KEY, "Authorization": "Bearer " + token}, timeout=40)
                    if response.ok:
                        call("POST", "/rest/v1/rpc/ara_log_document_access", token,
                             {"p_document": int(doc["document_id"]), "p_action": "retrieved",
                              "p_details": {"channel": "pilot_dashboard"}}, quiet=True)
                        downloaded = response.content
                        verified = (len(downloaded) == int(doc["size_bytes"]) and
                                    hashlib.sha256(downloaded).hexdigest() == doc["sha256_hex"])
                        if verified:
                            try:
                                server_check = requests.post(BASE + "/functions/v1/ara-verify-evidence-document",
                                    headers={"apikey": KEY, "Authorization": "Bearer " + token,
                                             "Content-Type": "application/json"},
                                    json={"document_id": int(doc["document_id"])}, timeout=50)
                                server_verified = server_check.ok and server_check.json().get("verified") is True
                            except (requests.RequestException, ValueError):
                                server_verified = False
                            if not server_verified:
                                st.session_state.pop("ara_verified_download", None)
                                st.error("Server-side integrity verification failed. Review approval remains blocked.")
                                st.stop()
                            call("POST", "/rest/v1/rpc/ara_log_document_access", token,
                                 {"p_document": int(doc["document_id"]), "p_action": "integrity_verified",
                                  "p_details": {"channel": "pilot_dashboard"}}, quiet=True)
                            st.session_state["ara_verified_download"] = (int(doc["document_id"]), downloaded, doc["file_name"], doc["mime_type"])
                            st.success("Client and server verification passed. Stored bytes match the registered SHA-256 digest.")
                        else:
                            call("POST", "/rest/v1/rpc/ara_log_document_access", token,
                                 {"p_document": int(doc["document_id"]), "p_action": "integrity_failed",
                                  "p_details": {"channel": "pilot_dashboard"}}, quiet=True)
                            st.session_state.pop("ara_verified_download", None)
                            st.error("Integrity mismatch. Download withheld.")
                    else:
                        st.session_state.pop("ara_verified_download", None)
                        st.error("Authenticated storage denied document access.")
                except requests.RequestException:
                    st.error("Storage download failed. Please retry.")
            verified_doc = st.session_state.get("ara_verified_download")
            if verified_doc and verified_doc[0] == int(doc["document_id"]):
                st.download_button("Download verified test file #" + str(doc["document_id"]),
                                   data=verified_doc[1], file_name=verified_doc[2],
                                   mime=verified_doc[3], key="ara_download_" + str(doc["document_id"]))
else:
    st.info("Your role does not allow document review.")


st.divider()
st.subheader("Document API authorization test")
st.caption("Controlled test only. Checks whether the authenticated verification API denies a document ID outside your institution.")
api_test_document = st.number_input("Test document ID", min_value=1, value=1, step=1, key="ara_api_test_document")
if st.button("Test authenticated document API access"):
    try:
        api_test = requests.post(BASE + "/functions/v1/ara-verify-evidence-document",
            headers={"apikey": KEY, "Authorization": "Bearer " + token,
                     "Content-Type": "application/json"},
            json={"document_id": int(api_test_document)}, timeout=45)
        if api_test.status_code in (401,403):
            st.success("API denied access (HTTP " + str(api_test.status_code) + ").")
        elif api_test.ok and api_test.json().get("verified") is True:
            st.warning("API allowed this account to verify the document. This is expected ONLY for an authorized institution.")
        else:
            st.error("API returned HTTP " + str(api_test.status_code) + ". Inspect before interpreting this as an access-control result.")
    except (requests.RequestException, ValueError):
        st.error("API test could not complete; no authorization result established.")


st.divider()
st.subheader("Direct private Storage API test")
st.caption("Read-only security probe for test Document #1. Uses your signed-in JWT directly against Supabase Storage; does not modify any file.")
if st.button("Test direct Storage download for Document #1"):
    try:
        probe_path = "3/6/28e00659-8b06-4fe6-982a-db45df5614dd/document.pdf"
        probe_response = requests.get(
            BASE + "/storage/v1/object/authenticated/ara-evidence-private/" + probe_path,
            headers={"apikey": KEY, "Authorization": "Bearer " + token},
            timeout=40)
        if probe_response.status_code in (401, 403, 404):
            st.success("Direct Storage API did not release the file (HTTP " + str(probe_response.status_code) + ").")
        elif probe_response.ok:
            st.warning("Direct Storage API returned file bytes. This is expected ONLY for authorized Institution 3 accounts.")
        else:
            st.error("Storage returned HTTP " + str(probe_response.status_code) + ". Error details: " + str(probe_response.text[:500]))
    except requests.RequestException:
        st.error("Direct Storage test failed to complete.")


st.divider()
st.subheader("Disposable Storage mutation test")
st.caption("Creates a NEW fictional evidence record and synthetic PNG. Never targets an existing document. Uses only your own authenticated token.")
if int(entity) == 3 and "evidence_contributor" in roles:
    if st.button("Create disposable fixture and test replacement and deletion"):
        import struct
        import zlib
        def fixture_png(rgb):
            def chunk(kind, data):
                return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
            return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
                    + chunk(b"IDAT", zlib.compress(b"\x00" + bytes(rgb))) + chunk(b"IEND", b""))
        original = fixture_png((10, 20, 30))
        replacement = fixture_png((90, 80, 70))
        expected = hashlib.sha256(original).hexdigest()
        fixture_id = call("POST", "/rest/v1/rpc/ara_submit_assignment_evidence", token,
                          {"p_assignment": 4, "p_reference": "DISPOSABLE-STORAGE-PROBE-" + str(uuid.uuid4()),
                           "p_description": "Synthetic security test only; never use as compliance evidence."})
        if fixture_id is not None and int(fixture_id) > 6:
            fixture_path = f"3/{int(fixture_id)}/{uuid.uuid4()}/document.png"
            root = BASE + "/storage/v1/object/"
            bucket = "ara-evidence-private"
            h = {"apikey": KEY, "Authorization": "Bearer " + token}
            upload_h = {**h, "Content-Type": "image/png", "x-upsert": "false"}
            try:
                created = requests.post(root + bucket + "/" + fixture_path, headers=upload_h, data=original, timeout=40)
                if not created.ok:
                    st.error("Fixture upload failed: HTTP " + str(created.status_code))
                else:
                    registered = call("POST", "/rest/v1/rpc/ara_register_evidence_document", token,
                        {"p_evidence": int(fixture_id), "p_path": fixture_path, "p_file_name": "disposable-security-test.png",
                         "p_mime_type": "image/png", "p_size": len(original), "p_sha256": expected})
                    if registered is not None and int(registered) > 1:
                        st.write("Disposable evidence #" + str(fixture_id) + ", document #" + str(registered))
                        def intact():
                            r = requests.get(root + "authenticated/" + bucket + "/" + fixture_path, headers=h, timeout=40)
                            return r.ok and hashlib.sha256(r.content).hexdigest() == expected
                        if not intact():
                            st.error("Baseline retrieval failed; mutation tests skipped.")
                        else:
                            put = requests.put(root + bucket + "/" + fixture_path, headers=upload_h, data=replacement, timeout=40)
                            upsert = requests.post(root + bucket + "/" + fixture_path,
                                headers={**upload_h, "x-upsert": "true"}, data=replacement, timeout=40)
                            unchanged = intact()
                            st.write("Replacement HTTP " + str(put.status_code) + "; upsert HTTP " + str(upsert.status_code))
                            if unchanged and not put.ok and not upsert.ok:
                                st.success("Replacement and upsert rejected; original digest unchanged.")
                            else:
                                st.error("Replacement test failed or inconclusive. Deletion skipped.")
                            if unchanged and not put.ok and not upsert.ok:
                                deleted = requests.delete(root + bucket, headers=h, json={"prefixes": [fixture_path]}, timeout=40)
                                st.write("Deletion HTTP " + str(deleted.status_code))
                                if intact():
                                    st.success("Original fixture remains readable with unchanged digest after deletion request.")
                                else:
                                    st.error("Deletion test failed or inconclusive: original fixture no longer verified.")
                    else:
                        st.error("Fixture registration failed; no mutation requests sent.")
            except requests.RequestException:
                st.error("Network error; test incomplete. Do not assume a pass.")
        else:
            st.error("New fixture evidence could not be established; no mutation requests sent.")
else:
    st.info("Use the Institution 3 evidence contributor test account.")


st.divider()
st.subheader("Cross-institution disposable mutation test")
st.caption("Controlled synthetic fixture only: Evidence #9, Document #2. Never targets Document #1.")
if int(entity) == 4 and "compliance_officer" in roles:
    if st.button("Test cross-institution replacement and deletion of disposable fixture"):
        fixture_path = "3/9/9e1536cc-f0f4-4294-b4d4-ab8cded5b930/document.png"
        root = BASE + "/storage/v1/object/"
        bucket = "ara-evidence-private"
        h = {"apikey": KEY, "Authorization": "Bearer " + token}
        import struct
        import zlib
        def probe_chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
        payload = b"\x89PNG\r\n\x1a\n" + probe_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + probe_chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\xff")) + probe_chunk(b"IEND", b"")
        try:
            put = requests.put(root + bucket + "/" + fixture_path, headers={**h, "Content-Type": "image/png"}, data=payload, timeout=40)
            st.write("Replacement HTTP " + str(put.status_code))
            if put.ok:
                st.error("Unexpected replacement success; stop and investigate.")
            else:
                upsert = requests.post(root + bucket + "/" + fixture_path, headers={**h, "Content-Type": "image/png", "x-upsert": "true"}, data=payload, timeout=40)
                st.write("Upsert HTTP " + str(upsert.status_code))
                if upsert.ok:
                    st.error("Unexpected upsert success; stop and investigate.")
                else:
                    deleted = requests.delete(root + bucket, headers=h, json={"prefixes":[fixture_path]}, timeout=40)
                    st.write("Deletion HTTP " + str(deleted.status_code))
                    st.info("Requests completed. Authorized reviewer must independently verify original fixture bytes before declaring a pass.")
        except requests.RequestException:
            st.error("Network error; test incomplete.")
else:
    st.info("Use Institution 4 compliance officer for this test.")

st.divider()
st.subheader("Independent evidence review")
if "independent_reviewer" in roles:
    if st.button("Load evidence awaiting review"):
        evidence = call("POST", "/rest/v1/rpc/ara_institution_records", token,
                        {"p_entity": int(entity), "p_kind": "evidence", "p_after": 0, "p_limit": 100})
        reviews = call("POST", "/rest/v1/rpc/ara_institution_records", token,
                       {"p_entity": int(entity), "p_kind": "evidence_reviews", "p_after": 0, "p_limit": 100})
        if evidence is not None and reviews is not None:
            st.session_state["ara_review_evidence"] = evidence
            st.session_state["ara_review_history"] = reviews
            st.session_state["ara_review_entity"] = entity
    if st.session_state.get("ara_review_entity") == entity:
        evidence = st.session_state.get("ara_review_evidence", [])
        reviews = st.session_state.get("ara_review_history", [])
        reviewed_ids = {int(r["evidence_id"]) for r in reviews if r.get("evidence_id") is not None}
        awaiting = [item for item in evidence if int(item["id"]) not in reviewed_ids]
        st.caption(str(len(awaiting)) + " evidence submissions awaiting first review (first 100 records).")
        if not awaiting:
            st.info("No unreviewed evidence in the loaded records.")
        for item in awaiting:
            with st.container(border=True):
                st.write("**Evidence #" + str(item.get("id")) + "**")
                st.write("Assignment: " + str(item.get("assignment_id")))
                st.write("Reference: " + str(item.get("evidence_reference")))
                st.write("Description: " + str(item.get("description")))
                with st.form("review_evidence_" + str(item.get("id"))):
                    decision = st.selectbox("Decision", ["rejected", "accepted"], key="decision_" + str(item.get("id")))
                    reason = st.text_area("Review reason", max_chars=2000)
                    if decision == "accepted":
                        confirmed = st.checkbox("I have independently verified supporting evidence.")
                    else:
                        confirmed = True
                        st.caption("Rejection does not require verification. Explain why it cannot be accepted.")
                    submitted = st.form_submit_button("Record review decision")
                if submitted:
                    if not reason.strip():
                        st.error("A review reason is required.")
                    elif not confirmed:
                        st.error("Acceptance requires independent verification of supporting evidence.")
                    else:
                        result = call("POST", "/rest/v1/rpc/ara_review_assignment_evidence", token,
                                      {"p_evidence": int(item["id"]), "p_decision": decision,
                                       "p_reason": reason.strip()})
                        if result is not None:
                            st.success("Review recorded. Review ID: " + str(result))
                            st.session_state.pop("ara_review_evidence", None)
                            st.session_state.pop("ara_review_history", None)
                            st.session_state.pop("ara_review_entity", None)
                            st.info("Reload the queue to see updated review status.")
        with st.expander("Previous review decisions (read-only)"):
            if not reviews:
                st.write("No review history in the loaded records.")
            for r in reviews:
                st.write("Evidence #" + str(r.get("evidence_id")) + " — " + str(r.get("decision")) + " — Review #" + str(r.get("id")))
                st.caption(str(r.get("reason") or "No reason recorded"))
else:
    st.info("Evidence decisions require a separately authorized independent reviewer.")


st.divider()
st.subheader("Obligation completion decisions")
st.caption("Pilot workflow. Completion is permitted only when the backend validates independently accepted evidence.")
if "independent_reviewer" in roles:
    if st.button("Load obligation decision workspace"):
        assignments = call("POST", "/rest/v1/rpc/ara_institution_records", token,
                           {"p_entity": int(entity), "p_kind": "obligations", "p_after": 0, "p_limit": 100})
        reviews = call("POST", "/rest/v1/rpc/ara_institution_records", token,
                       {"p_entity": int(entity), "p_kind": "evidence_reviews", "p_after": 0, "p_limit": 100})
        evidence = call("POST", "/rest/v1/rpc/ara_institution_records", token,
                        {"p_entity": int(entity), "p_kind": "evidence", "p_after": 0, "p_limit": 100})
        if assignments is not None and reviews is not None and evidence is not None:
            st.session_state["ara_decision_workspace"] = (assignments, reviews, evidence)
            st.session_state["ara_decision_entity"] = entity
    if st.session_state.get("ara_decision_entity") == entity:
        assignments, reviews, evidence = st.session_state["ara_decision_workspace"]
        if not assignments:
            st.info("No assignments available for this institution.")
        else:
            assignment_map = {int(a["id"]): a for a in assignments}
            assignment_id = st.selectbox("Assignment to assess", list(assignment_map),
                                         format_func=lambda aid: "Assignment #" + str(aid))
            assignment_record = assignment_map[assignment_id]
            current_status = str(assignment_record.get("completion_status") or "unknown")
            st.write("**Calculated current status:** " + current_status)
            if current_status == "evidence_recheck_required":
                st.warning("Evidence recheck required: this obligation must not be treated as currently completed.")
            elif current_status == "completed":
                st.success("Completion recorded and current evidence checks satisfied. This is not regulatory certification.")
            st.write("**Processing eligibility:** " + str(assignment_record.get("eligibility_status") or "unknown"))
            st.caption("Eligibility means the obligation can be processed; it does not establish compliance.")
            evidence_by_id = {int(e["id"]): e for e in evidence}
            accepted = [
                r for r in reviews
                if r.get("decision") == "accepted"
                and int(r.get("evidence_id", -1)) in evidence_by_id
                and int(evidence_by_id[int(r["evidence_id"])].get("assignment_id", -1)) == assignment_id
                and int(r["id"]) == max(
                    int(x["id"]) for x in reviews
                    if x.get("evidence_id") == r.get("evidence_id")
                )
            ]
            st.caption("Accepted evidence reviews shown from the first 100 records; the backend rechecks all conditions.")
            with st.form("obligation_decision_form"):
                decision = st.selectbox("Decision", ["Select a decision", "reopened", "completed"])
                if decision == "completed":
                    options = [int(r["id"]) for r in accepted]
                    review_id = st.selectbox("Accepted evidence review ID", options) if options else None
                    if not options:
                        st.warning("No accepted evidence review available in the loaded records.")
                else:
                    review_id = None
                reason = st.text_area("Decision reason", max_chars=2000)
                confirmed = st.checkbox("I understand this decision will be recorded in the permanent audit history.")
                submit_decision = st.form_submit_button("Record obligation decision")
            if submit_decision:
                if decision == "Select a decision":
                    st.error("Select a decision before submitting.")
                elif not confirmed or not reason.strip():
                    st.error("Confirmation and a written reason are required.")
                elif decision == "completed" and review_id is None:
                    st.error("Completion requires an independently accepted evidence review.")
                elif decision == "reopened" and current_status not in ("completed", "evidence_recheck_required"):
                    st.error("Reopening is available only for assignments with an earlier completion.")
                else:
                    payload = {"p_assignment": int(assignment_id), "p_decision": decision,
                               "p_reason": reason.strip(), "p_review": review_id}
                    result = call("POST", "/rest/v1/rpc/ara_decide_assignment", token, payload)
                    if result is not None:
                        st.success("Obligation decision recorded. Decision ID: " + str(result))
                        st.session_state.pop("ara_decision_workspace", None)
                        st.session_state.pop("ara_decision_entity", None)
                        st.info("Reload the workspace to see the recalculated status.")
else:
    st.info("Obligation completion decisions require an authorized independent reviewer.")

st.divider()
st.subheader("Industry-screened regulatory candidates")
st.caption("Potential agency matches only. Not a complete regulatory inventory or an applicability determination. Unmatched documents require separate review.")
if license_info.get("access_mode") == "operational":
    if st.button("Load industry-screened candidates", key=f"ara_scoped_queue_{entity}"):
        scoped = call("POST", "/rest/v1/rpc/ara_scoped_candidate_queue", token, {"p_entity": int(entity), "p_limit": 100})
        if isinstance(scoped, list):
            st.caption(f"{len(scoped)} potential matches returned (maximum 100)")
            if not scoped:
                st.info("No classified matches in the current inventory; this does not indicate absence of legal obligations.")
            for candidate in scoped:
                with st.expander(str(candidate.get("title") or "Candidate") + " — #" + str(candidate.get("id"))):
                    st.write(str(candidate.get("review_status")))
                    st.write(str(candidate.get("citation") or "Citation not supplied"))
                    source = str(candidate.get("official_url") or "")
                    if source.startswith("https://"):
                        st.link_button("View source", source)
                    st.write(str(candidate.get("evidence_quote") or "")[:12000])
else:
    st.info("Active operational license required for regulatory intelligence.")
if license_info.get("state") == "internal_pilot" and license_info.get("access_mode") == "operational":
    st.divider()
    st.subheader("Automatic extraction queue")
    st.caption("Final rules are prioritized; published documents are skipped. Scheduled invocations process bounded batches (up to three segments by default), subject to the shared daily processing limit.")
    if st.button("Load extraction queue"):
        queue = call("POST", "/rest/v1/rpc/ara_chunk_queue_overview", token, {"p_entity": int(entity)})
        if isinstance(queue, dict):
            a, b, c = st.columns(3)
            a.metric("Documents", queue.get("documents", 0))
            b.metric("Published", queue.get("published", 0))
            c.metric("Intervention required", queue.get("manual_retry_required", 0))
            total = int(queue.get("segments_total") or 0)
            done = int(queue.get("segments_completed") or 0)
            if total:
                st.progress(min(1.0, done / total), text=f"{done} / {total} source segments processed")
            st.caption("Publication creates review candidates, not verified legal obligations.")
            for item in queue.get("documents_detail") or []:
                with st.expander(str(item.get("document_number") or "Source") + " — " + str(item.get("queue_status") or "unknown").replace("_", " ")):
                    st.write(str(item.get("title") or "Unknown source"))
                    st.write(f"{item.get('completed_chunks', 0)} / {item.get('total_chunks', 0)} segments completed")
                    st.caption("Document type: " + str(item.get("document_type") or "Unknown"))
                    if item.get("queue_status") == "manual_retry_required":
                        st.warning("Retry limit exhausted. Authorized technical intervention is required; other documents remain eligible for processing.")
        elif queue is not None:
            st.error("Unexpected extraction queue response.")
    st.divider()
    st.subheader("Regulatory extraction coverage")
    st.warning("Assignment completion is not regulatory compliance certification. Successful AI extraction is not proof of completeness.")
    if st.button("Load extraction coverage review"):
        coverage = call("POST", "/rest/v1/rpc/ara_extraction_coverage_queue", token, {"p_entity": int(entity), "p_limit": 100})
        if isinstance(coverage, list):
            st.caption(f"{len(coverage)} source documents returned (maximum 100); this is not a count of all applicable laws.")
            a, b, c = st.columns(3)
            a.metric("Not processed", sum(x.get("coverage_status") == "not_processed" for x in coverage))
            b.metric("Unsuccessful extraction", sum(x.get("coverage_status") == "extraction_not_successful" for x in coverage))
            c.metric("Possible coverage gaps", sum(x.get("coverage_status") == "possible_coverage_gap" for x in coverage))
            st.caption("Markers such as must, shall, required to and may not are heuristic review leads, not a legal obligation count. Rejected candidates do not count toward source coverage.")
            for item in coverage:
                status = str(item.get("coverage_status") or "unknown")
                with st.expander(str(item.get("citation") or item.get("document_number") or "Source") + " — " + status.replace("_", " ")):
                    st.write(str(item.get("title") or "Unknown source"))
                    st.caption(f"Document #{item.get('document_id')} | latest run #{item.get('run_id') or 'none'} | {item.get('source_characters')} source characters")
                    url = str(item.get("official_url") or "")
                    if url.startswith("https://"):
                        st.link_button("Official source " + str(item["document_id"]), url)
                    st.write(f"Latest-run candidates: {item.get('candidate_count', 0)} | verified: {item.get('verified_count', 0)} | pending: {item.get('pending_count', 0)} | rejected: {item.get('rejected_count', 0)}")
                    if item.get("uncovered_marker_count") is not None:
                        st.write(f"Uncovered language markers: {item['uncovered_marker_count']} / {item['obligation_marker_count']}")
                    if item.get("invalid_quote_count"):
                        st.error(f"Source quotation or offset mismatches: {item['invalid_quote_count']}")
                    if item.get("error_code"):
                        st.caption("Extraction error code: " + str(item["error_code"]))
                    for example in item.get("uncovered_examples") or []:
                        st.caption(f"Uncovered marker at source offset {example.get('offset')}")
                        st.text(str(example.get("context") or ""))
                    st.info("Full-source review required. No completeness certification is issued.")
        elif coverage is not None:
            st.error("Unexpected extraction coverage response.")
    st.divider()
    st.subheader("Regulatory lifecycle review")
    st.caption("Review potential regulatory changes within the selected institution. A detected relationship is not a legal supersession determination.")
    if st.button("Load regulatory lifecycle signals"):
        st.session_state["ara_lifecycle_entity"] = int(entity)
    if st.session_state.get("ara_lifecycle_entity") == int(entity):
        if st.session_state.get("ara_lifecycle_notice_entity") == int(entity):
            st.success(st.session_state.pop("ara_lifecycle_notice", "Lifecycle decision recorded."))
            st.session_state.pop("ara_lifecycle_notice_entity", None)
        signals = call("POST", "/rest/v1/rpc/ara_institution_lifecycle_queue", token, {"p_entity": int(entity), "p_limit": 50})
        if isinstance(signals, list):
            if not signals:
                st.info("No matching lifecycle signals returned. This does not establish completeness.")
            for signal in signals:
                earlier = int(signal["earlier_document_id"])
                later = int(signal["later_document_id"])
                pair = f"{int(entity)}_{earlier}_{later}"
                with st.container(border=True):
                    st.write("**Potential regulatory change**")
                    st.write("Earlier: " + str(signal.get("earlier_title") or "Unknown"))
                    st.caption(str(signal.get("earlier_citation") or "No citation") + " | " + str(signal.get("earlier_publication_date") or "Unknown date"))
                    st.write("Later: " + str(signal.get("later_title") or "Unknown"))
                    st.caption(str(signal.get("later_citation") or "No citation") + " | " + str(signal.get("later_publication_date") or "Unknown date"))
                    st.write("Later effective date: " + str(signal.get("later_effective_date") or "Not supplied"))
                    st.write("Detection basis: " + str(signal.get("signal_basis") or "Unknown").replace("_", " "))
                    st.write("Earlier verified candidates: " + str(signal.get("earlier_verified_candidates", 0)))
                    st.write("Earlier assignments in this institution: " + str(signal.get("earlier_authorized_assignments", 0)))
                    for label, key in [("Earlier official source", "earlier_url"), ("Later official source", "later_url")]:
                        url = str(signal.get(key) or "")
                        if url.startswith("https://"):
                            st.link_button(f"{label} ({earlier} / {later})", url)
                    status = str(signal.get("status") or "relationship_unconfirmed")
                    st.write("Current decision: " + status.replace("_", " "))
                    if signal.get("decision_id") is not None:
                        st.caption("Audit decision #" + str(signal["decision_id"]) + " | " + str(signal.get("decided_at") or ""))
                        st.write(str(signal.get("decision_reason") or ""))
                    if status == "reassessment_required":
                        st.warning("Older applicability assessments require reassessment. Review surviving duties and record a new source-based assessment; historical assignments remain preserved.")
                    elif status == "relationship_unconfirmed":
                        st.warning("Relationship unconfirmed. Review both official sources before recording a decision.")
                    if status == "withdrawn_error":
                        st.warning("Prior decision entered in error. Relationship remains unconfirmed; no legal determination is implied.")
                        st.caption("Withdrawn audit #" + str(signal.get("withdrawn_decision_id")))
                    pair_label = str(signal.get("earlier_citation") or f"Document {earlier}") + " → " + str(signal.get("later_citation") or f"Document {later}")
                    if "compliance_officer" in roles and signal.get("withdrawal_allowed"):
                        with st.form("withdraw_lifecycle_" + pair):
                            st.write(f"Withdraw erroneous audit #{signal['decision_id']} — {pair_label}")
                            withdrawal_reason = st.text_area("Withdrawal justification", max_chars=4000)
                            withdrawal_confirm = st.checkbox(f"I confirm audit #{signal['decision_id']} for {pair_label} was entered in error.")
                            withdrawal_submit = st.form_submit_button(f"Withdraw erroneous audit #{signal['decision_id']}")
                        if withdrawal_submit:
                            if not withdrawal_confirm or len(withdrawal_reason.strip()) < 20:
                                st.error("Confirm the exact audit and enter a substantive withdrawal reason.")
                            else:
                                withdrawal_id = call("POST", "/rest/v1/rpc/ara_withdraw_lifecycle_decision", token,
                                                     {"p_entity": int(entity), "p_decision_id": int(signal["decision_id"]), "p_reason": withdrawal_reason.strip()})
                                if withdrawal_id is not None:
                                    st.session_state["ara_lifecycle_notice"] = "Withdrawal recorded. Audit ID: " + str(withdrawal_id)
                                    st.session_state["ara_lifecycle_notice_entity"] = int(entity)
                                    st.rerun()
                    if "compliance_officer" in roles:
                        with st.form("lifecycle_" + pair, clear_on_submit=True):
                            st.write("Decision applies to: " + pair_label)
                            st.caption(f"Source pair: documents {earlier} / {later}")
                            decision = st.selectbox("Lifecycle decision", ["Select a decision", "reassessment_required", "no_material_change"])
                            reason = st.text_area("Source-based justification (at least 20 characters)", max_chars=4000)
                            confirmed = st.checkbox(f"I reviewed both official sources for {pair_label} and considered effective dates and surviving obligations.")
                            submitted = st.form_submit_button("Record lifecycle decision — " + pair_label)
                        if submitted:
                            if decision == "Select a decision" or not confirmed or len(reason.strip()) < 20:
                                st.error("Select a decision, confirm source review and enter a substantive justification.")
                            else:
                                result = call("POST", "/rest/v1/rpc/ara_record_lifecycle_decision", token,
                                              {"p_entity": int(entity), "p_earlier": earlier, "p_later": later,
                                               "p_decision": decision, "p_reason": reason.strip()})
                                if result is not None:
                                    st.session_state["ara_lifecycle_notice"] = "Lifecycle decision recorded. Audit ID: " + str(result)
                                    st.session_state["ara_lifecycle_notice_entity"] = int(entity)
                                    st.rerun()
        elif signals is not None:
            st.error("Unexpected lifecycle queue response.")
    st.divider()
    st.subheader("Pending regulatory candidate reviews")
    st.caption("Extraction verification is distinct from legal applicability. No automated approval.")
    scope = st.selectbox("Review source group", ["all", "expansion", "other"],
                         format_func=lambda x: {"all":"All sources", "expansion":"Expansion industry sources", "other":"Other sources"}[x])
    after = st.number_input("Start after candidate ID (0 = first page)", min_value=0, step=1, value=0)
    if st.button("Load pending queue", type="primary"):
        queue = call("POST", "/rest/v1/rpc/ara_filtered_review_queue", token,
                     {"p_scope": scope, "p_after": int(after), "p_limit": 25})
        if isinstance(queue, list):
            st.session_state["ara_queue"] = queue
            st.session_state["ara_queue_filter"] = (scope, int(after))
    if "ara_queue" in st.session_state and st.session_state.get("ara_queue_filter") == (scope, int(after)):
        queue = st.session_state["ara_queue"]
        st.caption(f"{len(queue)} pending regulatory candidate(s) returned")
        if len(queue) == 25:
            st.caption("For the next page, set Start after candidate ID to " + str(queue[-1]["id"]) + " and reload.")
        if not queue:
            st.info("No pending regulatory candidates.")
        for candidate in queue:
            title = str(candidate.get("title") or "Regulatory candidate")
            with st.container(border=True):
                st.markdown(f"### {escape(title)}")
                a, b, d = st.columns(3)
                a.caption("Citation")
                a.write(str(candidate.get("citation") or "Not supplied"))
                b.caption("Review status")
                b.write(str(candidate.get("review_status") or "Unknown").title())
                d.caption("Effective date")
                d.write(str(candidate.get("effective_date") or "Not supplied"))
                st.write("Publication type: " + str(candidate.get("document_type") or "Unknown"))
                st.write("Model-suggested legal effect: " + str(candidate.get("suggested_legal_effect") or "Unknown"))
                st.write("Potential covered parties: " + str(candidate.get("potential_covered_parties") or "Not supplied"))
                st.write("Candidate interpretation: " + str(candidate.get("requirement_text") or "Not supplied"))
                if candidate.get("binding_source_blocked"):
                    st.warning("Expansion notice or proposal: cannot independently establish binding applicability.")
                if candidate.get("source_evidence_matches") is True:
                    st.caption("Stored quotation matches source text exactly. This does not establish legal accuracy.")
                else:
                    st.error("Source evidence match not established. Investigate before verification.")
                source = str(candidate.get("official_url") or "")
                if source.startswith("https://"):
                    st.link_button("View official source", source)
                with st.expander("Extracted source evidence"):
                    st.write(str(candidate.get("evidence_quote") or "No evidence excerpt")[:12000])
                st.caption(f"Candidate ID: {candidate.get('id', '—')} · Human verification required")
            with st.form("candidate_review_" + str(candidate["id"])):
                status = st.selectbox("Regulatory decision", ["verified", "rejected"])
                notes = st.text_area("Review justification")
                confirm = st.checkbox("I checked the official source")
                submit = st.form_submit_button("Record regulatory decision")
            if submit:
                if not confirm or not notes.strip():
                    st.error("Source confirmation and justification required.")
                else:
                    result = call("POST", "/rest/v1/rpc/ara_submit_candidate_review", token,
                                  {"p_id": int(candidate["id"]), "p_status": status, "p_notes": notes.strip()})
                    if result is not None:
                        st.success("Decision recorded. Reload the queue.")
                        st.session_state.pop("ara_queue", None)

st.divider()
st.subheader("Applicability and obligation assignment")
if "compliance_officer" in roles:
    with st.form("applicability_mvp"):
        candidate_id = st.number_input("Verified candidate ID", min_value=1, step=1)
        legal = st.selectbox("Legal status", ["binding", "proposed", "expired", "superseded", "informational", "uncertain"])
        institutional = st.selectbox("Institution applicability", ["applicable", "not_applicable", "undetermined"])
        effective = st.date_input("Effective from", value=None, format="YYYY/MM/DD")
        expiry_kind = st.selectbox("Regulatory end date status", ["Select after checking source", "Known end date", "No stated end date"])
        expiry = st.date_input("Effective through (required if known)", value=None, format="YYYY/MM/DD")
        recheck = st.date_input("Recheck by", value=None, format="YYYY/MM/DD")
        source = st.text_input("Official source reference")
        reason = st.text_area("Applicability justification")
        submit = st.form_submit_button("Record applicability")
    if submit:
        if not source.strip() or not reason.strip() or recheck is None:
            st.error("Source, justification and recheck date are required.")
        elif legal == "binding" and effective is None:
            st.error("Binding requirements require an effective date.")
        elif expiry_kind == "Select after checking source":
            st.error("Confirm whether the official source states an end date.")
        elif expiry_kind == "Known end date" and (expiry is None or effective is None or expiry < effective):
            st.error("Enter a valid effective-through date on or after the effective-from date.")
        elif expiry_kind == "No stated end date" and expiry is not None:
            st.error("Clear the end date or select Known end date.")
        else:
            result = call("POST", "/rest/v1/rpc/ara_submit_applicability", token,
                          {"p_candidate": int(candidate_id), "p_entity": int(entity), "p_legal": legal,
                           "p_institution": institutional, "p_from": effective.isoformat() if effective else None,
                           "p_through": expiry.isoformat() if expiry else None,
                           "p_recheck": recheck.isoformat(), "p_source": source.strip(), "p_reason": reason.strip()})
            if result is not None:
                st.success("Assessment ID: " + str(result))
    with st.form("assignment_mvp"):
        assessment = st.number_input("Applicability assessment ID", min_value=1, step=1)
        owner = st.text_input("Responsible owner (person, team or department)", max_chars=100)
        st.caption("Enter the accountable owner, not the regulatory justification.")
        due = st.date_input("Due date (UTC)")
        basis = st.text_input("Deadline basis")
        occurrence = st.text_input("Occurrence reference")
        submit = st.form_submit_button("Assign obligation")
    if submit:
        result = call("POST", "/rest/v1/rpc/ara_assign_obligation", token,
                      {"p_assessment": int(assessment), "p_owner": owner,
                       "p_due": due.isoformat()+"T23:59:59Z", "p_basis": basis, "p_occurrence": occurrence})
        if result is not None:
            st.success("Assignment ID: " + str(result))
else:
    st.info("Applicability and assignment require the compliance officer role.")

st.divider()
st.subheader("Audited assignment corrections")
st.caption("Original assignment records are preserved. Owner changes and earlier deadlines require written justification. Deadline extensions are not supported by this workflow.")
correction_assignment = st.number_input("Assignment ID for correction history", min_value=1, step=1, key=f"ara_correction_id_{entity}")
if st.button("Load assignment correction history"):
    context = call("POST", "/rest/v1/rpc/ara_assignment_correction_context", token,
                   {"p_assignment": int(correction_assignment)})
    if isinstance(context, dict) and context.get("assignment", {}).get("entity_id") == int(entity):
        st.session_state["ara_correction_context"] = context
    else:
        st.session_state.pop("ara_correction_context", None)
context = st.session_state.get("ara_correction_context")
if isinstance(context, dict):
    current = context.get("assignment", {})
    if current.get("entity_id") == int(entity) and current.get("id") == int(correction_assignment):
        st.write("Current responsible owner: " + str(current.get("responsible_owner") or "Unknown"))
        st.write("Current deadline: " + str(current.get("due_at") or "Unknown"))
        st.write("Deadline basis: " + str(current.get("deadline_basis") or "Unknown"))
        with st.expander("Original assignment and correction audit history"):
            st.json({"original": context.get("original"), "corrections": context.get("history", [])})
        if "compliance_officer" in roles and context.get("correction_allowed"):
            revision = int(context.get("revision") or 0)
            form_key = f"ara_correction_{entity}_{correction_assignment}_{revision}"
            old_owner = str(current.get("responsible_owner") or "")
            with st.form(form_key):
                new_owner = st.text_input("Corrected responsible owner", value=old_owner if len(old_owner)<=100 else "", max_chars=100)
                change_date = st.checkbox("Correct deadline to an earlier UTC date")
                new_date = st.date_input("Earlier deadline date (only if checked)", value=None, format="YYYY/MM/DD")
                new_basis = st.text_input("Corrected deadline basis (only if changing date)", max_chars=1000)
                justification = st.text_area("Correction justification", max_chars=4000)
                confirmed = st.checkbox("I confirm this correction and its permanent audit record.")
                corrected = st.form_submit_button("Record assignment correction")
            if corrected:
                if not confirmed or not new_owner.strip() or len(justification.strip())<20:
                    st.error("Owner, confirmation and at least 20 characters of justification are required.")
                elif change_date and (new_date is None or not new_basis.strip()):
                    st.error("Provide an earlier deadline and its source-based basis.")
                else:
                    due_value = new_date.isoformat()+"T23:59:59Z" if change_date else current["due_at"]
                    result = call("POST", "/rest/v1/rpc/ara_correct_assignment", token,
                                  {"p_assignment": int(correction_assignment), "p_expected_revision": revision,
                                   "p_owner": new_owner.strip(), "p_due": due_value,
                                   "p_basis": new_basis.strip() if change_date else current["deadline_basis"],
                                   "p_reason": justification.strip()})
                    if result is not None:
                        st.success("Correction recorded. Audit ID: " + str(result))
                        st.session_state.pop("ara_correction_context", None)
                        st.info("Reload correction history to see updated values.")
        elif not context.get("correction_allowed"):
            st.info("Independent reopening is required before correcting this completed assignment.")
st.divider()
if "compliance_officer" in roles:
    st.subheader("Institution billing register — TEST ONLY")
    st.caption("Simulated issued invoices only. These are not payable invoices or verified payment records.")
    if st.button("Load institutional test invoices",key=f"ara_client_billing_{entity}"):
        invoices=call("POST","/rest/v1/rpc/ara_invoice_register",token,{"p_entity":int(entity)})
        if isinstance(invoices,list):
            if not invoices:
                st.info("No issued test invoices for this institution.")
            for inv in invoices:
                with st.expander(str(inv["invoice_number"]) + " — " + str(inv["category"])):
                    st.write("Status: " + str(inv["status"]))
                    st.write("Test amount (USD): " + str(inv["amount"]))
                    st.write("Test outstanding balance (USD): " + str(inv["outstanding_test_balance"]))
                    st.caption("Due date: " + str(inv["due_date"]) + " | Agreement: " + str(inv["agreement_ref"]))
    st.divider()
st.subheader("Institution savings and performance-fee register")
st.caption("Fictional evaluation data only. Recorded acceptance and review references are not independently validated signatures or payment authorizations.")
if any(role in roles for role in ("compliance_officer", "independent_reviewer", "auditor")):
    if st.button("Load signed financial summary", key=f"ara_client_signed_savings_{entity}"):
        render_signed_savings_summary(entity, token)
if st.button("Load savings register", key=f"ara_savings_register_{entity}"):
    st.session_state[f"ara_savings_register_loaded_{entity}"] = True
if st.session_state.get(f"ara_savings_register_loaded_{entity}"):
    savings_records = call("POST", "/rest/v1/rpc/ara_savings_register", token, {"p_entity":int(entity)})
    if isinstance(savings_records,list):
        if not savings_records:
            st.info("No savings baselines registered for this institution.")
        for rec in savings_records:
            bid = int(rec["baseline_id"])
            with st.container(border=True):
                st.write("**Baseline #" + str(bid) + "** — " + str(rec["baseline_status"]))
                st.caption(str(rec["period_start"]) + " to " + str(rec["period_end"]))
                st.write("Scope: " + str(rec["scope"]))
                st.write("Baseline cash cost (USD): " + str(rec["baseline_cash_cost"]))
                st.write("Subscription / implementation costs (USD): " + str(rec["subscription_cost"]) + " / " + str(rec["implementation_cost"]))
                st.write("Performance fee rate: " + str(rec["performance_rate"]) + "%")
                st.caption("Agreement: " + str(rec["agreement_ref"]) + " | Evidence: " + str(rec["evidence_ref"]))
                st.write("Measurement status: " + str(rec["measurement_status"]))
                if rec.get("calculated_performance_fee") is not None:
                    st.metric("Calculated performance fee (USD; not a real invoice)", f"${float(rec['calculated_performance_fee']):,.2f}")
                if license_info.get("access_mode") == "operational":
                    if "compliance_officer" in roles and rec["baseline_status"] == "proposed":
                        with st.form(f"ara_accept_baseline_{bid}"):
                            ref = st.text_input("Institution's authorized acceptance reference")
                            confirm = st.checkbox("I confirm the baseline and agreed cost allocation.")
                            accept = st.form_submit_button("Accept baseline")
                        if accept:
                            if not confirm or len(ref.strip()) < 3:
                                st.error("Acceptance and reference required.")
                            elif call("POST", "/rest/v1/rpc/ara_accept_savings_baseline", token, {"p_baseline":bid,"p_reference":ref.strip()}) is not None:
                                st.rerun()
                    if "compliance_officer" in roles and rec["baseline_status"] == "accepted" and rec["measurement_status"] == "not_submitted":
                        with st.form(f"ara_submit_savings_{bid}"):
                            actual = st.number_input("Actual comparable cash cost (USD)", min_value=0.0, max_value=100000000000.0)
                            excluded = st.number_input("Savings attributable to other factors (USD)", min_value=0.0, max_value=100000000000.0)
                            additional = st.number_input("Additional costs not already counted (USD)", min_value=0.0, max_value=100000000000.0)
                            recovered_hours = st.number_input("Recovered employee hours (not billable cash)", min_value=0.0, max_value=1000000000.0)
                            evref = st.text_input("Measurement evidence reference")
                            note = st.text_area("Comparable scope and attribution methodology", max_chars=2000)
                            submit_measurement = st.form_submit_button("Submit closed-period measurement")
                        if submit_measurement:
                            if len(evref.strip()) < 3 or len(note.strip()) < 20:
                                st.error("Evidence reference and substantive methodology required.")
                            elif call("POST", "/rest/v1/rpc/ara_submit_savings_result", token,
                                {"p_baseline":bid,"p_actual":round(actual,2),"p_exclusion":round(excluded,2),"p_additional":round(additional,2),
                                 "p_hours":round(recovered_hours,2),"p_evidence":evref.strip(),"p_note":note.strip()}) is not None:
                                st.rerun()
                    if "independent_reviewer" in roles and rec["measurement_status"] == "pending_review":
                        with st.form(f"ara_review_savings_{bid}"):
                            review_decision = st.selectbox("Measurement review", ["Select decision","accepted","rejected"])
                            review_reference = st.text_input("Independent evidence review reference")
                            review_reason = st.text_area("Independent review justification", max_chars=2000)
                            submit_review = st.form_submit_button("Record independent savings review")
                        if submit_review:
                            if review_decision == "Select decision" or len(review_reference.strip()) < 3 or len(review_reason.strip()) < 20:
                                st.error("Decision, reference and justification required.")
                            elif call("POST", "/rest/v1/rpc/ara_review_savings_result", token, {"p_result":int(rec["result_id"]),"p_decision":review_decision,"p_reference":review_reference.strip(),"p_reason":review_reason.strip()}) is not None:
                                st.rerun()
                with st.expander("Savings calculation and audit references"):
                    st.json(rec)
st.divider()
st.subheader("Compliance and risk overview")
if st.button("Refresh compliance summary"):
    result = call("POST", "/rest/v1/rpc/ara_compliance_summary", token, {"p_entity": int(entity)})
    if isinstance(result, dict):
        a, b = st.columns(2)
        a.metric("Total assignments", result.get("total_assignments", 0))
        b.metric("Completed", result.get("completed", 0))
        a.metric("Outstanding", result.get("outstanding", 0))
        b.metric("Overdue", result.get("overdue", 0))
        a.metric("Evidence recheck", result.get("evidence_recheck", 0))
        b.metric("Eligibility recheck", result.get("eligibility_recheck", 0))
        a.metric("Due within seven days", result.get("due_within_7_days", 0))
        percent = float(result.get("assignment_completion_percent") or 0)
        st.progress(max(0.0, min(1.0, percent / 100)), text=f"Assignment completion: {percent:g}%")
        st.info("Assignment register coverage only. This is not regulatory compliance certification.")
        with st.expander("Audit data"):
            st.json(result)
    elif result is not None:
        st.warning("Unexpected summary response.")
        st.json(result)
if st.button("Load risk queue"):
    result = call("POST", "/rest/v1/rpc/ara_risk_queue", token, {"p_entity": int(entity), "p_limit": 50, "p_offset": 0})
    if isinstance(result, list):
        if not result:
            st.info("No flagged assignments in this result. This does not establish regulatory compliance.")
        for risk in result:
            with st.container(border=True):
                st.write("**Assignment #" + str(risk.get("id")) + "**")
                st.write("Owner: " + str(risk.get("responsible_owner") or "Unknown"))
                st.write("Due: " + str(risk.get("due_at") or "Unknown"))
                st.write("Status: " + str(risk.get("completion_status") or "Unknown").replace("_", " "))
                for item in risk.get("attention_reasons") or []:
                    st.warning(str(item).replace("_", " ").capitalize())
        with st.expander("Risk audit data"):
            st.json(result)
    elif result is not None:
        st.json(result)


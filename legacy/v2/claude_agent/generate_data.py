"""Generate referentially-consistent synthetic data, drop+reload the database.

Targets (decided with the user):
  * 1,000 employees · 64 verticals (source unchanged) · 25 actively used
  * ~6,000 calls · ~3,500 meetings · ~2,000 sales spread over the last 90 days
  * All cross-table FKs are valid (the original DATA_REPORT.md complaints go away)
  * Status-code distributions match the production snapshot
  * KPI columns previously 100% NULL (price, call_duration, bm_prospect_status)
    are populated realistically so the agent's jargon-driven queries actually
    produce non-trivial answers

Output: ./data_synth/*.csv, then drop+reload into Postgres via ingest.py logic.

Run:
    python -m claude_agent.generate_data            # generate + ingest + verify
    python -m claude_agent.generate_data --no-load  # generate CSVs only
"""
from __future__ import annotations

import argparse
import random
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from dotenv import load_dotenv
from faker import Faker
from sqlalchemy import text

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data_synth"
SOURCE_VERTICALS = ROOT / "data" / "iil_vertical.csv"  # we reuse vertical names verbatim

# Reproducibility — same seed produces same CSVs every run.
SEED = 42
random.seed(SEED)
np.random.seed(SEED)
fake = Faker("en_IN")
Faker.seed(SEED)

# Volume targets
N_EMPLOYEES = 1000
N_CALLS = 6000
N_MEETINGS = 3500
N_SALES = 2000
N_COMPANIES = 1500           # shared pool across the 3 fact tables
N_ACTIVE_VERTICALS = 25      # how many of the 64 verticals are actually staffed
PCT_MANAGERS = 0.10
PCT_LEFT = 0.12              # attrition: fraction of employees with dateleft populated
DAYS_HISTORY = 90

# Demo "today" — anchor everything to this so "this week" is meaningful
ANCHOR = datetime(2026, 5, 15)
WINDOW_START = ANCHOR - timedelta(days=DAYS_HISTORY)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

DEPTS = [
    ("Sales & Marketing", 0.40),
    ("Direct Sales",      0.15),
    ("Custom Catalog",    0.10),
    ("Travel",            0.08),
    ("Templated Catalogs",0.08),
    ("Indiamart B2B",     0.07),
    ("International B2B", 0.05),
    ("International Projects", 0.04),
    ("Initiative",        0.03),
]
DESIGNATIONS_IC = ["Sales Executive", "BDE", "Sr. Sales Executive", "Account Manager",
                   "Telesales Executive", "Field Sales Officer", "Senior BDE"]
DESIGNATIONS_MGR = ["Sales Manager", "Branch Manager", "Regional Sales Manager",
                    "Zonal Sales Manager", "Team Leader"]
SERVICES = ["Star Supplier", "TrustSeal Verified", "Mini Dynamic Catalog",
            "Premium Lead Pack", "GST Disposition Premium", "BuyLeads Premium",
            "PayWithIndiaMART", "Dynamic Catalog Pro", "Standard Catalog"]


def business_day_skew(n: int) -> list[datetime]:
    """Pick n timestamps in the last DAYS_HISTORY days, weighted toward
    business hours / business days / recent dates."""
    days_back = np.random.beta(1.8, 4.0, size=n) * DAYS_HISTORY  # skew to recent
    out = []
    for d in days_back:
        dt = ANCHOR - timedelta(days=float(d))
        # If weekend, shift to Friday (90%) or stay (10% — Saturday work happens)
        if dt.weekday() >= 5 and random.random() < 0.9:
            dt -= timedelta(days=dt.weekday() - 4)
        # Hour: Gaussian around 13:00 IST, clipped to 8..21
        hr = int(np.clip(np.random.normal(13, 2.5), 8, 21))
        mn = random.randint(0, 59)
        out.append(dt.replace(hour=hr, minute=mn, second=0, microsecond=0))
    return out


def categorical_draw(n: int, choices: list, weights: list) -> np.ndarray:
    return np.random.choice(choices, size=n, p=np.array(weights) / sum(weights))


def fmt_date(s: pd.Series) -> pd.Series:
    """Output format: 'DD/MM/YY HH:MM' to match what ingest.py expects."""
    return s.dt.strftime("%d/%m/%y %H:%M")


# ---------------------------------------------------------------------------
# 1. Verticals — reuse names from source if available, else synthesize
# ---------------------------------------------------------------------------

def make_verticals() -> pd.DataFrame:
    if SOURCE_VERTICALS.exists():
        src = pd.read_csv(SOURCE_VERTICALS, low_memory=False)
        df = src.copy()
    else:
        names = [f"Vertical {i:02d}" for i in range(1, 65)]
        df = pd.DataFrame({
            "iil_vertical_id":      list(range(1, 65)),
            "iil_vertical_name":    names,
            "iil_vertical_hod_id":  [None] * 64,
            "status":               [1] * 64,
            "group_id":             [None] * 64,
            "fk_iil_vertical_group_id": [None] * 64,
        })
    # Will set HOD ids later (after employees exist)
    df["iil_vertical_hod_id"] = pd.NA
    return df


# ---------------------------------------------------------------------------
# 2. Employees — IDs are 1..N consecutive (clean for joins)
# ---------------------------------------------------------------------------

def make_employees(verticals: pd.DataFrame) -> pd.DataFrame:
    ids = np.arange(1, N_EMPLOYEES + 1)
    # ~10% managers, rest individual contributors
    is_mgr = np.random.rand(N_EMPLOYEES) < PCT_MANAGERS
    designations = np.where(
        is_mgr,
        np.random.choice(DESIGNATIONS_MGR, size=N_EMPLOYEES),
        np.random.choice(DESIGNATIONS_IC, size=N_EMPLOYEES),
    )

    # Active vertical subset
    vert_ids = verticals.iil_vertical_id.values
    active_verts = np.random.choice(vert_ids, size=N_ACTIVE_VERTICALS, replace=False)
    # Long-tail allocation: a few big verticals, many small
    vert_weights = np.random.dirichlet(np.ones(N_ACTIVE_VERTICALS) * 0.5)
    fk_vert = np.random.choice(active_verts, size=N_EMPLOYEES, p=vert_weights)

    # Dept distribution per source weights
    dept_names = [d for d, _ in DEPTS]
    dept_w = [w for _, w in DEPTS]
    dept_picks = np.random.choice(dept_names, size=N_EMPLOYEES, p=np.array(dept_w) / sum(dept_w))
    dept_id_map = {n: i + 1 for i, n in enumerate(dept_names)}

    # Tenure — joining dates skewed toward recent (most hires in last 5 years)
    days_tenure = np.random.exponential(scale=1500, size=N_EMPLOYEES).astype(int)
    days_tenure = np.clip(days_tenure, 30, 365 * 25)
    joining = [ANCHOR - timedelta(days=int(d)) for d in days_tenure]

    # Attrition: 12% have dateleft (some time between joining+90d and ANCHOR)
    left_mask = np.random.rand(N_EMPLOYEES) < PCT_LEFT
    dateleft = []
    working = []
    for i, j in enumerate(joining):
        if left_mask[i]:
            after = max((ANCHOR - j).days - 30, 90)
            d = j + timedelta(days=random.randint(90, after))
            dateleft.append(d)
            working.append(-1)
        else:
            dateleft.append(pd.NaT)
            working.append(0)
    dateleft_s = pd.Series(dateleft)
    joining_s = pd.Series(joining)

    # Manager assignment: each non-manager points to a random manager (still active)
    mgr_ids = ids[is_mgr]
    managerid = np.where(
        is_mgr,
        0,  # managers don't have a manager in this dataset (matches source)
        np.random.choice(mgr_ids, size=N_EMPLOYEES),
    )

    names = [fake.name() for _ in range(N_EMPLOYEES)]
    genders = np.random.choice(["M", "F"], size=N_EMPLOYEES, p=[0.72, 0.28])

    df = pd.DataFrame({
        "employeename":                names,
        "designation":                 designations,
        "joiningdate":                 fmt_date(joining_s),
        "dateleft":                    fmt_date(dateleft_s),
        "working":                     working,
        "employeeid":                  ids,
        "prefrence":                   np.random.randint(0, 3, size=N_EMPLOYEES),
        "managerid":                   managerid,
        "iil_user_id":                 ids,                       # same value space — joins on either work
        "fk_iil_dept_id":              [dept_id_map[d] for d in dept_picks],
        "iil_dept_name":               dept_picks,
        "fk_iil_subdept_id":           np.random.randint(1, 30, size=N_EMPLOYEES),
        "iil_subdept_name":            [f"{d} Sub-{random.randint(1, 5)}" for d in dept_picks],
        "fk_iil_designation_id":       np.random.randint(1, 50, size=N_EMPLOYEES),
        "iil_designation_name":        designations,
        "fk_iil_func_area_id":         np.random.randint(1, 20, size=N_EMPLOYEES),
        "iil_func_area_name":          np.random.choice(["Sales", "Pre-Sales", "Account Mgmt", "Onboarding"], size=N_EMPLOYEES),
        "employee_role":               np.where(is_mgr, "MANAGER", "EXECUTIVE"),
        "fk_iil_comp_location_id":     np.random.randint(1, 25, size=N_EMPLOYEES),
        "ispool":                      np.random.choice([0, 1], size=N_EMPLOYEES, p=[0.95, 0.05]),
        "fk_iil_vertical_id":          fk_vert,
        "fk_iil_sub_vertical_id":      np.random.randint(1, 200, size=N_EMPLOYEES),
        "fk_iil_egroup_id":            np.random.randint(1, 50, size=N_EMPLOYEES),
        "employee_mod_date":           fmt_date(pd.Series([ANCHOR - timedelta(days=random.randint(0, 365)) for _ in range(N_EMPLOYEES)])),
        "fk_iil_partner_id":           pd.NA,
        "partner_employee_id":         pd.NA,
        "employee_gender":             genders,
        "fk_buddy_employee_id":        pd.NA,
        "fk_employee_master_id":       ids,
        "employee_updated_date":       fmt_date(pd.Series([ANCHOR - timedelta(days=random.randint(0, 365)) for _ in range(N_EMPLOYEES)])),
        "employee_updated_by":         np.random.choice(mgr_ids, size=N_EMPLOYEES),
        "employee_updated_by_screen":  "HR Portal",
        "fk_c2c_vendor_id":            pd.NA,
        "enable_inhouse_c2c":          np.random.choice([0, 1], size=N_EMPLOYEES, p=[0.85, 0.15]),
        "intern_date_left":            pd.NA,
        "intern_joining_date":         pd.NA,
        "ilead_enrollment_year":       np.random.choice([0, 2022, 2023, 2024], size=N_EMPLOYEES, p=[0.7, 0.1, 0.1, 0.1]),
        "ilead_duration":              0,
        "employee_grade":              np.random.choice(["E1", "E2", "E3", "E4", "M1", "M2"], size=N_EMPLOYEES),
    })
    return df


# ---------------------------------------------------------------------------
# 3. Companies — shared pool, ids 1..N_COMPANIES
# ---------------------------------------------------------------------------

def make_company_pool() -> np.ndarray:
    return np.arange(1, N_COMPANIES + 1)


# ---------------------------------------------------------------------------
# 4. Per-rep activity weights (long-tail)
# ---------------------------------------------------------------------------

def make_activity_weights(emp_ids: np.ndarray) -> np.ndarray:
    """Pareto-ish: top reps drive most activity."""
    raw = np.random.pareto(a=1.5, size=len(emp_ids)) + 0.1
    return raw / raw.sum()


# ---------------------------------------------------------------------------
# 5. Calls
# ---------------------------------------------------------------------------

def make_calls(emp: pd.DataFrame, companies: np.ndarray) -> pd.DataFrame:
    active_emp = emp[emp.working == 0]
    emp_ids = active_emp.employeeid.values
    emp_vert = dict(zip(active_emp.employeeid, active_emp.fk_iil_vertical_id))
    weights = make_activity_weights(emp_ids)

    callers = np.random.choice(emp_ids, size=N_CALLS, p=weights)
    company = np.random.choice(companies, size=N_CALLS)
    dates = business_day_skew(N_CALLS)
    dates_s = pd.Series(dates)

    # Result: 55% NaN (no answer), 22% =1 (connected), 21% =2 (missed), 2% =3 (busy)
    result = categorical_draw(N_CALLS, [np.nan, 1, 2, 3], [0.55, 0.22, 0.21, 0.02])
    # Duration: only set for result=1 (connected) — log-normal 30..900s
    duration = np.where(
        result == 1,
        np.clip(np.random.lognormal(mean=5.2, sigma=0.7, size=N_CALLS), 30, 900).round(),
        np.nan,
    )

    purpose = categorical_draw(N_CALLS, [np.nan, 6, 58, 59, 60, 44], [0.55, 0.20, 0.07, 0.05, 0.09, 0.04])

    df = pd.DataFrame({
        "sts_dsr_call_id":              np.arange(1, N_CALLS + 1),
        "sts_dsr_call_entrydate":       fmt_date(dates_s),
        "sts_dsr_call_purpose":         purpose,
        "sts_dsr_call_result":          result,
        "sts_dsr_call_feedback":        pd.NA,
        "sts_dsr_app_with":             pd.NA,
        "sts_dsr_app_date":             pd.NA,
        "sts_dsr_app_time":             pd.NA,
        "sts_dsr_call_by":              callers,
        "sts_dsr_app_status":           pd.NA,
        "fk_sts_dsr_meeting_id":        pd.NA,  # filled after meetings exist
        "fk_sts_company_id":            company,
        "sts_dsr_call_by_func_area_id": np.random.randint(1, 20, size=N_CALLS),
        "reschedule_call_id":           pd.NA,
        "checklist_status":             pd.NA,
        "sts_dsr_satisfaction_status":  pd.NA,
        "sts_dsr_nonsatisfaction_type": pd.NA,
        "sts_dsr_call_status":          pd.NA,
        "sts_dsr_call_decision_flag":   np.random.choice(["Y", "N", None], size=N_CALLS, p=[0.4, 0.1, 0.5]),
        "service_name":                 np.random.choice(SERVICES, size=N_CALLS),
        "bl_call_status":               pd.NA,
        "bl_call_result":               pd.NA,
        "fk_sts_comp_child_id":         np.random.randint(1, 50, size=N_CALLS),
        "updateed_through":             np.random.choice([1, 2, 3], size=N_CALLS, p=[0.7, 0.2, 0.1]),
        "call_duration":                duration,
        "presentation_status":          pd.NA,
        "fk_custtype_id":               np.random.randint(1, 5, size=N_CALLS),
        "sts_dsr_mod_date":             fmt_date(dates_s + pd.Timedelta(minutes=5)),
        "call_result_subdisposition_id":pd.NA,
        "call_recording_reminder":      pd.NA,
        "fk_gst_disposition_id":        pd.NA,
        "video_meet_code":              pd.NA,
        "video_meet_eventid":           pd.NA,
        "sts_dsr_call_mgr_status":      pd.NA,
        "sts_dsr_call_mgr_lead_date":   pd.NA,
        "sts_dsr_call_mgr_id":          pd.NA,
        "sts_dsr_call_mgr_review_date": pd.NA,
        "sts_dsr_mgr_prospect_status":  pd.NA,
        "fk_sts_dsr_feedback_master_id":pd.NA,
        "fk_iil_vertical_id":           [emp_vert[c] for c in callers],
        "fk_whatsapp_message_id":       pd.NA,
        "auto_appointment_scheduled":   pd.NA,
        "ucid":                         pd.NA,
    })
    return df


# ---------------------------------------------------------------------------
# 6. Meetings
# ---------------------------------------------------------------------------

def make_meetings(emp: pd.DataFrame, companies: np.ndarray, calls: pd.DataFrame) -> pd.DataFrame:
    active_emp = emp[emp.working == 0]
    mgr_ids = emp[emp.employee_role == "MANAGER"].employeeid.values
    emp_ids = active_emp.employeeid.values
    weights = make_activity_weights(emp_ids)

    meeters = np.random.choice(emp_ids, size=N_MEETINGS, p=weights)
    company = np.random.choice(companies, size=N_MEETINGS)

    # ~30% of meetings originate from a call (with same company, recent)
    call_link = pd.Series([pd.NA] * N_MEETINGS, dtype="object")
    link_idx = np.random.choice(N_MEETINGS, size=int(N_MEETINGS * 0.3), replace=False)
    for i in link_idx:
        call_link.iat[i] = int(np.random.choice(calls.sts_dsr_call_id.values))
    # Re-align meeting company FK to the linked call's company FK
    company_aligned = company.copy()
    for i in link_idx:
        if not pd.isna(call_link.iat[i]):
            call_row = calls[calls.sts_dsr_call_id == call_link.iat[i]]
            if not call_row.empty:
                company_aligned[i] = int(call_row.fk_sts_company_id.iat[0])

    dates = business_day_skew(N_MEETINGS)
    dates_s = pd.Series(dates)

    # Status distributions from source
    verify = categorical_draw(N_MEETINGS, [0, 1, 9, 2, np.nan], [0.43, 0.36, 0.19, 0.02, 0.004])
    mode = categorical_draw(N_MEETINGS, [0, 1], [0.80, 0.20])
    withmgr = categorical_draw(N_MEETINGS, [0, 2, np.nan], [0.72, 0.27, 0.01])
    purpose = categorical_draw(N_MEETINGS, [58, 59, 60, 30, 6, 31, 13, np.nan],
                                [0.21, 0.30, 0.32, 0.14, 0.006, 0.003, 0.002, 0.01])

    # withmgr_employee_id: only populated when withmgr==2
    withmgr_emp_id = np.where(withmgr == 2, np.random.choice(mgr_ids, size=N_MEETINGS), pd.NA)

    # Virtual meeting durations
    video_dur = np.where(
        mode == 1,
        np.clip(np.random.lognormal(mean=6.8, sigma=0.6, size=N_MEETINGS), 300, 7200).round(),
        0,
    )
    no_part = np.where(mode == 1, np.random.choice([2, 3, 4, 5, 6, 8], size=N_MEETINGS), 0)

    df = pd.DataFrame({
        "sts_dsr_meeting_id":             np.arange(1, N_MEETINGS + 1),
        "sts_dsr_meeting_entrydate":      fmt_date(dates_s),
        "sts_dsr_meeting_date":           fmt_date(dates_s),
        "sts_dsr_meeting_result":         categorical_draw(N_MEETINGS, [1, 2, 3, 4, np.nan], [0.30, 0.25, 0.15, 0.10, 0.20]),
        "sts_dsr_meeting_by":             meeters,
        "fk_sts_dsr_call_id":             call_link,
        "fk_sts_company_id":              company_aligned,
        "service_name":                   np.random.choice(SERVICES, size=N_MEETINGS),
        "sts_dsr_meeting_purpose":        purpose,
        "sts_dsr_meeting_by_funcarea_id": np.random.randint(1, 20, size=N_MEETINGS),
        "withmgr_or_alone":               withmgr,
        "withmgr_employee_id":            withmgr_emp_id,
        "withmgr_func_area_id":           np.where(withmgr == 2, np.random.randint(1, 20, size=N_MEETINGS), pd.NA),
        "sts_dsr_service_type":           np.random.randint(1, 8, size=N_MEETINGS),
        "sts_dsr_meeting_status":         categorical_draw(N_MEETINGS, [1, 2, 3], [0.85, 0.10, 0.05]),
        "sts_dsr_meeting_verify_reason":  pd.NA,
        "sts_dsr_meeting_verify_date":    pd.NA,
        "signoff_status":                 np.random.choice([0, 1, 2], size=N_MEETINGS, p=[0.6, 0.3, 0.1]),
        "sts_dsr_meeting_updated_ip":     pd.NA,
        "sts_dsr_meeting_updated_office": np.random.randint(1, 25, size=N_MEETINGS),
        "fk_sts_comp_child_id":           np.random.randint(1, 50, size=N_MEETINGS),
        "updateed_through":               np.random.choice([1, 2, 3], size=N_MEETINGS, p=[0.7, 0.2, 0.1]),
        "sts_dsr_meet_mod_date":          fmt_date(dates_s + pd.Timedelta(hours=1)),
        "sts_dsr_meeting_verify_status":  verify,
        "sts_dsr_meeting_mode":           mode,
        "virtual_meet_start_time":        pd.NA,
        "virtual_meet_end_time":          pd.NA,
        "virtual_meet_screen_share_time": np.where(mode == 1, video_dur * np.random.uniform(0.1, 0.7, N_MEETINGS), 0),
        "no_of_participants":             no_part,
        "video_meet_duration_sec":        video_dur,
        "fk_sts_dsr_auth_id":             np.random.randint(1, 1000, size=N_MEETINGS),
        "sts_dsr_meet_longitude":         np.round(np.random.uniform(72.5, 88.5, N_MEETINGS), 6),
        "sts_dsr_meet_latitude":          np.round(np.random.uniform(11.0, 30.5, N_MEETINGS), 6),
    })
    return df


# ---------------------------------------------------------------------------
# 7. Sales
# ---------------------------------------------------------------------------

def make_sales(emp: pd.DataFrame, companies: np.ndarray) -> pd.DataFrame:
    active_emp = emp[emp.working == 0]
    mgr_ids = emp[emp.employee_role == "MANAGER"].employeeid.values
    emp_ids = active_emp.employeeid.values
    weights = make_activity_weights(emp_ids)

    sellers = np.random.choice(emp_ids, size=N_SALES, p=weights)
    company = np.random.choice(companies, size=N_SALES)
    dates = business_day_skew(N_SALES)
    dates_s = pd.Series(dates)

    # Price — log-normal, median ~35k, range 5k..500k
    price = np.clip(np.random.lognormal(mean=10.5, sigma=0.9, size=N_SALES), 5000, 500000).round()

    # Status distribution from source (47/31/9/7/5/1)
    status = categorical_draw(N_SALES, [2, 8, 9, 1, 3, 7], [0.475, 0.308, 0.087, 0.072, 0.047, 0.011])
    decision_flag = np.full(N_SALES, "Y")  # 100% Y in source

    # bm_prospect_status — populated this time
    bm_status = categorical_draw(N_SALES, ["hot", "warm", "cold", None], [0.15, 0.25, 0.30, 0.30])

    # Approval status: ~30% approved, rest pending (NULL)
    approval = np.where(np.random.rand(N_SALES) < 0.3, 1, np.nan)

    # hot_approved_by_bm only set when prospect is hot
    hot_appr = np.where(bm_status == "hot",
                        np.random.choice(mgr_ids, size=N_SALES),
                        pd.NA)

    bm_id = np.random.choice(mgr_ids, size=N_SALES)
    rm_id = np.random.choice(mgr_ids, size=N_SALES)
    zm_id = np.random.choice(mgr_ids, size=N_SALES)

    df = pd.DataFrame({
        "fk_sts_company_id":               company,
        "sts_dsr_sales_by":                sellers,
        "sts_dsr_sales_entrydate":         fmt_date(dates_s),
        "sts_dsr_sales_date":              fmt_date(dates_s),
        "sts_dsr_sales_type":              np.random.choice([1, 2, 3], size=N_SALES, p=[0.6, 0.3, 0.1]),
        "sts_dsr_sales_source":            np.random.choice([1, 2, 3, 4], size=N_SALES),
        "sts_dsr_sales_by_funcarea_id":    np.random.randint(1, 20, size=N_SALES),
        "withmgr_or_alone":                categorical_draw(N_SALES, [0, 2, np.nan], [0.7, 0.28, 0.02]),
        "withmgr_employee_id":             np.random.choice(mgr_ids, size=N_SALES),
        "withmgr_func_area_id":            np.random.randint(1, 20, size=N_SALES),
        "sts_dsr_sales_status":            status,
        "sts_dsr_sales_meetingwith":       pd.NA,
        "sts_dsr_sales_price":             price,
        "sts_dsr_sales_presence":          np.random.choice([0, 1], size=N_SALES, p=[0.3, 0.7]),
        "sts_dsr_sales_decision_flag":     decision_flag,
        "sts_dsr_sales_mgr_status":        pd.NA,
        "mgr_status_changed_by":           pd.NA,
        "mgr_status_changed_date":         pd.NA,
        "sts_sales_mgr_lead_date":         pd.NA,
        "sts_sales_mgr_lead_time":         pd.NA,
        "sts_dsr_sales_freelist_status":   pd.NA,
        "sts_dsr_sales_biztype_ids":       pd.NA,
        "fk_proforma_id":                  pd.NA,
        "fk_ar_recpt_id":                  pd.NA,
        "sts_dsr_sales_assign_to":         np.random.choice(emp_ids, size=N_SALES),
        "bm_prospect_status":              bm_status,
        "sts_dsr_sales_id":                np.arange(1, N_SALES + 1),
        "dsr_mgr_id":                      bm_id,
        "dsr_emp_trail":                   pd.NA,
        "dsr_location_id":                 np.random.randint(1, 25, size=N_SALES),
        "bm_id":                           bm_id,
        "dsr_entrydate_nsd_report":        fmt_date(dates_s),
        "sts_deleted":                     0,
        "rm_id":                           rm_id,
        "zm_id":                           zm_id,
        "live_emp_trail":                  pd.NA,
        "sts_dsr_sales_updated_ip":        pd.NA,
        "sts_dsr_sales_updated_office":    np.random.randint(1, 25, size=N_SALES),
        "hot_approved_by_bm":              hot_appr,
        "hot_approved_by_bm_date":         pd.NA,
        "bm_status_changed_by":            pd.NA,
        "bm_status_changed_date":          pd.NA,
        "updateed_through":                np.random.choice([1, 2, 3], size=N_SALES, p=[0.7, 0.2, 0.1]),
        "fk_custtype_id":                  np.random.randint(1, 5, size=N_SALES),
        "sts_dsr_meet_latitude":           np.round(np.random.uniform(11.0, 30.5, N_SALES), 6),
        "sts_dsr_meet_longitude":          np.round(np.random.uniform(72.5, 88.5, N_SALES), 6),
        "sts_dsr_sales_approval_status":   approval,
        "sts_dsr_sales_approval_date":     pd.NA,
        "sts_dsr_sales_approval_by":       pd.NA,
        "fk_sts_dsr_rejection_id":         pd.NA,
        "app_installed_date":              fmt_date(dates_s - pd.Timedelta(days=5)),
        "app_tp":                          pd.NA,
        "brochure_collected_date":         fmt_date(dates_s - pd.Timedelta(days=2)),
        "brochure_status":                 np.random.choice([0, 1], size=N_SALES, p=[0.5, 0.5]),
        "brochure_tp":                     pd.NA,
        "product_approved_date":           pd.NA,
        "total_products_counts":           np.random.poisson(lam=4, size=N_SALES),
        "approved_photo_product_counts":   np.random.poisson(lam=2, size=N_SALES),
        "rejected_photo_product_counts":   np.random.poisson(lam=1, size=N_SALES),
        "prod_with_price_cnt":             np.random.poisson(lam=3, size=N_SALES),
        "sts_dsr_sales_mod_date":          fmt_date(dates_s + pd.Timedelta(hours=2)),
        "sts_dsr_location_accuracy":       np.round(np.random.uniform(5, 50, N_SALES), 2),
        "low_quality_prod_count":          np.random.poisson(lam=1, size=N_SALES),
        "vc_treasure_point":               pd.NA,
        "fk_sts_dsr_feedback_master_id":   pd.NA,
        "trainee_id":                      pd.NA,
        "fk_iil_vertical_id":              [emp[emp.employeeid == s].fk_iil_vertical_id.iat[0] for s in sellers],
        "sts_dsr_sales_end_date":          fmt_date(dates_s + pd.Timedelta(days=365)),
        "fk_sts_dsr_auth_id":              np.random.randint(1, 1000, size=N_SALES),
    })
    return df


# ---------------------------------------------------------------------------
# 8. Verticals HOD wiring (after we know which managers exist)
# ---------------------------------------------------------------------------

def assign_vertical_hods(verticals: pd.DataFrame, emp: pd.DataFrame) -> pd.DataFrame:
    mgr_ids = emp[emp.employee_role == "MANAGER"].employeeid.values
    # Assign a manager as HOD to each ACTIVE vertical (the ones employees actually live in)
    active = emp.fk_iil_vertical_id.unique()
    verticals = verticals.copy()
    verticals["iil_vertical_hod_id"] = verticals["iil_vertical_id"].map(
        lambda v: int(np.random.choice(mgr_ids)) if v in active else None
    )
    return verticals


# ---------------------------------------------------------------------------
# 9. DB drop + reload
# ---------------------------------------------------------------------------

def drop_and_reload(out_dir: Path) -> None:
    from claude_agent.db import engine
    # Bust the cached read-only engine (only matters if module already imported)
    engine.cache_clear()

    eng = engine()
    print("\n[*] Dropping old tables…")
    with eng.begin() as conn:
        conn.execute(text(
            "DROP TABLE IF EXISTS sts_dsr_call, sts_dsr_meeting, sts_dsr_sales, "
            "employee, iil_vertical CASCADE"
        ))
    print("    done.")

    # Use the existing ingest pipeline (handles type coercion the same way)
    import importlib.util
    spec = importlib.util.spec_from_file_location("ingest_local", ROOT / "ingest.py")
    ingest_mod = importlib.util.module_from_spec(spec)
    # ingest.py looks at ROOT / "data" — temporarily symlink data_synth there
    orig_data = ROOT / "data"
    backup = ROOT / "data.bak.symlink"
    if orig_data.is_symlink() or orig_data.exists():
        if backup.exists():
            backup.unlink()
        orig_data.rename(backup)
    orig_data.symlink_to(out_dir)
    print(f"    ./data → {out_dir}")
    try:
        spec.loader.exec_module(ingest_mod)
        ingest_mod.main()
    finally:
        # Restore the original symlink so the user can still find their source
        orig_data.unlink()
        if backup.exists():
            backup.rename(orig_data)


# ---------------------------------------------------------------------------
# 10. Verification
# ---------------------------------------------------------------------------

def verify() -> None:
    from claude_agent.db import engine
    engine.cache_clear()
    eng = engine()
    print("\n[*] Verifying referential integrity:")
    queries = {
        "meeting → employee join":      "SELECT COUNT(*) FROM sts_dsr_meeting m JOIN employee e ON e.employeeid = m.sts_dsr_meeting_by",
        "call → employee join":          "SELECT COUNT(*) FROM sts_dsr_call c JOIN employee e ON e.employeeid = c.sts_dsr_call_by",
        "sales → employee join":         "SELECT COUNT(*) FROM sts_dsr_sales s JOIN employee e ON e.employeeid = s.sts_dsr_sales_by",
        "employee → vertical":           "SELECT COUNT(*) FROM employee e JOIN iil_vertical v ON v.iil_vertical_id = e.fk_iil_vertical_id",
        "meeting → call":                "SELECT COUNT(*) FROM sts_dsr_meeting m JOIN sts_dsr_call c ON c.sts_dsr_call_id = m.fk_sts_dsr_call_id WHERE m.fk_sts_dsr_call_id IS NOT NULL",
        "meeting ↔ sales via company":   "SELECT COUNT(*) FROM sts_dsr_meeting m JOIN sts_dsr_sales s ON s.fk_sts_company_id = m.fk_sts_company_id",
        "joint visits (withmgr=2)":      "SELECT COUNT(*) FROM sts_dsr_meeting WHERE withmgr_or_alone = 2",
        "verified meets":                "SELECT COUNT(*) FROM sts_dsr_meeting WHERE sts_dsr_meeting_verify_status = 1",
        "hot leads":                     "SELECT COUNT(*) FROM sts_dsr_sales WHERE bm_prospect_status = 'hot'",
        "active employees":              "SELECT COUNT(*) FROM employee WHERE dateleft IS NULL",
        "calls in last 7d":              "SELECT COUNT(*) FROM sts_dsr_call WHERE sts_dsr_call_entrydate >= NOW() - INTERVAL '7 days'",
        "calls in last 30d":             "SELECT COUNT(*) FROM sts_dsr_call WHERE sts_dsr_call_entrydate >= NOW() - INTERVAL '30 days'",
    }
    with eng.connect() as conn:
        for name, q in queries.items():
            n = conn.execute(text(q)).scalar()
            print(f"    {name:35s} = {n}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--no-load", action="store_true", help="Generate CSVs only; skip DB reload")
    args = p.parse_args()

    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    OUT_DIR.mkdir(parents=True)
    print(f"[*] Generating CSVs to {OUT_DIR}")

    verticals = make_verticals()
    employees = make_employees(verticals)
    verticals = assign_vertical_hods(verticals, employees)
    companies = make_company_pool()
    calls = make_calls(employees, companies)
    meetings = make_meetings(employees, companies, calls)
    sales = make_sales(employees, companies)

    employees.to_csv(OUT_DIR / "employee.csv", index=False)
    verticals.to_csv(OUT_DIR / "iil_vertical.csv", index=False)
    calls.to_csv(OUT_DIR / "sts_dsr_call.csv", index=False)
    meetings.to_csv(OUT_DIR / "sts_dsr_meeting.csv", index=False)
    sales.to_csv(OUT_DIR / "sts_dsr_sales.csv", index=False)
    print(f"    employee.csv       rows={len(employees)}")
    print(f"    iil_vertical.csv   rows={len(verticals)}")
    print(f"    sts_dsr_call.csv   rows={len(calls)}")
    print(f"    sts_dsr_meeting.csv rows={len(meetings)}")
    print(f"    sts_dsr_sales.csv  rows={len(sales)}")

    if args.no_load:
        print("\n[*] --no-load given; skipping DB reload.")
        return 0

    drop_and_reload(OUT_DIR)
    verify()
    print("\n[✓] Synthetic data generated, loaded, and verified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

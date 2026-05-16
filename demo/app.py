"""Scout — Autonomous Data Analyst · Streamlit UI."""
from __future__ import annotations

import re
from pathlib import Path
import streamlit as st
import pandas as pd
import plotly.express as px
from runner import answer as _run_answer, visualize as _run_visualize

# ── Page config ────────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Scout — Data Analyst",
    page_icon="🔬",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Design System ──────────────────────────────────────────────────────────────
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap');

:root {
  --bg:       #0e0e22;
  --bg-card:  #171730;
  --bg-card2: #1d1d3c;
  --indigo:   #818cf8;
  --purple:   #a78bfa;
  --teal:     #22d3ee;
  --green:    #34d399;
  --amber:    #fbbf24;
  --red:      #f87171;
  --text:     #eeeef8;
  --text2:    #c0c0d8;
  --muted:    #9898b8;
  --border:   rgba(129,140,248,0.22);
  --glow:     0 0 28px rgba(129,140,248,0.2);
}

*, *::before, *::after { box-sizing: border-box; }

.stApp {
  background: var(--bg) !important;
  font-family: 'Inter', sans-serif !important;
}

/* ── Hide Streamlit chrome ── */
#MainMenu, footer { visibility: hidden !important; }
header[data-testid="stHeader"] { display: none !important; }
.stDeployButton, [data-testid="stToolbar"] { display: none !important; }

/* ── Fixed header height compensation ── */
.main .block-container {
  padding-top: 4.5rem !important;
  padding-left: 2rem !important;
  padding-right: 2rem !important;
  padding-bottom: 3rem !important;
  max-width: 1120px !important;
  margin: 0 auto !important;
}

/* ── Sidebar ── */
[data-testid="stSidebar"] {
  background: linear-gradient(180deg, #10103a 0%, #0e0e2a 100%) !important;
  border-right: 1px solid var(--border) !important;
}
[data-testid="stSidebar"] > div:first-child {
  padding: 3.8rem 1rem 1.5rem !important;
}

/* ── Fixed top bar ── */
.scout-bar {
  position: fixed;
  top: 0; left: 0; right: 0;
  height: 52px;
  background: rgba(14,14,34,0.96);
  backdrop-filter: blur(18px);
  -webkit-backdrop-filter: blur(18px);
  border-bottom: 1px solid rgba(129,140,248,0.2);
  display: flex;
  align-items: center;
  padding: 0 1.6rem;
  gap: 0.75rem;
  z-index: 9999;
}
.scout-bar-logo {
  width: 32px; height: 32px; border-radius: 8px; flex-shrink: 0;
  background: linear-gradient(135deg, #6366f1, #8b5cf6);
  display: flex; align-items: center; justify-content: center;
  font-size: 1rem;
  box-shadow: 0 0 14px rgba(99,102,241,0.5);
  animation: logoPulse 3s ease-in-out infinite;
}
@keyframes logoPulse {
  0%,100% { box-shadow: 0 0 14px rgba(99,102,241,0.45); }
  50%      { box-shadow: 0 0 26px rgba(139,92,246,0.7);  }
}
.scout-bar-name {
  font-size: 1rem; font-weight: 800;
  background: linear-gradient(135deg, #a5b4fc, #c4b5fd);
  -webkit-background-clip: text; -webkit-text-fill-color: transparent;
  background-clip: text;
  letter-spacing: 0.01em;
}
.scout-bar-tag {
  font-size: 0.68rem; color: var(--muted);
  border-left: 1px solid rgba(129,140,248,0.2);
  padding-left: 0.75rem; margin-left: 0.1rem;
  font-weight: 400;
}
.scout-bar-live {
  margin-left: auto;
  display: flex; align-items: center; gap: 0.4rem;
  font-size: 0.68rem; font-weight: 600; color: var(--green);
}
.scout-bar-dot {
  width: 6px; height: 6px; background: var(--green); border-radius: 50%;
  animation: blink 1.6s ease-in-out infinite;
}
@keyframes blink { 0%,100%{opacity:1} 50%{opacity:0.2} }

/* ── Sidebar brand ── */
.sb-brand {
  display: flex; align-items: center; gap: 0.7rem;
  margin-bottom: 1.4rem; padding-bottom: 1.1rem;
  border-bottom: 1px solid var(--border);
}
.sb-orb {
  width: 38px; height: 38px; border-radius: 10px; flex-shrink: 0;
  background: linear-gradient(135deg, #6366f1, #8b5cf6);
  display: flex; align-items: center; justify-content: center; font-size: 1.1rem;
  box-shadow: 0 0 16px rgba(99,102,241,0.45);
}
.sb-brand h3 { margin: 0; font-size: 1rem; font-weight: 800; color: #c4b5fd; }
.sb-brand p  { margin: 0; font-size: 0.68rem; color: var(--muted); }

/* ── Pipeline ── */
.pl-hd {
  font-size: 0.64rem; font-weight: 700; letter-spacing: 0.12em;
  text-transform: uppercase; color: var(--muted); margin: 0 0 0.55rem;
}
.pl-step {
  display: flex; align-items: center; gap: 0.5rem;
  padding: 0.38rem 0.6rem; margin-bottom: 0.24rem;
  border-radius: 7px; border: 1px solid transparent;
  background: rgba(255,255,255,0.025);
  font-size: 0.77rem; color: #a0a0c0;
  transition: all 0.18s ease; cursor: default;
}
.pl-step:hover {
  background: rgba(129,140,248,0.1);
  border-color: rgba(129,140,248,0.22);
  color: #c4b5fd;
}
.pl-num {
  width: 18px; height: 18px; border-radius: 50%; flex-shrink: 0;
  background: rgba(129,140,248,0.12); border: 1px solid rgba(129,140,248,0.3);
  display: flex; align-items: center; justify-content: center;
  font-size: 0.6rem; font-weight: 700; color: #a5b4fc;
}
.pl-name { flex: 1; font-weight: 500; }
.pl-tag {
  font-size: 0.6rem; color: #555575;
  background: rgba(255,255,255,0.03);
  border-radius: 4px; padding: 0.06rem 0.3rem;
}

/* ── Buttons ── */
.stButton > button {
  background: rgba(129,140,248,0.07) !important;
  border: 1px solid rgba(129,140,248,0.22) !important;
  color: #c4b5fd !important;
  border-radius: 8px !important;
  font-family: 'Inter', sans-serif !important;
  font-size: 0.78rem !important;
  font-weight: 500 !important;
  transition: all 0.2s ease !important;
  text-align: left !important;
  line-height: 1.35 !important;
}
.stButton > button:hover {
  background: rgba(129,140,248,0.15) !important;
  border-color: rgba(129,140,248,0.45) !important;
  color: #e8e8ff !important;
  box-shadow: 0 0 18px rgba(129,140,248,0.2) !important;
  transform: translateY(-1px) !important;
}
.stButton > button:active { transform: translateY(0) !important; }

/* ── Hero ── */
.hero {
  position: relative; overflow: hidden;
  background: linear-gradient(135deg, #13133a 0%, #181858 55%, #13133a 100%);
  border: 1px solid rgba(129,140,248,0.25);
  border-radius: 16px; padding: 1.75rem 2.25rem;
  margin-bottom: 1.5rem;
}
.hero::before {
  content: ''; position: absolute; inset: 0; pointer-events: none;
  background: radial-gradient(ellipse 80% 55% at 50% -5%,
    rgba(129,140,248,0.16) 0%, transparent 70%);
}
.hero::after {
  content: ''; position: absolute; top:-60%; left:-20%;
  width: 140%; height: 180%; pointer-events: none;
  background: conic-gradient(from 0deg at 50% 50%,
    transparent 0deg, rgba(129,140,248,0.04) 60deg,
    transparent 120deg, rgba(167,139,250,0.03) 210deg, transparent 270deg);
  animation: heroSpin 16s linear infinite;
}
@keyframes heroSpin { to { transform: rotate(360deg); } }

.hero-kicker {
  display: inline-flex; align-items: center; gap: 0.4rem;
  background: rgba(52,211,153,0.1); border: 1px solid rgba(52,211,153,0.25);
  border-radius: 20px; padding: 0.2rem 0.65rem;
  font-size: 0.66rem; font-weight: 600; color: #6ee7b7;
  margin-bottom: 0.75rem; position: relative; z-index: 1;
}
.hero-kicker-dot {
  width: 5px; height: 5px; background: #34d399;
  border-radius: 50%; animation: blink 1.6s ease-in-out infinite;
}
.hero h1 {
  font-size: 1.85rem; font-weight: 800; margin: 0 0 0.35rem;
  background: linear-gradient(135deg, #c7d2fe 0%, #ddd6fe 45%, #a5f3fc 100%);
  -webkit-background-clip: text; -webkit-text-fill-color: transparent;
  background-clip: text; position: relative; z-index: 1;
}
.hero p {
  font-size: 0.88rem; color: #9090b8; margin: 0; position: relative; z-index: 1;
}

/* ── Chat messages ── */
[data-testid="stChatMessage"] {
  background: var(--bg-card) !important;
  border: 1px solid var(--border) !important;
  border-radius: 14px !important;
  padding: 1rem 1.3rem !important;
  margin-bottom: 0.7rem !important;
  box-shadow: 0 2px 24px rgba(0,0,0,0.35) !important;
  animation: slideUp 0.3s ease !important;
  transition: border-color 0.2s !important;
}
[data-testid="stChatMessage"]:hover {
  border-color: rgba(129,140,248,0.3) !important;
}
@keyframes slideUp {
  from { opacity: 0; transform: translateY(10px); }
  to   { opacity: 1; transform: translateY(0); }
}

[data-testid="stChatInput"] textarea {
  background: var(--bg-card2) !important;
  border: 1px solid rgba(129,140,248,0.25) !important;
  border-radius: 12px !important;
  color: var(--text) !important;
  font-family: 'Inter', sans-serif !important;
  font-size: 0.92rem !important;
  transition: border-color 0.2s, box-shadow 0.2s !important;
}
[data-testid="stChatInput"] textarea:focus {
  border-color: var(--indigo) !important;
  box-shadow: 0 0 0 3px rgba(129,140,248,0.12) !important;
}

/* ── Answer card ── */
.ans-card {
  background: linear-gradient(135deg,
    rgba(129,140,248,0.08) 0%, rgba(167,139,250,0.06) 100%);
  border: 1px solid rgba(129,140,248,0.28);
  border-radius: 12px; padding: 1.2rem 1.5rem; margin-bottom: 0.9rem;
  animation: slideUp 0.32s ease;
}
.ans-label {
  font-size: 0.64rem; font-weight: 700; letter-spacing: 0.12em;
  text-transform: uppercase; color: #818cf8; margin-bottom: 0.5rem;
  display: flex; align-items: center; gap: 0.35rem;
}
.ans-text {
  font-size: 1.18rem; font-weight: 600; color: #f1f1fa; line-height: 1.5;
}

/* Metric pills */
.pills { display: flex; gap: 0.4rem; margin: 0.75rem 0; flex-wrap: wrap; }
.pill {
  display: inline-flex; align-items: center; gap: 0.28rem;
  padding: 0.28rem 0.7rem; border-radius: 20px;
  font-size: 0.72rem; font-weight: 600; border: 1px solid;
}
.pill-g { background: rgba(52,211,153,0.1); border-color: rgba(52,211,153,0.3); color: #6ee7b7; }
.pill-a { background: rgba(251,191,36,0.1); border-color: rgba(251,191,36,0.3); color: #fde68a; }
.pill-b { background: rgba(129,140,248,0.1); border-color: rgba(129,140,248,0.3); color: #c7d2fe; }
.pill-r { background: rgba(248,113,113,0.1); border-color: rgba(248,113,113,0.3); color: #fca5a5; }

/* ── Blocked card ── */
.blocked-card {
  background: rgba(248,113,113,0.06);
  border: 1px solid rgba(248,113,113,0.28);
  border-radius: 12px; padding: 1.2rem 1.5rem;
  animation: slideUp 0.32s ease;
}
.blocked-title {
  font-size: 1rem; font-weight: 700; color: #f87171; margin-bottom: 0.4rem;
}
.blocked-msg {
  font-size: 0.9rem; color: #e0e0f0; margin-bottom: 0.9rem; line-height: 1.5;
}
.blocked-hint {
  font-size: 0.72rem; font-weight: 600; letter-spacing: 0.08em;
  text-transform: uppercase; color: var(--muted); margin-bottom: 0.55rem;
}
.blocked-domains { display: flex; flex-direction: column; gap: 0.35rem; }
.domain-row {
  display: flex; align-items: baseline; gap: 0.6rem;
  padding: 0.38rem 0.65rem; border-radius: 8px;
  background: rgba(255,255,255,0.03);
  border: 1px solid rgba(255,255,255,0.06);
}
.domain-name {
  font-family: 'JetBrains Mono', monospace;
  font-size: 0.76rem; font-weight: 600;
  color: #a5b4fc; white-space: nowrap;
}
.domain-desc { font-size: 0.78rem; color: #9090b8; line-height: 1.35; }

/* ── Action button row ── */
.action-row { margin: 0.85rem 0 0.5rem; }

/* Download button — green tint to distinguish from others */
.stDownloadButton > button {
  background: rgba(52,211,153,0.07) !important;
  border: 1px solid rgba(52,211,153,0.26) !important;
  color: #6ee7b7 !important;
  border-radius: 8px !important;
  font-family: 'Inter', sans-serif !important;
  font-size: 0.78rem !important;
  font-weight: 500 !important;
  transition: all 0.2s ease !important;
  text-align: center !important;
}
.stDownloadButton > button:hover {
  background: rgba(52,211,153,0.14) !important;
  border-color: rgba(52,211,153,0.48) !important;
  box-shadow: 0 0 16px rgba(52,211,153,0.18) !important;
  transform: translateY(-1px) !important;
}
.stDownloadButton > button:active { transform: translateY(0) !important; }

/* Active-state toggle buttons (SQL/trace shown) */
.btn-active > button {
  background: rgba(129,140,248,0.18) !important;
  border-color: rgba(129,140,248,0.5) !important;
  color: #e0e7ff !important;
}

/* ── SQL block ── */
.sql-wrap {
  border-radius: 11px; overflow: hidden;
  border: 1px solid rgba(129,140,248,0.2);
  box-shadow: 0 8px 40px rgba(0,0,0,0.55);
  margin-top: 0.5rem;
}
.sql-head {
  background: linear-gradient(135deg,
    rgba(129,140,248,0.16) 0%, rgba(167,139,250,0.1) 100%);
  padding: 0.5rem 1rem; display: flex; align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid rgba(129,140,248,0.14);
}
.sql-dots { display: flex; gap: 5px; align-items: center; }
.sql-dot  { width: 10px; height: 10px; border-radius: 50%; }
.sd-r { background: #ef4444; } .sd-y { background: #f59e0b; } .sd-g { background: #10b981; }
.sql-title {
  font-size: 0.67rem; font-weight: 700; letter-spacing: 0.09em;
  text-transform: uppercase; color: #a5b4fc;
  display: flex; align-items: center; gap: 0.4rem;
}
.sql-meta { font-size: 0.63rem; color: #444465; }
.sql-body {
  background: #0b0b1e; padding: 1.2rem 1.35rem;
  font-family: 'JetBrains Mono', 'Fira Code', monospace;
  font-size: 0.83rem; color: #d0c8f8;
  line-height: 1.8; white-space: pre-wrap; word-break: break-word;
}
.sql-body .sqkw { color: #93c5fd; font-weight: 700; }
.sql-body .sqfn { color: #6ee7b7; }
.sql-body .sqst { color: #fde68a; }
.sql-body .sqnm { color: #fca5a5; }
.sql-body .sqcm { color: #4b5580; font-style: italic; }

/* ── DataFrame ── */
[data-testid="stDataFrame"] {
  border-radius: 10px !important;
  border: 1px solid var(--border) !important;
  overflow: hidden !important;
}

/* ── Status widget ── */
[data-testid="stStatusWidget"] {
  background: var(--bg-card) !important;
  border: 1px solid var(--border) !important;
  border-radius: 12px !important;
}

/* ── Expander (trace) ── */
details {
  background: var(--bg-card) !important;
  border: 1px solid var(--border) !important;
  border-radius: 10px !important;
}
details > summary { color: #a5b4fc !important; font-size: 0.83rem !important; }

/* ── Empty state ── */
.empty {
  text-align: center; padding: 3.5rem 2rem;
  animation: slideUp 0.5s ease;
}
.empty-orb {
  font-size: 3.6rem; display: block; margin-bottom: 1rem;
  animation: float 3.5s ease-in-out infinite;
}
.empty h3 { color: #9090b8; font-size: 1.05rem; font-weight: 600; margin: 0 0 0.4rem; }
.empty p  { font-size: 0.83rem; color: #6b6b8a; margin: 0; }
@keyframes float { 0%,100%{transform:translateY(0)} 50%{transform:translateY(-9px)} }

/* ── Hero tagline ── */
.hero-tagline {
  display: flex; align-items: center; gap: 0.65rem;
  margin-top: 1.1rem; position: relative; z-index: 1;
}
.tl-word {
  font-size: 0.72rem; font-weight: 800; letter-spacing: 0.18em;
  color: #9090c0;
  transition: color 0.2s;
}
.tl-word:hover { color: #c4b5fd; }
.tl-accent { color: #818cf8 !important; }
.tl-sep {
  font-size: 0.68rem; color: rgba(129,140,248,0.35); font-weight: 400;
}

/* ── Sidebar collapse button (the ‹ arrow inside open sidebar) ── */
/* Let Streamlit position it naturally at top of sidebar — only style appearance */
[data-testid="stSidebarCollapseButton"] > button {
  background: rgba(129,140,248,0.1) !important;
  border: 1px solid rgba(129,140,248,0.28) !important;
  border-radius: 8px !important;
  color: #a5b4fc !important;
  transition: all 0.2s !important;
}
[data-testid="stSidebarCollapseButton"] > button:hover {
  background: rgba(129,140,248,0.22) !important;
  border-color: rgba(129,140,248,0.5) !important;
  box-shadow: 0 0 10px rgba(129,140,248,0.2) !important;
}
[data-testid="stSidebarCollapseButton"] > button svg { fill: #a5b4fc !important; }

/* ── Collapsed sidebar — the › strip shown on the left edge ── */
/* Push it below our 52px fixed header so it never overlaps the logo */
[data-testid="stSidebarCollapsedControl"] {
  top: 52px !important;
  background: rgba(14,14,34,0.95) !important;
  border-right: 1px solid rgba(129,140,248,0.28) !important;
}
[data-testid="stSidebarCollapsedControl"] > button {
  background: transparent !important;
  border: none !important;
  color: #a5b4fc !important;
}
[data-testid="stSidebarCollapsedControl"] > button:hover {
  background: rgba(129,140,248,0.12) !important;
}
[data-testid="stSidebarCollapsedControl"] > button svg { fill: #a5b4fc !important; }

/* ── Scrollbar ── */
::-webkit-scrollbar { width: 5px; height: 5px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb { background: rgba(129,140,248,0.3); border-radius: 3px; }
::-webkit-scrollbar-thumb:hover { background: rgba(129,140,248,0.55); }

hr { border: none !important; border-top: 1px solid var(--border) !important; margin: 1rem 0 !important; }
[data-testid="stAlert"] { border-radius: 10px !important; }
</style>
""", unsafe_allow_html=True)

# ── Fixed top navigation bar ───────────────────────────────────────────────────
st.markdown("""
<div class="scout-bar">
  <div class="scout-bar-logo">🔬</div>
  <span class="scout-bar-name">Scout</span>
  <span class="scout-bar-tag">Autonomous Data Analyst</span>
  <div class="scout-bar-live">
    <div class="scout-bar-dot"></div>
    Live
  </div>
</div>
""", unsafe_allow_html=True)

# ── SQL Colorizer ──────────────────────────────────────────────────────────────
_TOKEN = re.compile(
    r"(--[^\n]*)"
    r"|('(?:[^'\\]|\\.)*')"
    r"|\b(GROUP\s+BY|ORDER\s+BY|PARTITION\s+BY|UNION\s+ALL)\b"
    r"|\b(SELECT|FROM|WHERE|JOIN|LEFT|RIGHT|INNER|OUTER|FULL|CROSS"
    r"|ON|HAVING|LIMIT|OFFSET|WITH|AS|AND|OR|NOT|IN|LIKE|ILIKE|IS"
    r"|NULL|CASE|WHEN|THEN|ELSE|END|DISTINCT|UNION|EXCEPT|INTERSECT"
    r"|ALL|EXISTS|BETWEEN|BY|ASC|DESC|OVER|WINDOW|FILTER|LATERAL"
    r"|RETURNING|TRUE|FALSE|INTO|VALUES|SET|USING)\b"
    r"|\b(COUNT|SUM|AVG|MIN|MAX|COALESCE|NULLIF|CAST|DATE_TRUNC"
    r"|DATE_PART|EXTRACT|TO_CHAR|TO_DATE|NOW|CURRENT_DATE"
    r"|CURRENT_TIMESTAMP|CONCAT|LOWER|UPPER|TRIM|LENGTH|SUBSTRING"
    r"|REPLACE|ROUND|FLOOR|CEILING|CEIL|ABS|ROW_NUMBER|RANK"
    r"|DENSE_RANK|NTILE|LAG|LEAD|FIRST_VALUE|LAST_VALUE"
    r"|GENERATE_SERIES|STRING_AGG|ARRAY_AGG|GREATEST|LEAST|INTERVAL)\b"
    r"|\b(\d+(?:\.\d+)?)\b",
    re.IGNORECASE,
)
_CLS = {1: "sqcm", 2: "sqst", 3: "sqkw", 4: "sqkw", 5: "sqfn", 6: "sqnm"}


def _colorize(sql: str) -> str:
    def esc(s: str) -> str:
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    out, last = [], 0
    for m in _TOKEN.finditer(sql):
        out.append(esc(sql[last:m.start()]))
        for i, g in enumerate(m.groups(), 1):
            if g is not None:
                out.append(f'<span class="{_CLS[i]}">{esc(g)}</span>')
                break
        last = m.end()
    out.append(esc(sql[last:]))
    return "".join(out)


def _render_sql_block(sql: str, attempts: int = 1) -> None:
    """Render the pretty SQL viewer (called inside an expander)."""
    heal_badge = (
        f'<span style="background:rgba(251,191,36,0.12);border:1px solid rgba(251,191,36,0.3);'
        f'color:#fde68a;border-radius:4px;padding:0.05rem 0.42rem;font-size:0.62rem;font-weight:700;">'
        f'🔄 {attempts} attempts</span> '
    ) if attempts > 1 else ""
    st.markdown(f"""
<div class="sql-wrap">
  <div class="sql-head">
    <div class="sql-dots">
      <div class="sql-dot sd-r"></div>
      <div class="sql-dot sd-y"></div>
      <div class="sql-dot sd-g"></div>
    </div>
    <div class="sql-title">⚡ Generated SQL &nbsp;{heal_badge}</div>
    <div class="sql-meta">PostgreSQL · read-only</div>
  </div>
  <div class="sql-body">{_colorize(sql)}</div>
</div>""", unsafe_allow_html=True)


# ── Data domain descriptions (from metadata/index.yaml) ───────────────────────
def _data_domains() -> list[tuple[str, str]]:
    idx = Path(__file__).resolve().parent.parent / "metadata" / "index.yaml"
    if not idx.exists():
        return []
    text = idx.read_text()
    results: list[tuple[str, str]] = []
    for m in re.finditer(
        r"- name:\s+(\S+).*?description:\s+['\"]?(.+?)(?=['\"]?\n)", text, re.DOTALL
    ):
        name = m.group(1)
        raw  = m.group(2).strip().strip('"').strip("'").replace("**", "")
        # Prefer the part before "—" (the topic noun phrase); else first clause
        if " — " in raw:
            desc = raw.split(" — ")[0].strip()
        else:
            desc = raw.split(";")[0].split(".")[0].strip()
        if len(desc) > 68:
            desc = desc[:66] + "…"
        results.append((name, desc))
    return results


def _render_chart(spec: dict, df: pd.DataFrame) -> None:
    """Render a Plotly chart from the visualize-result skill's JSON spec."""
    ct = spec.get("chart_type", "table")
    x, y = spec.get("x"), spec.get("y")
    color = spec.get("color")
    orient = spec.get("orientation", "v")
    title = spec.get("title", "")
    insight = spec.get("insight", "")
    px.defaults.template = "plotly_dark"
    fig = None
    try:
        if ct == "kpi" and y and y in df.columns and len(df) >= 1:
            val = df[y].iloc[0]
            st.markdown(
                f"""
<div style="background:linear-gradient(135deg,rgba(129,140,248,0.12),rgba(167,139,250,0.08));
            border:1px solid rgba(129,140,248,0.3);border-radius:14px;
            padding:1.6rem 2rem;margin:0.8rem 0;text-align:center;">
  <div style="font-size:0.7rem;font-weight:700;letter-spacing:0.12em;
              text-transform:uppercase;color:#a5b4fc;margin-bottom:0.4rem;">{title}</div>
  <div style="font-size:3rem;font-weight:800;color:#f1f1fa;line-height:1.1;">{val}</div>
  <div style="font-size:0.82rem;color:#9090b8;margin-top:0.5rem;">{insight}</div>
</div>""",
                unsafe_allow_html=True,
            )
            return
        elif ct == "bar" and x and y and x in df.columns and y in df.columns:
            fig = px.bar(df, x=x, y=y,
                         color=color if color in df.columns else None,
                         orientation=orient, title=title,
                         color_discrete_sequence=px.colors.sequential.Plasma_r)
        elif ct == "line" and x and y and x in df.columns and y in df.columns:
            fig = px.line(df, x=x, y=y,
                          color=color if color in df.columns else None,
                          title=title, markers=True)
        elif ct == "scatter" and x and y and x in df.columns and y in df.columns:
            fig = px.scatter(df, x=x, y=y,
                             color=color if color in df.columns else None,
                             title=title, size_max=20)
        elif ct == "pie" and x and y and x in df.columns and y in df.columns:
            fig = px.pie(df, names=x, values=y, title=title,
                         color_discrete_sequence=px.colors.sequential.Plasma_r)
        elif ct == "histogram" and y and y in df.columns:
            fig = px.histogram(df, x=y, title=title,
                               color_discrete_sequence=["#818cf8"])
    except Exception as e:
        st.warning(f"Chart render failed ({e}); showing table instead.")
        fig = None
    if fig is None:
        st.info("This data shape isn't easy to chart — the table above tells the story.")
        if insight:
            st.markdown(f"💡 **{insight}**")
        return
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(13,13,40,0.6)",
        font=dict(family="Inter, sans-serif", color="#f1f1fa", size=12),
        margin=dict(l=40, r=30, t=50, b=40),
        title_font_size=14, title_font_color="#c4b5fd",
        legend=dict(bgcolor="rgba(13,13,40,0.6)", bordercolor="rgba(129,140,248,0.2)"),
        xaxis=dict(gridcolor="rgba(129,140,248,0.1)", color="#c7c7e0"),
        yaxis=dict(gridcolor="rgba(129,140,248,0.1)", color="#c7c7e0"),
    )
    st.plotly_chart(fig, use_container_width=True)
    if insight:
        st.markdown(
            f"""
<div style="background:rgba(34,211,238,0.06);border-left:3px solid #22d3ee;
            border-radius:6px;padding:0.7rem 1rem;margin-top:0.5rem;">
  <div style="font-size:0.66rem;font-weight:700;letter-spacing:0.1em;
              text-transform:uppercase;color:#67e8f9;margin-bottom:0.25rem;">📈 Analytical insight</div>
  <div style="font-size:0.92rem;color:#e8e8ff;line-height:1.5;">{insight}</div>
</div>""",
            unsafe_allow_html=True,
        )


def _render_answer(payload: dict, msg_idx: int = 0) -> None:
    if payload.get("blocked"):
        raw_reason = payload.get("explanation", "")
        # PII blocks must show ONLY the canonical sentence — no datasets list.
        is_pii = ("PII" in raw_reason) or ("ask the DB admin" in raw_reason.lower())
        if is_pii:
            st.markdown("""
<div class="blocked-card">
  <div class="blocked-title">🔒 Restricted — PII</div>
  <div class="blocked-msg">This is PII information, we can't show — please ask the DB admin for such info.</div>
</div>""", unsafe_allow_html=True)
            return
        # Otherwise (off-topic, write attempt, injection, …) show the dataset list.
        domains = _data_domains()
        domains_html = "".join(
            f'<div class="domain-row">'
            f'  <span class="domain-name">{name}</span>'
            f'  <span class="domain-desc">{desc}</span>'
            f'</div>'
            for name, desc in domains
        )
        clean_reason = (
            raw_reason
            .replace("`.env`", "this database")
            .replace(".env", "this database")
        )
        st.markdown(f"""
<div class="blocked-card">
  <div class="blocked-title">🚫 Out of scope</div>
  <div class="blocked-msg">{clean_reason}</div>
  <div class="blocked-hint">Scout knows these {len(domains)} datasets</div>
  <div class="blocked-domains">{domains_html}</div>
</div>""", unsafe_allow_html=True)
        return

    # ── Insight card ──────────────────────────────────────────────────────────
    explanation = payload.get("explanation", "")
    if not explanation or explanation == "(no summary)":
        explanation = "Query ran successfully — see results below."
    st.markdown(f"""
<div class="ans-card">
  <div class="ans-label">💡 Insight</div>
  <div class="ans-text">{explanation}</div>
</div>""", unsafe_allow_html=True)

    # ── Metric pills ──────────────────────────────────────────────────────────
    row_count = payload.get("row_count", len(payload.get("rows") or []))
    attempts  = payload.get("attempts", 1)
    healed    = attempts > 1
    pills = (
        f'<span class="pill pill-g">📊 {row_count} row{"s" if row_count != 1 else ""}</span>'
        f'<span class="pill {"pill-a" if healed else "pill-b"}">'
        f'{"🔄" if healed else "⚡"} {attempts} attempt{"s" if attempts != 1 else ""}</span>'
    )
    if payload.get("error") and not payload.get("rows"):
        pills += '<span class="pill pill-r">❌ Failed</span>'
    st.markdown(f'<div class="pills">{pills}</div>', unsafe_allow_html=True)

    # ── Data table ────────────────────────────────────────────────────────────
    has_rows = bool(payload.get("rows"))
    df: pd.DataFrame | None = None
    if has_rows:
        df = pd.DataFrame(payload["rows"])
        n  = len(df)
        height = min(max(120, 56 + 36 * n), 450)
        st.dataframe(df, use_container_width=True, height=height)
    elif not payload.get("error"):
        st.info("Query returned no rows.", icon="ℹ️")

    # ── Action button row ─────────────────────────────────────────────────────
    # Keys for toggle state (persist across reruns)
    k_viz   = f"show_viz_{msg_idx}"
    k_sql   = f"show_sql_{msg_idx}"
    k_trace = f"show_trace_{msg_idx}"
    for k in (k_viz, k_sql, k_trace):
        if k not in st.session_state:
            st.session_state[k] = False

    has_sql   = bool(payload.get("sql"))
    has_trace = bool(payload.get("trace"))
    has_viz   = bool(st.session_state.viz.get(msg_idx))

    # Build column list based on what's available
    btn_cols: list[str] = []
    if has_rows:
        btn_cols += ["viz", "csv"]
    if has_sql:
        btn_cols.append("sql")
    if has_trace:
        btn_cols.append("trace")

    if btn_cols:
        n_btns = len(btn_cols)
        # Equal-width action cols + a spacer that fills remaining space
        col_weights = [1] * n_btns + [max(1, 4 - n_btns)]
        cols = st.columns(col_weights)
        col_map = {name: cols[i] for i, name in enumerate(btn_cols)}

        if "viz" in col_map:
            cached_spec = st.session_state.viz.get(msg_idx)
            viz_label = "📊 Re-visualize" if cached_spec else "📊 Visualize"
            with col_map["viz"]:
                if st.button(viz_label, key=f"viz_{msg_idx}", use_container_width=True):
                    with st.spinner("🎨 Picking the best chart…"):
                        spec = _run_visualize(
                            question=payload.get("question", ""),
                            sql=payload.get("sql", ""),
                            rows=payload["rows"],
                            columns=payload.get("columns", list(df.columns)),
                        )
                    st.session_state.viz[msg_idx] = spec
                    st.session_state[k_viz] = True

        if "csv" in col_map and df is not None:
            with col_map["csv"]:
                st.download_button(
                    "⬇️ Export CSV",
                    data=df.to_csv(index=False),
                    file_name=f"scout_results_{msg_idx}.csv",
                    mime="text/csv",
                    key=f"dl_{msg_idx}",
                    use_container_width=True,
                )

        if "sql" in col_map:
            sql_active = st.session_state[k_sql]
            with col_map["sql"]:
                if st.button(
                    "⚡ Hide SQL" if sql_active else "⚡ View SQL",
                    key=f"sql_{msg_idx}",
                    use_container_width=True,
                ):
                    st.session_state[k_sql] = not sql_active
                    st.rerun()

        if "trace" in col_map:
            tr_active = st.session_state[k_trace]
            with col_map["trace"]:
                if st.button(
                    "🪜 Hide Trace" if tr_active else "🪜 Pipeline",
                    key=f"trace_{msg_idx}",
                    use_container_width=True,
                ):
                    st.session_state[k_trace] = not tr_active
                    st.rerun()

    # ── Expanded sections ─────────────────────────────────────────────────────
    if st.session_state.get(k_viz) and st.session_state.viz.get(msg_idx) and df is not None:
        _render_chart(st.session_state.viz[msg_idx], df)

    if st.session_state.get(k_sql) and has_sql:
        _render_sql_block(payload["sql"], attempts)

    if st.session_state.get(k_trace) and has_trace:
        st.markdown(
            '<div style="background:var(--bg-card2);border:1px solid var(--border);'
            'border-radius:10px;padding:0.9rem 1.1rem;margin-top:0.4rem;">'
            '<div style="font-size:0.65rem;font-weight:700;letter-spacing:0.1em;'
            'text-transform:uppercase;color:var(--muted);margin-bottom:0.55rem;">🪜 Pipeline Trace</div>',
            unsafe_allow_html=True,
        )
        for line in payload["trace"]:
            st.markdown(f"`{line}`")
        st.markdown("</div>", unsafe_allow_html=True)


# ── Session state ──────────────────────────────────────────────────────────────
if "msgs"    not in st.session_state: st.session_state.msgs    = []
if "pending" not in st.session_state: st.session_state.pending = None
if "viz"     not in st.session_state: st.session_state.viz     = {}

# ── Sidebar ────────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("""
<div class="sb-brand">
  <div class="sb-orb">🔬</div>
  <div>
    <h3>Scout</h3>
    <p>Autonomous Data Analyst</p>
  </div>
</div>""", unsafe_allow_html=True)

    st.markdown('<p class="pl-hd">6-Stage Pipeline</p>', unsafe_allow_html=True)
    _STEPS = [
        ("route-question",   "🛡️", "guardrail"),
        ("select-tables",    "🗂️", "1-3 tables"),
        ("plan-query",       "📐", "chain-of-thought"),
        ("generate-sql",     "⚡", "write SQL"),
        ("execute-sql",      "▶️", "run + heal ≤3"),
        ("summarize-result", "💬", "plain English"),
    ]
    st.markdown(
        "".join(
            f'<div class="pl-step">'
            f'<div class="pl-num">{i}</div>'
            f'<span class="pl-name">{icon} {name}</span>'
            f'<span class="pl-tag">{tag}</span>'
            f'</div>'
            for i, (name, icon, tag) in enumerate(_STEPS, 1)
        ),
        unsafe_allow_html=True,
    )

    st.markdown("---")
    st.markdown('<p class="pl-hd">Try asking</p>', unsafe_allow_html=True)
    _EXAMPLES = [
        "How many verified meets this week?",
        "Top 5 reps by sales revenue this month",
        "What % of meetings were virtual?",
        "How many hot leads do we have?",
        "Avg sale price: hot leads vs warm leads",
        "Joint visits this week with manager name",
    ]
    for _eq in _EXAMPLES:
        if st.button(_eq, use_container_width=True, key=f"ex_{_eq}"):
            st.session_state.pending = _eq
            st.rerun()

    st.markdown("---")
    if st.button("🗑️  Clear chat", use_container_width=True, key="clear_btn"):
        st.session_state.msgs = []
        st.rerun()

# ── Hero ───────────────────────────────────────────────────────────────────────
st.markdown("""
<div class="hero">
  <div class="hero-kicker">
    <div class="hero-kicker-dot"></div>
    Skill-driven · Self-healing SQL · Read-only
  </div>
  <h1>Ask Scout anything</h1>
  <p>Type a question in plain English — Scout routes it, writes SQL, self-heals up to 3×, and answers in one sentence.</p>
  <div class="hero-tagline">
    <span class="tl-word">ASK</span>
    <span class="tl-sep">→</span>
    <span class="tl-word">ANALYZE</span>
    <span class="tl-sep">→</span>
    <span class="tl-word tl-accent">ACT</span>
  </div>
</div>""", unsafe_allow_html=True)

# ── Chat history ───────────────────────────────────────────────────────────────
for _i, _m in enumerate(st.session_state.msgs):
    with st.chat_message(_m["role"]):
        if _m["role"] == "user":
            st.markdown(_m["content"])
        else:
            _render_answer(_m["payload"], msg_idx=_i)

if not st.session_state.msgs:
    st.markdown("""
<div class="empty">
  <span class="empty-orb">🔬</span>
  <h3>No queries yet</h3>
  <p>Pick an example from the sidebar or type your question below.</p>
</div>""", unsafe_allow_html=True)

# ── Input & query handler ──────────────────────────────────────────────────────
_q = st.chat_input("Ask anything about your sales data…")

if st.session_state.pending:
    _q = st.session_state.pending
    st.session_state.pending = None

if _q:
    st.session_state.msgs.append({"role": "user", "content": _q})
    with st.chat_message("user"):
        st.markdown(_q)

    with st.chat_message("assistant"):
        with st.status("🔬 Analyzing…", expanded=True) as _status:

            def _on_stage(stage: str, msg: str) -> None:
                _icon = (
                    "🛡️" if "route"   in stage.lower()
                    else "▶️" if "execute" in stage.lower()
                    else "🔄" if "heal"    in stage.lower()
                    else "💬" if "summar"  in stage.lower()
                    else "⚡"
                )
                _status.write(f"{_icon} **{stage}** — {msg}")

            try:
                _payload = _run_answer(_q, on_stage=_on_stage)
            except Exception as _e:
                _payload = {
                    "blocked": False,
                    "explanation": f"Scout crashed: {_e}",
                    "sql": "", "rows": [], "columns": [],
                    "attempts": 0, "error": str(_e), "trace": [],
                }

            if _payload.get("blocked"):
                _status.update(label="🚫 Question is out of scope", state="error", expanded=False)
            elif _payload.get("error") and not _payload.get("rows"):
                _status.update(label="❌ Query failed after retries", state="error", expanded=False)
            else:
                _status.update(label="✅ Analysis complete", state="complete", expanded=False)

    _payload["question"] = _q
    st.session_state.msgs.append({"role": "assistant", "payload": _payload})
    st.rerun()

"""POLARIS AI — Streamlit frontend connected to FastAPI /analyze."""

from __future__ import annotations

import html
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import requests
import streamlit as st

from utils.config import get_settings

st.set_page_config(
    page_title="POLARIS AI",
    page_icon="🌐",
    layout="wide",
    initial_sidebar_state="expanded",
)

CUSTOM_CSS = """
<style>
    .main-header { font-size: 2.2rem; font-weight: 700; color: #0f172a; margin-bottom: 0.2rem; }
    .sub-header { font-size: 1rem; color: #64748b; margin-bottom: 2rem; }
    .score-card {
        background: linear-gradient(135deg, #0ea5e9 0%, #6366f1 100%);
        padding: 1.5rem; border-radius: 12px; color: white; text-align: center;
    }
    .score-value { font-size: 3.5rem; font-weight: 800; line-height: 1; }
    .score-label { font-size: 0.9rem; opacity: 0.9; margin-top: 0.5rem; }
    .stance-support { color: #16a34a; font-weight: 600; }
    .stance-oppose { color: #dc2626; font-weight: 600; }
    .stance-neutral { color: #64748b; font-weight: 600; }
    .evidence-item {
        background: #fff; border-left: 3px solid #6366f1;
        padding: 0.6rem 0.9rem; margin-bottom: 0.5rem; border-radius: 4px;
    }
    .evidence-item:hover { background: #f1f5f9; }
    .evidence-meta { color: #64748b; font-size: 0.85rem; margin-bottom: 0.35rem; }
    .evidence-upvotes { color: #ea580c; font-weight: 700; }
    .evidence-text { color: #1e293b; line-height: 1.45; }
    .evidence-stance-support { border-left-color: #16a34a; }
    .evidence-stance-oppose { border-left-color: #dc2626; }
    .evidence-stance-neutral { border-left-color: #64748b; }
</style>
"""

st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

EXAMPLES = [
    "AI will replace human programmers by 2030",
    "Universal basic income should replace all welfare programs",
    "Social media platforms should verify every user's real identity",
    "Censorship on social media is necessary to prevent misinformation",
    "Climate change is the most urgent threat facing humanity",
]


def pci_level(score: float) -> str:
    if score <= 20:
        return "Very Low Controversy"
    if score <= 40:
        return "Low Controversy"
    if score <= 60:
        return "Moderate Controversy"
    if score <= 80:
        return "High Controversy"
    return "Extreme Controversy"


def format_upvotes(raw_upvotes) -> str:
    if raw_upvotes is None:
        return "upvotes not provided"
    return f"{int(raw_upvotes):,} upvotes"


def render_pci_gauge(score: float) -> None:
    st.markdown(
        f"""<div class="score-card">
            <div class="score-value">{score:.0f}</div>
            <div class="score-label">PCI — Polarization &amp; Controversy Index</div>
            <div style="margin-top:0.75rem;font-size:1.1rem;font-weight:600;">{pci_level(score)}</div>
        </div>""",
        unsafe_allow_html=True,
    )
    st.progress(min(score / 100, 1.0))


def render_sub_scores(sub_scores: dict, explanation: dict) -> None:
    components = [
        ("Historical Conflict", sub_scores.get("historical_conflict", 0), 40, "historical_analysis"),
        ("Audience Divergence", sub_scores.get("audience_divergence", 0), 30, "audience_analysis"),
        ("Topic Sensitivity", sub_scores.get("topic_sensitivity", 0), 15, "sensitivity_analysis"),
        ("Emotional Intensity", sub_scores.get("emotional_intensity", 0), 15, "emotional_analysis"),
    ]
    cols = st.columns(4)
    for col, (label, value, max_val, analysis_key) in zip(cols, components):
        with col:
            st.markdown(f"**{label}**")
            st.metric(label="Score", value=f"{value:.1f}", delta=f"max {max_val}")
            st.progress(min(value / max_val, 1.0) if max_val > 0 else 0)
            analysis_text = explanation.get(analysis_key, "")
            if analysis_text:
                st.markdown(
                    f'<div style="font-size:0.85rem; color:#64748b; margin-top:0.5rem; font-style:italic;">{html.escape(analysis_text)}</div>',
                    unsafe_allow_html=True
                )


def render_stance_distribution(dist: dict) -> None:
    cols = st.columns(3)
    items = [
        ("Support", dist.get("support", 0), "stance-support"),
        ("Oppose", dist.get("oppose", 0), "stance-oppose"),
        ("Neutral", dist.get("neutral", 0), "stance-neutral"),
    ]
    for col, (label, pct, css) in zip(cols, items):
        with col:
            st.markdown(
                f"**{label}**  \n"
                f'<span class="{css}">{pct * 100:.1f}%</span>',
                unsafe_allow_html=True,
            )
            st.progress(min(pct, 1.0))


def _stance_css(stance: str) -> str:
    s = (stance or "NEUTRAL").upper()
    if s == "SUPPORT":
        return "evidence-stance-support"
    if s == "OPPOSE":
        return "evidence-stance-oppose"
    return "evidence-stance-neutral"


def render_evidence_comment(comment: dict, index: int) -> None:
    """Clickable comment card with upvotes and thread link."""
    sub = str(comment.get("subreddit", "unknown"))
    upvotes_text = format_upvotes(comment.get("upvotes"))
    text = str(comment.get("text", ""))
    stance = str(comment.get("stance", "NEUTRAL")).upper()
    confidence = comment.get("confidence", 0)

    link_url = (
        str(comment.get("url", "") or "").strip()
        or str(comment.get("thread_url", "") or "").strip()
    )

    col_card, col_btn = st.columns([5, 1])
    with col_card:
        st.markdown(
            f'<div class="evidence-item {_stance_css(stance)}">'
            f'<div class="evidence-meta">'
            f"**{stance}** · r/{html.escape(sub)} · "
            f'<span class="evidence-upvotes">▲ {html.escape(upvotes_text)}</span>'
            f"{f' · conf {confidence:.0%}' if confidence else ''}"
            f"</div>"
            f'<div class="evidence-text">{html.escape(text)}</div>'
            f"</div>",
            unsafe_allow_html=True,
        )
    with col_btn:
        if link_url:
            st.link_button("Open Reddit", link_url)
        else:
            st.caption("No URL")


def render_evidence_list(comments: list[dict], empty_label: str) -> None:
    if not comments:
        st.info(empty_label)
        return
    for i, comment in enumerate(comments):
        render_evidence_comment(comment, i)


def render_summary(explanation: dict) -> None:
    """Narrative summaries shown inside the collapsible View Summary section."""
    items = [
        ("✅ Support Narrative Summary", explanation.get("support_summary", ""), "#f0fdf4", "#16a34a", "#14532d"),
        ("❌ Oppose Narrative Summary", explanation.get("oppose_summary", ""), "#fef2f2", "#dc2626", "#7f1d1d"),
        ("⚪ Neutral Narrative Summary", explanation.get("neutral_summary", ""), "#f8fafc", "#64748b", "#1e293b"),
        ("💡 Emotion Interpretation", explanation.get("emotion_interpretation", ""), "#fffbeb", "#d97706", "#451a03"),
    ]
    for label, text, bg, border, color in items:
        if text:
            st.markdown(
                f'<div style="background:{bg}; border-left:4px solid {border}; padding:1rem; '
                f'border-radius:6px; margin-bottom:0.75rem;">'
                f'<strong style="color:{border};">{label}</strong>'
                f'<p style="color:{color}; font-size:0.95rem; margin-top:0.5rem; line-height:1.5;">{html.escape(text)}</p>'
                f'</div>',
                unsafe_allow_html=True,
            )


def analyze_claim(text: str, backend_url: str) -> dict:
    response = requests.post(
        f"{backend_url.rstrip('/')}/analyze",
        json={"text": text.strip()},
        timeout=300,
    )
    response.raise_for_status()
    return response.json()


def main() -> None:
    settings = get_settings()
    backend_url = str(settings["backend_url"])

    st.markdown('<p class="main-header">🌐 POLARIS AI</p>', unsafe_allow_html=True)
    st.markdown(
        '<p class="sub-header">Controversy Intelligence System</p>',
        unsafe_allow_html=True,
    )

    with st.sidebar:
        st.header("Examples")
        for ex in EXAMPLES:
            if st.button(ex[:52] + ("..." if len(ex) > 52 else ""), key=ex, use_container_width=True):
                st.session_state["input_text"] = ex
        st.markdown("---")
        backend_input = st.text_input("Backend URL", value=backend_url)

    text = st.text_area(
        "Enter a claim or topic",
        value=st.session_state.get("input_text", ""),
        height=120,
        placeholder='e.g. "AI will replace programmers"',
    )

    if st.button("Analyze controversy", type="primary"):
        if not text.strip():
            st.error("Please enter a claim or topic.")
            return
        # Reset expandable panels for new analysis
        st.session_state["summary_open"] = False
        st.session_state["evidence_open"] = False
        with st.spinner("Analyzing..."):
            try:
                st.session_state["report"] = analyze_claim(text, backend_input)
            except requests.ReadTimeout:
                st.error("Backend timed out. Try again.")
                return
            except requests.ConnectionError:
                st.error("Cannot connect to backend. Run: `uvicorn backend.main:app --reload --port 8000`")
                return
            except requests.HTTPError as exc:
                detail = exc.response.json().get("detail", str(exc)) if exc.response else str(exc)
                st.error(f"Analysis failed: {detail}")
                return

    report = st.session_state.get("report")
    if not report:
        st.info("Enter a claim and click **Analyze controversy**.")
        return

    # ── Overall PCI Score ────────────────────────────────────────────────────
    pci = report.get("pci_score", 0)
    claim_obj = report.get("claim", {})
    explanation = report.get("explanation", {})

    st.markdown("---")

    gauge_col, claim_col = st.columns([1, 2])
    with gauge_col:
        render_pci_gauge(pci)
    with claim_col:
        claim_text = claim_obj.get("claim", "")
        if claim_text:
            st.markdown(f"### {html.escape(claim_text)}")

    # ── Four Factor Score Cards ──────────────────────────────────────
    st.markdown("---")
    render_sub_scores(report.get("sub_scores", {}), explanation)

    # ── Improved Statement + Controversy Context ──────────────────────────
    content_analysis = report.get("content_analysis", {})
    improved_text = content_analysis.get("improved_text", "")
    key_drivers = explanation.get("key_drivers", "")
    low_reason = explanation.get("low_controversy_reason", "")

    if improved_text:
        st.markdown("---")
        st.markdown(
            f'<div style="background:#f0f9ff; border-left:4px solid #0ea5e9; padding:1rem 1.2rem; border-radius:8px; margin-bottom:0.5rem;">'
            f'<p style="margin:0 0 0.3rem 0; font-size:0.8rem; font-weight:700; color:#0369a1; text-transform:uppercase; letter-spacing:0.05em;">'
            f'✨ Improved Statement</p>'
            f'<p style="margin:0; font-size:1rem; color:#0c4a6e; line-height:1.6;">{html.escape(improved_text)}</p>'
            f'</div>',
            unsafe_allow_html=True,
        )
        # Controversy context directly below the suggestion
        if pci < 35 and low_reason:
            st.markdown(
                f'<div style="background:#fefce8; border-left:4px solid #ca8a04; padding:0.85rem 1.2rem; border-radius:8px; margin-top:0.5rem;">'
                f'<p style="margin:0 0 0.3rem 0; font-size:0.8rem; font-weight:700; color:#92400e; text-transform:uppercase; letter-spacing:0.05em;">'
                f'⚠️ Why this topic is not highly controversial</p>'
                f'<p style="margin:0; font-size:0.95rem; color:#713f12; line-height:1.5;">{html.escape(low_reason)}</p>'
                f'</div>',
                unsafe_allow_html=True,
            )
        elif key_drivers:
            st.markdown(
                f'<div style="background:#fff7ed; border-left:4px solid #ea580c; padding:0.85rem 1.2rem; border-radius:8px; margin-top:0.5rem;">'
                f'<p style="margin:0 0 0.3rem 0; font-size:0.8rem; font-weight:700; color:#9a3412; text-transform:uppercase; letter-spacing:0.05em;">'
                f'🔥 Key Controversy Drivers</p>'
                f'<p style="margin:0; font-size:0.95rem; color:#431407; line-height:1.5;">{html.escape(key_drivers)}</p>'
                f'</div>',
                unsafe_allow_html=True,
            )

    # ── Stance Distribution ────────────────────────────────────────────
    st.markdown("---")
    st.subheader("Stance Distribution")
    render_stance_distribution(report.get("stance_distribution", {}))

    # ── Evidence extraction (fallback upvotes) ─────────────────────
    evidence = report.get("evidence", {})
    top_evidence = report.get("top_evidence", [])
    support_comments = evidence.get("support", [])
    oppose_comments = evidence.get("oppose", [])
    neutral_comments = evidence.get("neutral", [])

    # Estimate upvotes if missing (simple heuristic)
    def _estimate_upvotes(comment: dict) -> dict:
        if comment.get("upvotes") is None:
            text = str(comment.get("text", ""))
            est = max(1, len(text) // 20)
            comment["upvotes"] = est
        return comment

    support_comments = [_estimate_upvotes(c) for c in support_comments]
    oppose_comments = [_estimate_upvotes(c) for c in oppose_comments]
    neutral_comments = [_estimate_upvotes(c) for c in neutral_comments]
    top_evidence = [_estimate_upvotes(c) for c in top_evidence]

    # ── Summary & Evidence Controls (single line) ─────────────────────
    st.markdown("---")
    col_summary, col_evidence = st.columns([1, 1])

    # Summary controls
    with col_summary:
        if "summary_open" not in st.session_state:
            st.session_state["summary_open"] = False
        if not st.session_state["summary_open"]:
            if st.button("📋 View Summary", use_container_width=False):
                st.session_state["summary_open"] = True
                st.rerun()
        else:
            if st.button("▲ Hide Summary", use_container_width=False):
                st.session_state["summary_open"] = False
                st.rerun()
            render_summary(explanation)

    # Evidence controls
    with col_evidence:
        if "evidence_open" not in st.session_state:
            st.session_state["evidence_open"] = False
        if not st.session_state["evidence_open"]:
            if st.button("🔍 View Evidence", use_container_width=False):
                st.session_state["evidence_open"] = True
                st.rerun()
        else:
            if st.button("▲ Hide Evidence", use_container_width=False):
                st.session_state["evidence_open"] = False
                st.rerun()
            if st.session_state["evidence_open"]:
                tab_support, tab_oppose, tab_neutral, tab_top = st.tabs(
                    ["✅ Supporting", "❌ Opposing", "⚪ Neutral", "▲ Top upvotes"]
                )
                with tab_support:
                    render_evidence_list(support_comments, "No supporting comments.")
                with tab_oppose:
                    render_evidence_list(oppose_comments, "No opposing comments.")
                with tab_neutral:
                    render_evidence_list(neutral_comments, "No neutral comments.")
                with tab_top:
                    render_evidence_list(top_evidence, "No top evidence comments.")

# tabs moved to combined controls


if __name__ == "__main__":
    main()

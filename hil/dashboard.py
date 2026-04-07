"""
SAR Human-in-Loop Dashboard — Streamlit App.
Run with: streamlit run hil/dashboard.py --server.port 8501

Displays pending approval requests, case summaries, SLA countdowns,
and provides APPROVE / REJECT / OVERRIDE controls for each sync point.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure package root is on sys.path when running directly
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import streamlit as st

st.set_page_config(
    page_title="SAR System — HIL Approvals",
    page_icon="🔍",
    layout="wide",
    initial_sidebar_state="expanded",
)


def _load_modules():
    """Lazy import to allow Streamlit to render even if DB is not yet connected."""
    try:
        from SAR_System.hil.interface import (
            approve, get_hil_request_detail,
            get_hil_stats, list_pending_approvals,
        )
        return approve, get_hil_request_detail, get_hil_stats, list_pending_approvals
    except Exception as exc:
        return None, None, None, None, str(exc)


# ── Sidebar ───────────────────────────────────────────────────────────

with st.sidebar:
    st.title("SAR HIL Dashboard")
    st.caption("Human-in-Loop Approval Interface")
    st.divider()

    approve_fn, get_detail_fn, get_stats_fn, list_fn = _load_modules()

    if approve_fn is None:
        st.error("Could not connect to database. Check sar_config.yml and ensure "
                 "Docker services are running.")
        st.stop()

    stats = get_stats_fn() or {}
    col1, col2 = st.columns(2)
    col1.metric("Pending", stats.get("pending", "—"))
    col2.metric("Overdue", stats.get("overdue", "—"),
                delta_color="inverse" if stats.get("overdue", 0) > 0 else "normal")

    st.metric("Approved (24h)", stats.get("approved_24h", "—"))
    st.metric("Overrides (24h)", stats.get("overrides_24h", "—"))

    st.divider()
    user_id = st.text_input("Your User ID", placeholder="ANALYST-01")
    if not user_id:
        st.warning("Enter your User ID before approving any request.")

    if st.button("Refresh", use_container_width=True):
        st.rerun()


# ── Main — Approval Queue ─────────────────────────────────────────────

st.title("Pending Approvals")

pending = list_fn()

if not pending:
    st.success("No pending approvals. All sync points are resolved.")
    st.stop()

tier_colors = {
    "CRITICAL": "🔴",
    "HIGH":     "🟠",
    "MEDIUM":   "🟡",
    "LOW":      "🟢",
}

for req in pending:
    tier = req.get("priority_tier", "UNKNOWN")
    icon = tier_colors.get(tier, "⚪")
    hours_left = req.get("hours_remaining")

    with st.expander(
        f"{icon} **{req['sp_id']}** — Case `{req['case_id']}` — "
        f"{tier} — {f'{hours_left:.1f}h remaining' if hours_left is not None else 'No SLA'}",
        expanded=(tier in ("CRITICAL", "HIGH")),
    ):

        # ── Case Summary ──────────────────────────────────────────────
        col_a, col_b, col_c = st.columns(3)
        col_a.metric("Risk Score", req.get("consolidated_score", "—"))
        col_b.metric("Priority", tier)
        col_c.metric("Hours Left", f"{hours_left:.1f}" if hours_left is not None else "∞")

        if hours_left is not None and hours_left < 0:
            st.error(f"SLA BREACHED by {abs(hours_left):.1f} hours")
        elif hours_left is not None and hours_left < 4:
            st.warning(f"SLA expiring in {hours_left:.1f} hours")

        st.write(f"**Customer:** `{req.get('customer_id', '—')}`")
        st.write(f"**Typology:** {', '.join(req.get('typology') or [])}")
        st.write(f"**Case Status:** `{req.get('case_status', '—')}`")
        st.write(f"**Sync Point:** `{req['sp_id']}` — {req.get('sla_deadline', 'No deadline')}")

        # ── Token Input ───────────────────────────────────────────────
        token_key = f"token_{req['case_id']}_{req['sp_id']}"
        hil_token = st.text_input(
            "HIL Approval Token",
            key=token_key,
            placeholder="Paste the HIL token from your notification email",
        )

        if hil_token:
            detail = get_detail_fn(hil_token)
            if not detail:
                st.error("Token not found or expired.")
            elif detail["case_id"] != req["case_id"]:
                st.error("Token does not match this case.")
            else:
                st.success("Token valid.")

                # ── Decision Controls ─────────────────────────────────
                decisions = detail.get("available_decisions", [])
                decision = st.selectbox("Decision", decisions,
                                        key=f"decision_{token_key}")

                override_reason = None
                if decision and "OVERRIDE" in decision:
                    override_reason = st.text_area(
                        "Override Reason (minimum 20 characters — required)",
                        key=f"reason_{token_key}",
                        height=100,
                    )
                    if override_reason:
                        if len(override_reason.strip()) < 20:
                            st.warning(
                                f"Reason too short: {len(override_reason.strip())} chars "
                                "(minimum 20 required)"
                            )

                if st.button(f"Submit Decision", key=f"submit_{token_key}",
                             type="primary", disabled=not user_id):
                    try:
                        result = approve_fn(
                            hil_token=hil_token,
                            decision=decision,
                            user_id=user_id,
                            override_reason=override_reason,
                        )
                        st.success(
                            f"Decision recorded: **{decision}** for case `{req['case_id']}`"
                        )
                        st.json({"sp_id": result.get("sp_id"),
                                 "decision": decision,
                                 "resolved_by": user_id})
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
                    except Exception as exc:
                        st.error(f"Unexpected error: {exc}")

        # ── Snapshot Viewer ───────────────────────────────────────────
        with st.expander("View Case Snapshot"):
            snapshot = req.get("snapshot_data")
            if snapshot:
                st.json(snapshot)
            else:
                st.caption("Snapshot not available in list view. Use HIL token to load full detail.")

        st.divider()

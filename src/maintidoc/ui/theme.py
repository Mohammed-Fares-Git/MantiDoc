"""White-label theme helper reading branding from /api/v1/config/public."""

from __future__ import annotations

from typing import Any

import streamlit as st


def apply_company_branding(public_cfg: dict[str, Any]) -> None:
    company = public_cfg.get("company", {})
    branding = company.get("branding", {})
    primary = branding.get("primary_color", "#1B4F72")
    accent = branding.get("accent_color", "#D97706")

    st.markdown(
        f"""
        <style>
        .maintidoc-banner {{
            padding: 0.75rem 1rem;
            border-left: 5px solid {primary};
            background-color: rgba(27, 79, 114, 0.08);
            border-radius: 4px;
            margin-bottom: 1rem;
        }}
        .maintidoc-safety {{
            padding: 0.6rem 0.9rem;
            border-left: 4px solid {accent};
            background-color: rgba(217, 119, 6, 0.08);
            font-size: 0.88rem;
            border-radius: 4px;
            margin-bottom: 1rem;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )
    title = branding.get("app_title", "MaintiDoc")
    subtitle = branding.get("subtitle", "")
    dept = company.get("department", "")
    st.markdown(
        f"<div class='maintidoc-banner'><h2 style='margin:0;'>{title}</h2>"
        f"<div style='opacity:0.85;'>{company.get('name', '')} · {dept} — {subtitle}</div></div>",
        unsafe_allow_html=True,
    )
    safety = company.get("safety_banner", "")
    if safety:
        st.markdown(
            f"<div class='maintidoc-safety'>⚠️ {safety}</div>",
            unsafe_allow_html=True,
        )

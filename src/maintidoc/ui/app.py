"""Decoupled Streamlit commercial portal for Technicians, Moderators, and Admins."""

from __future__ import annotations

import os
import time
from typing import Any

import pandas as pd
import streamlit as st

from maintidoc.ui.api_client import MaintiDocAPIClient
from maintidoc.ui.theme import apply_company_branding

API_BASE_URL = os.environ.get("API_BASE_URL", "http://127.0.0.1:8000")

st.set_page_config(page_title="MaintiDoc", page_icon="🛠️", layout="wide")


def _get_client() -> MaintiDocAPIClient:
    return MaintiDocAPIClient(API_BASE_URL, token=st.session_state.get("jwt_token", ""))


def _load_public_cfg(client: MaintiDocAPIClient) -> dict[str, Any]:
    if "public_cfg" not in st.session_state:
        try:
            st.session_state["public_cfg"] = client.get_public_config()
        except Exception:
            st.session_state["public_cfg"] = {
                "company": {
                    "name": "MaintiDoc",
                    "department": "Maintenance",
                    "branding": {"app_title": "MaintiDoc · Assistant Technique"},
                    "safety_banner": "Aide documentaire uniquement.",
                },
                "equipment_families": [],
                "out_of_scope_actions": [],
            }
    return dict(st.session_state["public_cfg"])


def _render_login(client: MaintiDocAPIClient) -> None:
    st.subheader("Connexion")
    col1, col2 = st.columns([2, 1])
    with col1:
        with st.form("login_form"):
            username = st.text_input("Nom d'utilisateur", value="tech_san")
            password = st.text_input("Mot de passe", value="TechSan!2026", type="password")
            submitted = st.form_submit_button("Se connecter", type="primary")
        if submitted:
            try:
                data = client.login(username, password)
                st.session_state["jwt_token"] = data["access_token"]
                st.session_state["user"] = data["user"]
                st.rerun()
            except Exception as exc:
                st.error(f"Échec de connexion : {exc}")
    with col2:
        st.info(
            "**Comptes de démonstration :**\n"
            "- Technicien SAN : `tech_san` / `TechSan!2026`\n"
            "- Technicien Énergie : `tech_energy` / `TechEnergy!2026`\n"
            "- Modérateur : `moderator` / `Moderator!2026`\n"
            "- Administrateur : `admin` / `AdminMaintiDoc!2026`"
        )


def _render_technician_portal(client: MaintiDocAPIClient, public_cfg: dict[str, Any]) -> None:
    families = [""] + [f["id"] for f in public_cfg.get("equipment_families", [])]
    col_q, col_opt = st.columns([3, 1])
    with col_q:
        question = st.text_area(
            "Question technique",
            value="Que signifie l'alarme AL-01 sur SAN-LAB-2000 ? Consulte l'historique et prépare un ticket.",
            height=90,
        )
    with col_opt:
        family = st.selectbox("Famille d'équipement (optionnel)", families)
        equipment_id = st.text_input("ID équipement (optionnel)", placeholder="SAN-LAB-2000")
        include_visual = st.checkbox("Inclure la recherche visuelle (CLIP)", value=True)
        uploaded_img = st.file_uploader("Photo du panneau / équipement", type=["png", "jpg", "jpeg"])

    if st.button("Analyser & Répondre", type="primary"):
        img_bytes = uploaded_img.getvalue() if uploaded_img is not None else None
        img_name = uploaded_img.name if uploaded_img is not None else "photo.png"
        with st.spinner("Recherche multimodale, vérification et génération en cours..."):
            try:
                ask_res = client.ask(
                    question=question,
                    image_bytes=img_bytes,
                    image_name=img_name,
                    equipment_family=family or None,
                    equipment_id=equipment_id or None,
                    include_visual=include_visual,
                )
                st.session_state["last_ask_result"] = ask_res
            except Exception as exc:
                st.error(f"Erreur API : {exc}")

    res = st.session_state.get("last_ask_result")
    if not isinstance(res, dict):
        return

    resp = res.get("response") or {}
    ver = res.get("verification") or {}
    status = res.get("status", "unknown")

    st.divider()
    badge_map = {
        "answered": "🟢 Réponse sourcée",
        "needs_clarification": "🟡 Clarification requise",
        "insufficient_evidence": "🟠 Preuves insuffisantes / Abstention",
        "refused_out_of_scope": "🔴 Demande hors périmètre refusée",
    }
    st.subheader(badge_map.get(status, status))
    st.write(resp.get("answer", ""))

    if resp.get("clarification_question"):
        st.warning(f"Question de clarification : {resp['clarification_question']}")

    col_o, col_s, col_h = st.columns(3)
    with col_o:
        st.markdown("**Observations image**")
        for x in resp.get("observations_from_image", []):
            st.write(f"- {x}")
    with col_s:
        st.markdown("**Établi par les sources**")
        for x in resp.get("established_by_sources", []):
            st.write(f"- {x}")
    with col_h:
        st.markdown("**Hypothèses & Incertitudes**")
        for x in resp.get("hypotheses", []):
            st.write(f"- (Hypothèse) {x}")
        for u in resp.get("uncertainties", []):
            st.warning(u)

    # Citations & Preuves
    st.markdown("### Citations vérifiées et preuves")
    st.caption(
        f"Vérification passée : {ver.get('passed')} | "
        f"Ratio de soutien : {ver.get('citation_support_ratio', 1.0):.2f} | "
        f"Signaux injection : {len(ver.get('injection_signals', []))}"
    )
    for c in resp.get("citations", []):
        st.success(
            f"Document `{c['document_id']}` (rév. {c['revision']}) · page {c['page']} · élément `{c['element_id']}`"
        )

    with st.expander("Voir les extraits et figures récupérés", expanded=False):
        for h in res.get("retrieved_hits", []):
            st.markdown(f"**{h['document_id']} · p.{h['page']} · `{h['element_id']}` ({h['element_type']})**")
            if h.get("text"):
                st.code(h["text"][:900], language=None)
        for im in res.get("attached_images", []):
            if im.get("preview_url"):
                try:
                    raw_img = client.fetch_signed_asset(im["preview_url"])
                    st.image(raw_img, caption=f"{im['document_id']} · {im.get('figure_id') or im['element_id']} (p.{im['page']})", width=560)
                except Exception as exc:
                    st.caption(f"Aperçu image indisponible : {exc}")

    if res.get("mcp_history") or res.get("mcp_open_tickets"):
        with st.expander("Historique MCP & tickets ouverts", expanded=False):
            if res.get("mcp_history"):
                st.dataframe(pd.DataFrame(res["mcp_history"]), hide_index=True)
            if res.get("mcp_open_tickets"):
                st.dataframe(pd.DataFrame(res["mcp_open_tickets"]), hide_index=True)

    # Human-in-the-loop Ticket Approval
    if res.get("awaiting_approval") and res.get("ticket_draft"):
        draft = res["ticket_draft"]
        st.markdown("### Validation humaine requise — Brouillon de ticket")
        st.info(f"Empreinte SHA-256 du brouillon : `{draft['content_sha256']}`")
        with st.form("ticket_approval_form"):
            eq_val = st.text_input("Équipement", value=draft["equipment_id"])
            title_val = st.text_input("Titre du ticket", value=draft["title"])
            desc_val = st.text_area("Description", value=draft["description"], height=90)
            ev_val = st.text_input("Preuves (séparées par virgule)", value=", ".join(draft.get("evidence", [])))
            c1, c2 = st.columns(2)
            approve_btn = c1.form_submit_button("✅ Approuver et créer le ticket", type="primary")
            reject_btn = c2.form_submit_button("❌ Rejeter le brouillon")

        if approve_btn:
            ev_list = [x.strip() for x in ev_val.split(",") if x.strip()]
            out = client.decide_approval(
                res["trace_id"],
                approved=True,
                equipment_id=eq_val,
                title=title_val,
                description=desc_val,
                evidence=ev_list,
            )
            st.session_state["last_ask_result"] = out
            st.rerun()
        elif reject_btn:
            out = client.decide_approval(res["trace_id"], approved=False, reason="Rejeté via UI")
            st.session_state["last_ask_result"] = out
            st.rerun()

    if res.get("ticket_result"):
        tr = res["ticket_result"]
        if tr.get("created"):
            st.success(f"Ticket créé via MCP : **{tr['ticket_id']}** ({tr['title']})")
        else:
            st.warning(f"Ticket non créé : {tr.get('reason', 'Refusé')}")


def _render_moderator_sources(client: MaintiDocAPIClient, public_cfg: dict[str, Any]) -> None:
    st.subheader("Gestion des Sources RAG (Modérateur / Admin)")
    col_inj, col_sync = st.columns([3, 1])

    with col_inj.expander("➕ Injecter une nouvelle source PDF", expanded=False):
        families = [f["id"] for f in public_cfg.get("equipment_families", [])] or ["SAN", "UPS"]
        with st.form("inject_source_form"):
            doc_id = st.text_input("ID document (ex: SAN-MAN-002)")
            title = st.text_input("Titre du document")
            fam = st.selectbox("Famille d'équipement", families)
            groups = st.text_input("Groupes autorisés (séparés par virgule)", value="tech_san,lead_maintenance,admin")
            rev = st.text_input("Révision attendue", value="1.0")
            eq_ids = st.text_input("IDs équipements (optionnel)", value="SAN-LAB-2000")
            pdf_file = st.file_uploader("Fichier PDF", type=["pdf"])
            sub = st.form_submit_button("Indexer dans Qdrant + MinIO + PostgreSQL", type="primary")
        if sub:
            if not doc_id or not title or pdf_file is None:
                st.error("Veuillez remplir l'ID, le titre et sélectionner un PDF.")
            else:
                try:
                    job = client.inject_source_async(
                        document_id=doc_id,
                        title=title,
                        equipment_family=fam,
                        allowed_groups=groups,
                        expected_revision=rev,
                        equipment_ids=eq_ids,
                        pdf_bytes=pdf_file.getvalue(),
                        filename=pdf_file.name,
                    )
                    job_id = job["job_id"]
                    status_box = st.empty()
                    res: dict[str, Any] | None = None
                    while True:
                        st_job = client.get_ingest_job(job_id)
                        elapsed = st_job.get("elapsed_seconds", 0.0)
                        if st_job["status"] == "completed":
                            res = st_job["result"]
                            status_box.empty()
                            break
                        if st_job["status"] == "failed":
                            status_box.empty()
                            st.error(f"Échec d'indexation : {st_job.get('error')}")
                            break
                        status_box.info(
                            f"Extraction, OCR, PII scrub et indexation vectorielle en cours... ({elapsed:.0f}s)"
                        )
                        time.sleep(2)
                    if res is not None:
                        st.success(
                            f"Source `{res['document_id']}` indexée ({res['element_count']} éléments, "
                            f"{res['page_count']} pages)."
                        )
                        if res.get("revision_mismatch"):
                            st.warning(f"Écart de révision détecté : {res.get('revision_note')}")
                except Exception as exc:
                    st.error(f"Erreur lors de l'injection : {exc}")

    with col_sync:
        if st.button("🔄 Synchroniser connecteurs locaux"):
            with st.spinner("Synchronisation..."):
                out = client.sync_connectors()
            st.success(f"{len(out.get('synced', []))} source(s) synchronisée(s).")

    sources = client.list_sources()
    if not sources:
        st.info("Aucune source indexée pour le moment.")
        return

    st.dataframe(
        pd.DataFrame(
            [
                {
                    "ID": s["document_id"],
                    "Titre": s["title"],
                    "Famille": s["equipment_family"],
                    "Rév.": s["revision"],
                    "Écart rév.": "⚠️" if s["revision_mismatch"] else "OK",
                    "Statut": s["status"],
                    "Groupes": ", ".join(s["allowed_groups"]),
                    "Éléments": s["element_count"],
                    "Pages": s["page_count"],
                }
                for s in sources
            ]
        ),
        hide_index=True,
        use_container_width=True,
    )

    selected_id = st.selectbox("Sélectionner une source à modifier / inspecter / supprimer", [s["document_id"] for s in sources])
    sel_doc = next(s for s in sources if s["document_id"] == selected_id)
    c1, c2 = st.columns(2)
    with c1:
        with st.form("update_source_form"):
            new_groups = st.text_input("Groupes autorisés", value=", ".join(sel_doc["allowed_groups"]))
            new_status = st.selectbox("Statut", ["active", "disabled", "archived"], index=["active", "disabled", "archived"].index(sel_doc["status"]))
            new_title = st.text_input("Titre", value=sel_doc["title"])
            if st.form_submit_button("💾 Mettre à jour métadonnées & ACL"):
                client.update_source(
                    selected_id,
                    {
                        "title": new_title,
                        "status": new_status,
                        "allowed_groups": [g.strip() for g in new_groups.split(",") if g.strip()],
                    },
                )
                st.success("Source mise à jour dans PostgreSQL et Qdrant.")
                st.rerun()
    with c2:
        st.warning("La suppression retire définitivement les vecteurs Qdrant, les objets MinIO et les métadonnées SQL.")
        if st.button(f"🗑️ Supprimer définitivement `{selected_id}`"):
            client.delete_source(selected_id)
            st.success(f"Source `{selected_id}` supprimée.")
            st.rerun()

    with st.expander(f"Inspecter les éléments extraits de `{selected_id}`", expanded=False):
        elems = client.inspect_source_elements(selected_id)
        st.dataframe(pd.DataFrame(elems), hide_index=True, use_container_width=True)


def _render_monitoring(client: MaintiDocAPIClient) -> None:
    st.subheader("Monitoring Système, Sécurité & Audit")
    ov = client.monitoring_overview()

    health = ov.get("health", {})
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Qdrant", "OK" if health.get("qdrant") else "KO")
    c2.metric("Stockage Objets", "OK" if health.get("object_store") else "KO")
    c3.metric("VLM", "OK" if health.get("vlm") else "KO")
    c4.metric("MCP Serveur", "OK" if health.get("mcp") else "KO")

    m = ov.get("metrics", {})
    sec = ov.get("security", {})
    inv = ov.get("inventory", {})
    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Requêtes (runs)", m.get("total_runs", 0))
    k2.metric("Latence p50 (ms)", m.get("p50_latency_ms", 0))
    k3.metric("Latence p95 (ms)", m.get("p95_latency_ms", 0))
    k4.metric("Sources actives", f"{inv.get('active_sources', 0)}/{inv.get('total_sources', 0)}")
    k5.metric("Alertes sécurité", f"Refus: {sec.get('access_denials', 0)} · Inj: {sec.get('injection_flags', 0)}")

    st.markdown("**Versions actives :**")
    st.json(ov.get("versioning", {}))

    t_runs, t_audit = st.tabs(["Exécutions récentes", "Journal d'audit"])
    with t_runs:
        runs = client.list_runs(limit=50)
        if runs:
            st.dataframe(pd.DataFrame(runs), hide_index=True, use_container_width=True)
    with t_audit:
        events = client.list_audit(limit=100)
        if events:
            st.dataframe(pd.DataFrame(events), hide_index=True, use_container_width=True)


def _render_admin_users_and_versions(client: MaintiDocAPIClient) -> None:
    st.subheader("Administration Utilisateurs, RBAC & Versions")
    data = client.list_users()
    users = data.get("users", [])
    if users:
        st.dataframe(pd.DataFrame(users), hide_index=True, use_container_width=True)

    c1, c2 = st.columns(2)
    with c1:
        with st.form("create_user_form"):
            st.markdown("**Créer un utilisateur**")
            uname = st.text_input("Username")
            pw = st.text_input("Mot de passe (8+ car.)", type="password")
            role = st.selectbox("Rôle", ["technician", "moderator", "admin"])
            groups = st.text_input("Groupes", value="all,tech_san")
            quota = st.number_input("Quota journalier", min_value=1, max_value=10000, value=200)
            if st.form_submit_button("Créer utilisateur"):
                client.create_user(
                    {
                        "username": uname,
                        "password": pw,
                        "role": role,
                        "groups": [g.strip() for g in groups.split(",") if g.strip()],
                        "daily_quota": int(quota),
                    }
                )
                st.success(f"Utilisateur `{uname}` créé.")
                st.rerun()

    with c2:
        ov = client.monitoring_overview()
        ver = ov.get("versioning", {})
        with st.form("version_rollback_form"):
            st.markdown("**Gestion & Rollback des versions**")
            corpus_v = st.text_input("Version corpus", value=ver.get("active_corpus_version", "v1.0.0"))
            index_v = st.text_input("Version index", value=ver.get("active_index_version", "idx-v1.0.0"))
            prompt_v = st.text_input("Version prompt", value=ver.get("active_prompt_version", "v1"))
            reranker_v = st.text_input("Version reranker", value=ver.get("active_reranker_version", "pretrained-base"))
            reason = st.text_input("Motif", value="maintenance_update")
            if st.form_submit_button("Appliquer / Rollback versions"):
                client.switch_versions(
                    {
                        "active_corpus_version": corpus_v,
                        "active_index_version": index_v,
                        "active_prompt_version": prompt_v,
                        "active_reranker_version": reranker_v,
                        "reason": reason,
                    }
                )
                st.success("Versions actives mises à jour.")
                st.rerun()


def main() -> None:
    client = _get_client()
    public_cfg = _load_public_cfg(client)
    apply_company_branding(public_cfg)

    user = st.session_state.get("user")
    if not user:
        _render_login(client)
        return

    with st.sidebar:
        st.markdown(f"**Utilisateur :** `{user['username']}`")
        st.markdown(f"**Rôle :** `{user['role']}`")
        st.markdown(f"**Groupes :** `{', '.join(user.get('groups', []))}`")
        if st.button("Se déconnecter"):
            st.session_state.clear()
            st.rerun()

    role = user.get("role", "technician")
    tabs_labels = ["💬 Assistant Technique"]
    if role in ("moderator", "admin"):
        tabs_labels.extend(["📚 Sources RAG", "📊 Monitoring & Audit"])
    if role == "admin":
        tabs_labels.append("👥 Utilisateurs & Versions")

    tabs = st.tabs(tabs_labels)
    with tabs[0]:
        _render_technician_portal(client, public_cfg)
    if role in ("moderator", "admin"):
        with tabs[1]:
            _render_moderator_sources(client, public_cfg)
        with tabs[2]:
            _render_monitoring(client)
    if role == "admin":
        with tabs[3]:
            _render_admin_users_and_versions(client)


if __name__ == "__main__":
    main()

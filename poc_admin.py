# poc_admin.py
import os, json
from datetime import datetime
import streamlit as st

DATA_DIR = "data"
REQ_DIR = os.path.join(DATA_DIR, "poc_requests")
os.makedirs(REQ_DIR, exist_ok=True)

# URL de la page POC (adapter si autre port / déploiement)
POC_URL = "http://localhost:8520"  # demo_poc.py port

st.set_page_config(page_title="Admin POC — Everboarding", layout="wide")
st.title("📥 Demandes de POC — Admin")

rows = []
for rid in sorted(os.listdir(REQ_DIR), reverse=True):
    d = os.path.join(REQ_DIR, rid)
    meta_path = os.path.join(d, "meta.json")
    if not os.path.isfile(meta_path):
        continue
    try:
        meta = json.load(open(meta_path, "r", encoding="utf-8"))
    except Exception:
        continue
    created = meta.get("created_at", "")
    rows.append({
        "req_id": rid,
        "company": meta.get("company",""),
        "name": meta.get("name",""),
        "email": meta.get("email",""),
        "training_title": meta.get("training_title",""),
        "created_at": created,
        "folder": d,
        "has_pptx": meta.get("has_pptx", False),
        "has_text": meta.get("has_text", False),
    })

if not rows:
    st.info("Aucune demande pour l’instant.")
else:
    for r in rows:
        with st.expander(f"{r['created_at']} — {r['company']} — {r['name']}"):
            st.write(f"📁 Dossier : `{r['folder']}`")
            st.write(f"📧 {r['email']} — 🎓 {r['training_title']}")
            st.write(f"Pièces : PPTX={r['has_pptx']} / TEXTE={r['has_text']}")
            st.link_button("➡️ Ouvrir dans le POC", f"{POC_URL}/?req_id={r['req_id']}")

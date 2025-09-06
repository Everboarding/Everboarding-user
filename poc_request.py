# poc_request.py
# ------------------------------------------------------------
# Page "Lancer un POC" : formulaire + sauvegarde + envoi d'e-mails
# ------------------------------------------------------------
import os
import re
import json
import smtplib
from email.message import EmailMessage
from datetime import datetime
from typing import Optional

import streamlit as st

# 1) DOIT être la toute première commande Streamlit
st.set_page_config(
    page_title="Lancer un POC — Everboarding",
    page_icon="🚀",
    layout="centered",
)


# ----------------------
# Constantes / dossiers
# ----------------------
DATA_DIR = "data"
REQ_DIR = os.path.join(DATA_DIR, "poc_requests")
os.makedirs(REQ_DIR, exist_ok=True)

FREE_DOMAINS = {
    "gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "live.com",
    "icloud.com", "wanadoo.fr", "orange.fr", "free.fr", "laposte.net",
    "sfr.fr", "proton.me", "protonmail.com"
}

# ----------------------
# Utils
# ----------------------
def slug(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", (s or "").strip())
    return re.sub(r"-+", "-", s).strip("-").lower() or "x"

def valid_work_email(email: str) -> bool:
    m = re.match(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$", email or "")
    if not m:
        return False
    domain = email.split("@")[-1].lower()
    return domain not in FREE_DOMAINS

def _mail_conf():
    """
    Récupère la conf SMTP depuis [mail] en gérant MAJ/min (compat).
    Exige un mot de passe d'app Gmail (sans espaces).
    """
    mail = st.secrets.get("mail", {})
    host = mail.get("SMTP_HOST") or mail.get("host")
    port = int(mail.get("SMTP_PORT") or mail.get("port") or 587)
    user = mail.get("SMTP_USER") or mail.get("user")
    pwd  = mail.get("SMTP_PASS") or mail.get("password")  # <- sans espaces
    tls  = mail.get("SMTP_TLS")
    if tls is None:
        tls = mail.get("tls", True)

    # expéditeur : "from" ou (FROM_NAME + FROM_EMAIL)
    from_name  = mail.get("FROM_NAME", "Équipe Everboarding")
    from_email = mail.get("FROM_EMAIL") or user
    sender = mail.get("from") or f"{from_name} <{from_email}>"

    internal_to = (
        mail.get("POC_ADMIN_EMAIL") or
        mail.get("internal_to") or
        from_email
    )
    return {
        "host": host, "port": port, "user": user, "pwd": pwd,
        "tls": bool(tls), "sender": sender, "internal_to": internal_to
    }

def send_mail(subject: str, body_html: str, to: str,
              attachments: Optional[list] = None,
              cc: Optional[list] = None) -> bool:
    cfg = _mail_conf()
    host, port, user, pwd, use_tls = cfg["host"], cfg["port"], cfg["user"], cfg["pwd"], cfg["tls"]
    sender = cfg["sender"]

    if not all([host, port, user, pwd, sender]):
        st.warning("SMTP non configuré (secrets.toml). Demande sauvegardée, aucun mail envoyé.")
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg.set_content("Version texte : ouvrez en HTML.")
    msg.add_alternative(f"<html><body>{body_html}</body></html>", subtype="html")

    for att in attachments or []:
        fname, mime, b = att  # (nom, mimetype, bytes)
        maintype, _, subtype = mime.partition("/")
        msg.add_attachment(b, maintype=maintype, subtype=subtype or "octet-stream", filename=fname)

    try:
        with smtplib.SMTP(host, port, timeout=20) as s:
            if use_tls:
                s.starttls()
            s.login(user, pwd)
            s.send_message(msg)
        return True
    except Exception as e:
        st.error(f"Erreur SMTP : {e}")
        return False

# ----------------------
# UI
# ----------------------
st.title("🚀 Lancer un POC — Everboarding")
st.markdown(
    "Partagez 4 slides max (ou un extrait texte). "
    "Nous revenons vers vous sous 24h avec un mini-EVB prêt à tester."
)

with st.form("poc_form", clear_on_submit=False):
    col1, col2 = st.columns(2)
    with col1:
        company = st.text_input("Entreprise*", placeholder="Nom de l’entreprise")
        name = st.text_input("Prénom & Nom*", placeholder="Votre nom")
        role = st.text_input("Fonction", placeholder="Ex : Responsable Formation")
    with col2:
        email = st.text_input("E-mail professionnel*", placeholder="prenom.nom@entreprise.fr")
        phone = st.text_input("Téléphone (optionnel)")

    training_title = st.text_input("Intitulé de la formation (ou thème clé)*", placeholder="Ex : Management Essentials")
    notes = st.text_area("Contexte (optionnel)", height=100, placeholder="Dites-nous en 2–3 phrases vos attentes.")

    st.markdown("**Contenu source** (au moins un des deux) :")
    ppt = st.file_uploader("📂 Téléchargez un PPTX (4 slides max)", type=["pptx"])
    pasted = st.text_area("…ou collez un extrait texte (1 'slide')", height=160)

    agree = st.checkbox("J’autorise Everboarding à traiter ces données pour préparer un POC (RGPD) *")

    submitted = st.form_submit_button("📨 Envoyer ma demande")

# ----------------------
# Traitement
# ----------------------
if submitted:
    if not (company and name and training_title and valid_work_email(email) and agree and (ppt or (pasted or "").strip())):
        st.error("Merci de remplir les champs requis (email **pro**, contenu **PPTX ou texte**).")
        st.stop()

    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    rid = f"{ts}_{slug(company)}_{slug(email)}"
    dest = os.path.join(REQ_DIR, rid)
    os.makedirs(dest, exist_ok=True)

    meta = {
        "req_id": rid,
        "company": company,
        "name": name,
        "role": role,
        "email": email,
        "phone": phone,
        "training_title": training_title,
        "notes": notes,
        "created_at": datetime.utcnow().isoformat() + "Z",
        "has_pptx": bool(ppt),
        "has_text": bool((pasted or "").strip()),
    }
    with open(os.path.join(dest, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    attachments = []
    if ppt is not None:
        ppt_bytes = ppt.read()
        with open(os.path.join(dest, "slides.pptx"), "wb") as f:
            f.write(ppt_bytes)
        attachments.append((
            "slides.pptx",
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            ppt_bytes,
        ))

    if (pasted or "").strip():
        text_clean = (pasted or "").strip()
        with open(os.path.join(dest, "pasted.txt"), "w", encoding="utf-8") as f:
            f.write(text_clean)
        attachments.append(("pasted.txt", "text/plain", text_clean.encode("utf-8")))

    # Emails
    mail_cfg = _mail_conf()
    internal_to = mail_cfg["internal_to"]

    admin_html = f"""
    <h2>Nouvelle demande de POC</h2>
    <p><b>ID :</b> {rid}</p>
    <ul>
      <li><b>Entreprise :</b> {company}</li>
      <li><b>Nom :</b> {name}</li>
      <li><b>Fonction :</b> {role or "-"}</li>
      <li><b>Email :</b> {email}</li>
      <li><b>Téléphone :</b> {phone or "-"}</li>
      <li><b>Formation :</b> {training_title}</li>
    </ul>
    <p><b>Contexte :</b><br>{(notes or "").replace("\n", "<br>")}</p>
    <p>Dossier local : <code>{dest}</code></p>
    """

    ok_admin = send_mail(
        subject=f"[EVB] Demande de POC — {company}",
        body_html=admin_html,
        to=internal_to,
        attachments=attachments,
    )

    user_html = f"""
    <h2>Merci {name} !</h2>
    <p>Nous avons bien reçu votre demande de POC pour la formation <b>{training_title}</b>.</p>
    <p>Référence : <b>{rid}</b>. Nous revenons vers vous sous 24h ouvrées.</p>
    <p>— L’équipe Everboarding</p>
    """
    ok_user = send_mail(
        subject="Votre demande de POC — Everboarding",
        body_html=user_html,
        to=email,
    )

    st.success(f"✅ Demande envoyée ! Référence : **{rid}**")
    st.info("Vous recevrez un email de confirmation. Nous revenons vers vous sous 24h.")
    # adapte l’URL si ton admin tourne sur un autre port
    st.link_button("Ouvrir l’admin des demandes", "http://localhost:8513")



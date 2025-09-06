import streamlit as st
import os
import json
from datetime import datetime

# Configuration Streamlit
st.set_page_config(page_title="EVERBOARDING - Questionnaire", page_icon="🧠")
st.title("🧠 Questionnaire d’ancrage")
st.markdown("Répondez aux questions ci-dessous et validez à la fin.")

# Identité utilisateur
nom_utilisateur = st.text_input("Votre prénom ou identifiant")

# Charger dynamiquement les questions depuis le fichier généré par l'admin
json_path = "data/latest.json"

if not os.path.exists(json_path):
    st.warning("Aucun contenu d’exercice n’a encore été généré par l’administrateur.")
    st.stop()

with open(json_path, "r", encoding="utf-8") as f:
    questions = json.load(f)

# Interface de réponse
reponses = []

for i, q in enumerate(questions):
    st.markdown(f"**{q['question']}**")
    options = ["-- Sélectionner une réponse --"] + q["options"]
    choix = st.radio("", options, key=f"q{i}")
    reponses.append({
        "question": q["question"],
        "choix": choix
    })

# Afficher identifiant utilisateur
if nom_utilisateur:
    st.info(f"👤 Utilisateur : {nom_utilisateur}")

# Validation des réponses
validated = st.checkbox("✅ Valider mes réponses", key="valider_checkbox")

if validated:
    if not nom_utilisateur:
        st.warning("⚠️ Merci d'indiquer votre prénom ou identifiant.")
    elif any(rep["choix"] == "-- Sélectionner une réponse --" for rep in reponses):
        st.warning("⚠️ Merci de répondre à toutes les questions avant de valider.")
    else:
        os.makedirs("data/results", exist_ok=True)

        resultat = {
            "utilisateur": nom_utilisateur,
            "horodatage": datetime.now().isoformat(),
            "reponses": reponses
        }

        filename = f"data/results/{nom_utilisateur}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        with open(filename, "w", encoding="utf-8") as f:
            json.dump(resultat, f, ensure_ascii=False, indent=2)

        st.success("✅ Réponses enregistrées avec succès !")

import streamlit as st
import json
import os

st.set_page_config(page_title="Espace Apprenant - EVERBOARDING", layout="centered")
st.title("🎓 Espace Apprenant - EVERBOARDING")
st.markdown("Bienvenue dans votre espace de formation. Répondez aux exercices et visualisez vos résultats.")

# Simuler la sélection d'un exercice
ex_file = "data/exercices/demo_exercice.json"
if not os.path.exists(ex_file):
    st.error("Aucun exercice disponible.")
else:
    with open(ex_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    st.subheader("📘 Exercice : " + data["titre"])
    st.markdown(data["description"])

    results = {}
    with st.form("quiz_form"):
        for idx, question in enumerate(data["questions"]):
            st.markdown(f"**{idx+1}. {question['question']}**")
            response = st.radio(
                label="",
                options=question["choices"],
                key=f"q{idx}"
            )
            results[f"q{idx}"] = response
        submitted = st.form_submit_button("📩 Envoyer mes réponses")

    if submitted:
        score = 0
        total = len(data["questions"])
        st.success("✅ Réponses envoyées ! Voici vos résultats :")
        for idx, question in enumerate(data["questions"]):
            correct = question["correct"]
            user = results[f"q{idx}"]
            if user == correct:
                st.markdown(f"**{idx+1}. Bonne réponse ✅**")
                score += 1
            else:
                st.markdown(f"**{idx+1}. Mauvaise réponse ❌** — bonne réponse : {correct}")
        st.markdown(f"### 🏁 Score : {score}/{total}")

    # Compléments pédagogiques
    if "complements" in data:
        st.markdown("### 📎 Compléments pédagogiques")
        for comp in data["complements"]:
            st.markdown(f"- [{comp['titre']}]({comp['lien']})")

    # Accès expert RH
    st.markdown("---")
    st.markdown("👤 Vous avez une question ? Contactez un expert RH : [Envoyer un message](mailto:expert.rh@entreprise.com)")

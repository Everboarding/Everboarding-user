import os
import json
import streamlit as st
from openai import OpenAI
import uuid  # pour éviter les clés partagées entre exercices

st.set_page_config(page_title="Espace Apprenant - EVERBOARDING")
st.title("🎓 Espace Apprenant - Exercices d’ancrage")

# 📥 Chargement des exercices validés
if not os.path.exists("data/exercices_valides.json"):
    st.error("Aucun exercice validé n’a encore été publié.")
    st.stop()

with open("data/exercices_valides.json", "r", encoding="utf-8") as f:
    data = json.load(f)

themes = [item["theme"] for item in data]
selected_theme = st.selectbox("📚 Choisissez un thème", themes)

theme_data = next((item for item in data if item["theme"] == selected_theme), None)
if not theme_data:
    st.warning("Aucun exercice pour ce thème.")
    st.stop()

exercises = theme_data["exercises"]
total_exercises = len(exercises)

# 🔐 API GPT
api_key = st.secrets["OPENAI_API_KEY"] if "OPENAI_API_KEY" in st.secrets else os.getenv("OPENAI_API_KEY")
client = OpenAI(api_key=api_key)

# 🔁 Initialisation
if "score" not in st.session_state:
    st.session_state.score = 0
if "current" not in st.session_state:
    st.session_state.current = 0
if "feedback" not in st.session_state:
    st.session_state.feedback = None

def reset_state():
    st.session_state.score = 0
    st.session_state.current = 0
    st.session_state.feedback = None

# 🧪 Affichage de l’exercice en cours
if st.session_state.current < total_exercises:
    ex = exercises[st.session_state.current]
    st.subheader(f"📝 Exercice {st.session_state.current + 1} sur {total_exercises}")
    st.markdown(f"**Type** : {ex['type']}")
    st.markdown(f"**Question** : {ex['question']}")

    user_answer = None
    correct = False
    input_key = f"q_{st.session_state.current}_{uuid.uuid4()}"

    # -------- QCM --------
    if ex["type"] == "Multiple Choice":
        options = ["-- Faites un choix --"] + ex["options"]
        user_answer = st.radio("Choisissez une réponse :", options, key=input_key)

        if user_answer != "-- Faites un choix --":
            validate = st.button("✅ Valider ma réponse")
            if validate:
                if user_answer == ex["answer"]:
                    st.session_state.feedback = ("success", "✅ Bonne réponse !")
                    correct = True
                else:
                    st.session_state.feedback = ("error", f"❌ Mauvaise réponse. Réponse attendue : {ex['answer']}")
                    correct = False

    # -------- Texte à trous --------
    elif ex["type"] == "Fill-in-the-blank":
        user_answer = st.text_input("Complétez :", key=input_key)
        validate = st.button("✅ Valider ma réponse")
        if validate:
            if user_answer.strip().lower() == ex["answer"].strip().lower():
                st.session_state.feedback = ("success", "✅ Bonne réponse !")
                correct = True
            else:
                st.session_state.feedback = ("error", f"❌ Mauvaise réponse. Réponse attendue : {ex['answer']}")
                correct = False

    # -------- Open Question --------
    else:
        user_answer = st.text_area("Votre réponse :", height=150, key=input_key)
        if st.button("✅ Soumettre ma réponse"):
            with st.spinner("Analyse de votre réponse..."):
                prompt = f"""
Tu es un correcteur d'exercices pédagogiques.

Question : {ex['question']}
Réponse attendue (exemple) : {ex['answer']}
Réponse de l'apprenant : {user_answer}

Évalue la qualité de la réponse de l'apprenant :
- Donne une **note sur 5**
- Puis un **commentaire pédagogique court**

Réponds au format JSON :
{{ "note": 3, "commentaire": "Bonne idée mais trop imprécise." }}
"""
                try:
                    response = client.chat.completions.create(
                        model="gpt-4",
                        messages=[
                            {"role": "system", "content": "Tu es un expert en pédagogie."},
                            {"role": "user", "content": prompt}
                        ],
                        temperature=0.4
                    )
                    result = json.loads(response.choices[0].message.content.strip())
                    st.success(f"✅ Note : {result['note']} / 5")
                    st.info(f"💡 Commentaire : {result['commentaire']}")
                    st.session_state.feedback = None
                    correct = None
                except Exception as e:
                    st.error(f"Erreur GPT : {e}")
                    correct = None

    # ✅ Feedback après clic uniquement
    if st.session_state.feedback:
        msg_type, msg = st.session_state.feedback
        getattr(st, msg_type)(msg)

    # ➡️ Bouton suivant
    if st.button("➡️ Passer à l’exercice suivant"):
        if correct is True:
            st.session_state.score += 1
        st.session_state.current += 1
        st.session_state.feedback = None
        st.rerun()

else:
    # 🎉 Résultat final
    st.subheader("🎉 Vous avez terminé ce thème !")
    st.success(f"✅ Score final : {st.session_state.score} / {total_exercises}")
    st.button("🔁 Recommencer", on_click=reset_state)


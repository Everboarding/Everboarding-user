import streamlit as st

# Config
st.set_page_config(page_title="EVERBOARDING - Questionnaire", page_icon="🧠")
st.title("🧠 Questionnaire d’ancrage")
st.markdown("Répondez aux questions ci-dessous et validez à la fin.")

# Questions (en dur pour le POC)
questions = {
    1: {
        "question": "Qu'est-ce que l'intelligence managériale ?",
        "options": [
            "a) Capacité à donner des ordres",
            "b) Capacité à se détendre et à ne rien faire",
            "c) Capacité à mettre en œuvre la meilleure réponse à une situation donnée"
        ]
    },
    2: {
        "question": "Quelle est l’une des caractéristiques de l’intelligence managériale ?",
        "options": [
            "a) Favorise l’implication personnelle du manager",
            "b) Favorise le favoritisme",
            "c) Favorise la procrastination"
        ]
    },
    3: {
        "question": "Quels sont les trois moindres coûts d’un management efficace ?",
        "options": [
            "a) Coûts économiques, sociaux et en stress",
            "b) Coûts de la pause café, du déjeuner, et des imprimantes"
        ]
    }
}

# Affichage des questions
for i, q in questions.items():
    st.radio(q["question"], q["options"], key=f"q{i}", index=None)


# Soumission
if st.checkbox("✅ Valider mes réponses", key="submitted"):
    st.markdown("## Résultats 🧠")

    bonnes_reponses = {
        1: "c) Capacité à mettre en œuvre la meilleure réponse à une situation donnée",
        2: "a) Favorise l’implication personnelle du manager",
        3: "a) Coûts économiques, sociaux et en stress"
    }

    for i in questions:
        user_answer = st.session_state.get(f"q{i}", "")
        bonne = bonnes_reponses[i]

        if user_answer == bonne:
            st.success(f"✅ Q{i} : Bonne réponse !")
        else:
            st.error(f"❌ Q{i} : Mauvaise réponse.")
            st.info(f"✔️ Bonne réponse : {bonne}")

import streamlit as st

st.set_page_config(page_title="QCM - Everboarding", page_icon="🧠")

st.title("🧠 Questionnaire d’ancrage")
st.markdown("Répondez aux questions ci-dessous et validez à la fin.")

# Exemple de questions
questions = [
    {
        "question": "Qu'est-ce que l'intelligence managériale ?",
        "options": [
            "a) Capacité à donner des ordres",
            "b) Capacité à se détendre et à ne rien faire",
            "c) Capacité à mettre en œuvre la meilleure réponse à une situation donnée"
        ],
        "answer": "c) Capacité à mettre en œuvre la meilleure réponse à une situation donnée"
    },
    {
        "question": "Quelle est l’une des caractéristiques de l’intelligence managériale ?",
        "options": [
            "a) Favorise l’implication personnelle du manager",
            "b) Favorise le favoritisme",
            "c) Favorise la procrastination"
        ],
        "answer": "a) Favorise l’implication personnelle du manager"
    },
    {
        "question": "Quels sont les trois moindres coûts d’un management efficace ?",
        "options": [
            "a) Coûts économiques, sociaux et en stress",
            "b) Coûts de la pause café, du déjeuner, et des imprimantes"
        ],
        "answer": "a) Coûts économiques, sociaux et en stress"
    }
]

# Formulaire de réponses
user_answers = []
with st.form("qcm_form"):
    for idx, q in enumerate(questions):
        user_answer = st.radio(
    f"**{idx+1}. {q['question']}**", 
    q["options"], 
    key=idx,
    index=None
)

        user_answers.append(user_answer)

    submitted = st.form_submit_button("✅ Valider mes réponses")

# Évaluation
if submitted:
    if None in user_answers:
        st.warning("Merci de répondre à toutes les questions avant de valider.")
    else:
        score = sum(
            user_answers[i] == questions[i]["answer"]
            for i in range(len(questions))
        )
        st.success(f"Votre score est : {score} / {len(questions)}")


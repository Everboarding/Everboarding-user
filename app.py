import os
import uuid
import streamlit as st
from pptx import Presentation
from dotenv import load_dotenv
from openai import OpenAI

# Charger les variables d’environnement
load_dotenv()
api_key = os.getenv("OPENAI_API_KEY")
client = OpenAI(api_key=api_key)

# Interface Streamlit
st.set_page_config(page_title="EVERBOARDING - Générateur d'exercices d’ancrage")
st.title("📚 EVERBOARDING - Générateur d'exercices d’ancrage")
st.markdown("Bienvenue ! Déposez un support de formation pour générer automatiquement des exercices d’ancrage adaptés.")
st.markdown("---")

uploaded_file = st.file_uploader("📎 Déposez un fichier pédagogique (.pptx)", type=["pptx"])
texte_extrait = ""

if uploaded_file:
    temp_dir = "temp_uploads"
    os.makedirs(temp_dir, exist_ok=True)
    unique_filename = f"{uuid.uuid4()}.pptx"
    temp_path = os.path.join(temp_dir, unique_filename)

    with open(temp_path, "wb") as f:
        f.write(uploaded_file.getbuffer())

    st.success(f"Fichier reçu : {uploaded_file.name}")
    st.info("📄 Extraction du contenu en cours...")

    ppt = Presentation(temp_path)
    for slide in ppt.slides:
        for shape in slide.shapes:
            if hasattr(shape, "text"):
                texte_extrait += shape.text + "\n"

    st.markdown("### 📝 Contenu extrait")
    st.text_area("Texte brut extrait du support :", value=texte_extrait, height=300)

    os.remove(temp_path)

# Génération d'exercices
# ... tout ton code au-dessus reste inchangé

# Bouton génération d'exercices
if st.button("🎯 Générer des exercices d’ancrage") and texte_extrait:
    with st.spinner("Génération en cours…"):
        texte_limite = texte_extrait[:3000]

        prompt = f"""
        Voici un extrait de support de formation :
        {texte_limite}

        Génère :
        1. 3 QCM avec 3 propositions chacun (indique la bonne réponse)
        2. 2 phrases à trou à compléter
        3. 1 situation à analyser avec une question ouverte

        Format lisible pour un formateur RH.
        """

        try:
            response = client.chat.completions.create(
                model="gpt-4",
                messages=[
                    {"role": "system", "content": "Tu es un formateur expert en pédagogie active."},
                    {"role": "user", "content": prompt}
                ]
            )
            result = response.choices[0].message.content
            st.markdown("### 🧠 Exercices générés")
            st.text_area("Résultat généré :", value=result, height=400)

            # ---- Affichage du questionnaire uniquement ici ----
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

            st.markdown("## 🧠 Questionnaire d’ancrage")
            st.markdown("Répondez aux questions ci-dessous et validez à la fin.")

            for i, q in questions.items():
                st.radio(q["question"], q["options"], key=f"q{i}")

            if st.checkbox("Valider mes réponses", key="submitted"):
                bonnes_reponses = {
                    1: "c) Capacité à mettre en œuvre la meilleure réponse à une situation donnée",
                    2: "a) Favorise l’implication personnelle du manager",
                    3: "a) Coûts économiques, sociaux et en stress"
                }

                st.write("## Résultats 🧠")

                for i in questions:
                    user_answer = st.session_state.get(f"q{i}", "")
                    bonne = bonnes_reponses[i]

                    if user_answer == bonne:
                        st.success(f"✅ Q{i} : Bonne réponse !")
                    else:
                        st.error(f"❌ Q{i} : Mauvaise réponse.")
                        st.info(f"✔️ Bonne réponse : {bonne}")

        except Exception as e:
            st.error(f"Erreur lors de l'appel à l'API OpenAI : {str(e)}")

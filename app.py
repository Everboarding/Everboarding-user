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

# Upload du fichier
uploaded_file = st.file_uploader("📎 Déposez un fichier pédagogique (.pptx)", type=["pptx"])

# Initialiser la variable globale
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

# Bouton génération d'exercices
if st.button("🎯 Générer des exercices d’ancrage") and texte_extrait:
    with st.spinner("Génération en cours…"):

        # Limiter la taille du texte pour ne pas dépasser les limites GPT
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

        except Exception as e:
            st.error(f"Erreur lors de l'appel à l'API OpenAI : {str(e)}")

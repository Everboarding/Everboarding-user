import json
import re
import time
from openai import OpenAI

client = OpenAI()


def clean_response_text(text):
    """
    Nettoie une sortie LLM en extrayant un objet JSON valide, même s'il est précédé ou suivi de texte.
    """
    json_match = re.search(r"\{\s*\"themes\"\s*:\s*\[.*?\]\s*\}", text, re.DOTALL)
    if json_match:
        return json_match.group(0)
    return None


def parse_themes_from_response(text):
    """
    Essaie d'extraire les themes depuis une sortie LLM, même si elle est mal formatée.
    """
    cleaned = clean_response_text(text)
    if not cleaned:
        raise ValueError("Réponse non exploitable (pas de JSON détecté)")
    try:
        return json.loads(cleaned)["themes"]
    except Exception as e:
        raise ValueError(f"Erreur JSON : {e}")


def call_openai_for_themes(titre, contenu, max_retries=2, wait_time=2):
    prompt = f"""
    Voici le titre et le contenu d'une slide de formation :
    Titre : {titre}
    Contenu : {contenu}

    Quels sont les thèmes pédagogiques abordés ?
    Donne 1 à 2 mots-clés maximum, au format JSON :
    {{ "themes": ["thème 1", "thème 2"] }}
    """
    
    for attempt in range(max_retries):
        try:
            response = client.chat.completions.create(
                model="gpt-4",
                messages=[
                    {"role": "system", "content": "Tu es un expert en ingénierie pédagogique."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.3
            )
            return parse_themes_from_response(response.choices[0].message.content.strip())
        except Exception as e:
            if attempt < max_retries - 1:
                time.sleep(wait_time)
            else:
                raise e

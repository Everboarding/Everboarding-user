# demo_poc.py
# POC Everboarding — Génération de micro-exercices à partir de 4 slides max

import os
import io
import re
import json
import unicodedata
from datetime import datetime
from typing import List, Dict, Any

from pptx import Presentation
import streamlit as st

# =============== Config de page ===============
st.set_page_config(page_title="POC Everboarding — 4 slides ➜ micro-exos", layout="wide")
st.title("🧪 POC Everboarding — Générer des micro-exercices à partir de 4 slides max")

DATA_DIR = "data"
os.makedirs(DATA_DIR, exist_ok=True)

# =============== Helpers génériques ===============
def _strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", str(s)) if not unicodedata.combining(c))

def normalize_space(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())

def has_numbers_or_steps(text: str) -> bool:
    """Heuristique : y a-t-il signes de 'processus' ?"""
    t = _strip_accents(text.lower())
    if re.search(r"\d\.", t) or re.search(r"\betape[s]?\b", t) or re.search(r"\bprocessus\b", t):
        return True
    # listes numérotées type "1)" "2/" etc.
    if re.search(r"(^|\s)(\d{1,2}[\)\.\-/])", t):
        return True
    return False

def looks_like_method(text: str) -> bool:
    """Heuristique : termes usuels de méthodes/modèles"""
    t = _strip_accents(text.lower())
    keywords = [
        "pyramide", "maslow", "cycle", "roue", "diagramme", "matrice",
        "modele", "framework", "grille", "graphique", "courbe", "diagram"
    ]
    return any(k in t for k in keywords)

def soft_or_people(text: str) -> bool:
    t = _strip_accents(text.lower())
    return any(k in t for k in ["communication", "cooperation", "collaboration", "manager", "leadership", "conflit"])

# =============== Extraction textes ===============
def extract_text_from_pptx(uploaded_file) -> List[Dict[str, str]]:
    """Retourne jusqu'à 4 slides sous forme [{'title':..., 'body':...}]"""
    prs = Presentation(uploaded_file)
    slides = []
    for i, slide in enumerate(prs.slides):
        if i >= 4:
            break
        title = ""
        if getattr(slide.shapes, "title", None) and getattr(slide.shapes.title, "text", None):
            title = normalize_space(slide.shapes.title.text)
        parts = []
        for shape in slide.shapes:
            if hasattr(shape, "has_text_frame") and shape.has_text_frame:
                if shape.text:
                    parts.append(normalize_space(shape.text))
        body = normalize_space("\n".join([p for p in parts if p and p != title]))
        slides.append({"title": title or f"Slide {i+1}", "body": body})
    return slides

# =============== Extraction thèmes (local) ===============
STOP = set("""
les des une un le la de du au aux d’ d' et ou où pour avec sans dans par sur entre selon
ce cette ces en à a vos nos leurs leur il elle ils elles nous vous je tu on plus moins très
tout tous toutes ainsi comme afin ne pas ni soit être avoir faire pouvoir devoir aller venir
""".split())
TOKEN_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9]+")

NOISE = {"slide","page","ref","réf","annexe","exemple","doc","docs","document","code","id","version","index",
          "sommaire","table","tableau","chapitre","section","bon","ok","todo","tbd","draft","template","current","modification","rapide"}

GENERIC = {"introduction","conclusion","agenda","summary","objectif","objectifs"}

def tokens(s: str) -> List[str]:
    toks = [t.lower() for t in TOKEN_RE.findall(_strip_accents(s))]
    out = []
    for t in toks:
        if t in STOP or t in NOISE or t in GENERIC:
            continue
        if t.isdigit() and len(t) >= 3:
            continue
        if len(t) < 3:
            continue
        out.append(t)
    return out

def local_extract_themes(slides: List[Dict[str, str]], k_min=4, k_max=6) -> List[str]:
    bag = []
    for s in slides:
        bag += tokens(s["title"] + " " + s["body"])
    freqs = {}
    for w in bag:
        freqs[w] = freqs.get(w, 0) + 1
    ranked = sorted(freqs.items(), key=lambda x: (-x[1], x[0]))[:50]
    # recompose bigrams sur la base des co-occurrences simples
    words = [w for w,_ in ranked]
    candidates = []
    for w in words:
        candidates.append(w)
    # Humanisation simple
    human = []
    for c in candidates:
        label = c.capitalize()
        if label.lower() in GENERIC or label.lower() in NOISE:
            continue
        if all(_strip_accents(label.lower()) != _strip_accents(h.lower()) for h in human):
            human.append(label)
        if len(human) >= k_max:
            break
    # fallback
    if len(human) < k_min:
        # ajouter titres de slides
        for s in slides:
            t = normalize_space(s["title"]).strip()
            if t and all(_strip_accents(t.lower()) != _strip_accents(h.lower()) for h in human):
                human.append(t)
            if len(human) >= k_min:
                break
    return human[:k_max]

# =============== Génération d'exercices (heuristiques) ===============
DISTRACTORS = [
    "Qualité", "Processus", "Ressources", "Planification", "Indicateurs",
    "Communication", "Leadership", "Conformité", "Sécurité", "Budget"
]

def build_qcm(theme: str, vocab: List[str]) -> Dict[str, Any]:
    d = []
    # Pool: vocab + distracteurs curated
    pool = [w for w in vocab if _strip_accents(w.lower()) != _strip_accents(theme.lower())]
    pool += DISTRACTORS
    # un peu de diversité
    seen = set()
    for w in pool:
        lw = _strip_accents(w.lower())
        if lw in seen or lw == _strip_accents(theme.lower()):
            continue
        seen.add(lw)
        d.append(w)
        if len(d) >= 3:
            break
    opts = [theme] + d
    # ordonner stablement (mais pas toujours thème en haut)
    opts = list(dict.fromkeys(opts))[:4]
    return {
        "type": "QCM",
        "theme": theme,
        "question": f"Quel terme décrit le mieux « {theme} » ?",
        "options": opts,
        "answer": theme
    }

def build_open(theme: str, slide_texts: List[str]) -> Dict[str, Any]:
    body = " ".join(slide_texts).lower()
    if has_numbers_or_steps(body):
        q = f"En 5–8 lignes, décris les **étapes clés** d’un processus lié à « {theme} » dans ton contexte. Précise l’ordre et 1 indicateur de réussite."
    elif looks_like_method(body):
        q = f"En 5–8 lignes, **résume la méthode ou le modèle** associé à « {theme} » et propose **comment l’appliquer** dans votre activité."
    elif soft_or_people(body):
        q = f"Décris **deux actions concrètes** à mettre en place cette semaine pour améliorer « {theme} » au sein de ton équipe, avec **indicateurs**."
    else:
        q = f"Explique **deux leviers concrets** pour progresser sur « {theme} » et **comment mesurer** l’impact dans 30 jours."
    return {
        "type": "Question ouverte",
        "theme": theme,
        "question": q,
        "expected": f"Réponse structurée avec contexte, 2–3 actions, et 1–2 indicateurs reliés à « {theme} »."
    }

def vocab_from_slides(slides: List[Dict[str,str]]) -> List[str]:
    bag = []
    for s in slides:
        bag += tokens(s["title"] + " " + s["body"])
    top = sorted({w.capitalize() for w in bag})[:50]
    return top

def generate_exercises(themes: List[str], slides: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    exos = []
    vocab = vocab_from_slides(slides)
    slide_texts = [s["title"] + " " + s["body"] for s in slides]
    for th in themes:
        exos.append(build_qcm(th, vocab))
        exos.append(build_open(th, slide_texts))
    # Ajout champs de gestion
    for i, e in enumerate(exos):
        e["id"] = f"exo_{i+1}"
        e["keep"] = True
    return exos

# =============== Query params Utils ===============
def get_query_params() -> dict:
    """Compat récent/ancien Streamlit"""
    try:
        return dict(st.query_params)
    except Exception:
        try:
            qp = st.experimental_get_query_params()
            return {k: (v[0] if isinstance(v, list) and v else v) for k, v in qp.items()}
        except Exception:
            return {}

# =============== Session state init ===============
if "poc_slides" not in st.session_state:
    st.session_state["poc_slides"] = []
if "poc_themes" not in st.session_state:
    st.session_state["poc_themes"] = []
if "poc_exercises" not in st.session_state:
    st.session_state["poc_exercises"] = []

params = get_query_params()

# =============== 1) Importer un PPTX (4 slides) ou coller texte ===============
st.header("1) Importer vos 4 slides (PPTX) **ou** coller du texte")
col_u, col_t = st.columns([2, 1])
with col_u:
    up = st.file_uploader("📂 Drag and drop un fichier .pptx", type=["pptx"])
    if up is not None:
        try:
            slides = extract_text_from_pptx(up)
            st.session_state["poc_slides"] = slides
            st.success(f"✅ {len(slides)} slides extraits (max 4).")
        except Exception as e:
            st.error(f"❌ Impossible de lire ce PPTX : {e}")

with col_t:
    pasted = st.text_area("…ou collez un court contenu (1 'slide')", height=150, placeholder="Collez ici quelques paragraphes…")
    if st.button("📄 Utiliser ce texte (1 'slide')"):
        if pasted.strip():
            st.session_state["poc_slides"] = [{"title": "Texte collé", "body": normalize_space(pasted)}]
            st.success("✅ 1 'slide' créé depuis le texte collé.")
        else:
            st.warning("Collez du texte d'abord.")

# Aperçu :
if st.session_state["poc_slides"]:
    st.caption("Aperçu des extraits analysés (tronqués) :")
    for i, s in enumerate(st.session_state["poc_slides"], start=1):
        with st.expander(f"Slide {i} — {s['title']}", expanded=(i==1)):
            st.write((s["body"] or "")[:1200] + ("…" if len(s["body"]) > 1200 else ""))

# =============== 2) Extraire les thèmes ===============
st.header("2) Extraire les thèmes")
if not st.session_state["poc_slides"]:
    st.info("Importez d'abord des slides pour extraire des thèmes.")
else:
    use_ai = st.checkbox("Activer l’IA (si clé OpenAI dispo)", value=False)
    if st.button("🧠 Extraire les thèmes à partir des slides"):
        # Dans ce POC, on reste sur l'extraction locale (simple & robuste).
        themes = local_extract_themes(st.session_state["poc_slides"])
        if not themes:
            st.warning("Aucun thème détecté. Modifiez manuellement ci-dessous.")
        st.session_state["poc_themes"] = themes

    # Edition manuelle
    if st.session_state["poc_themes"]:
        st.success("Thèmes proposés ! Modifiables ci-dessous.")
        cols = st.columns(2)
        new_themes = []
        for i, th in enumerate(st.session_state["poc_themes"], start=1):
            with cols[(i-1) % 2]:
                val = st.text_input(f"Thème {i}", value=th, key=f"th_{i}")
                if val.strip():
                    new_themes.append(val.strip())
        st.session_state["poc_themes"] = new_themes

# =============== 3) Générer des exercices ===============
st.header("3) Générer des exercices")
if not st.session_state["poc_themes"]:
    st.info("Ajoutez ou extrayez d’abord quelques thèmes.")
else:
    if st.button("⚙️ Générer **2 exercices** par thème"):
        exos = generate_exercises(st.session_state["poc_themes"], st.session_state["poc_slides"])
        st.session_state["poc_exercises"] = exos
        st.success(f"✅ {len(exos)} exercices générés.")

# =============== 4) Essayer & valider (POC = Admin + Apprenant) ===============
st.header("4) Essayer & régler (garder / modifier / supprimer)")

def validate_qcm(exo_id: str, answer: str, correct: str):
    k = f"ans_{exo_id}"
    if st.button("✅ Valider", key=f"val_{exo_id}"):
        if not answer:
            st.warning("Choisissez une réponse.")
            return
        if _strip_accents(answer.lower()) == _strip_accents(correct.lower()):
            st.success("Bonne réponse ✅")
        else:
            st.error(f"Mauvaise réponse ❌ — attendu : {correct}")

def render_exercise_card(exo: Dict[str, Any]):
    st.markdown(f"### 🎯 Thème : {exo['theme']}")
    st.markdown(f"**Type** : {exo['type']}")

    # ----- QCM -----
    if exo["type"].lower().startswith("qcm"):
        st.markdown(f"**Question** : {exo['question']}")
        opts = exo.get("options", [])
        # pour re-rendu stable
        radio_key = f"radio_{exo['id']}"
        try:
            selected = st.radio("Choisissez une réponse :", opts, index=None, key=radio_key)
        except TypeError:
            # compat index=None si version ancienne
            placeholder = "— Sélectionnez —"
            selected = st.radio("Choisissez une réponse :", [placeholder] + opts, index=0, key=radio_key)
            selected = None if selected == placeholder else selected
        validate_qcm(exo["id"], selected, exo.get("answer", ""))

        # Admin POC : options
        with st.expander("⚙️ Régler / modifier cet exercice"):
            exo["keep"] = st.checkbox("✅ Conserver cet exercice", value=exo.get("keep", True), key=f"keep_{exo['id']}")
            new_q = st.text_input("Modifier la question :", exo["question"], key=f"editq_{exo['id']}")
            new_opts = st.text_area("Modifier les options (séparées par des lignes) :", "\n".join(opts), key=f"edito_{exo['id']}")
            new_ans = st.text_input("Réponse correcte :", exo.get("answer", ""), key=f"edita_{exo['id']}")
            if st.button("💾 Enregistrer les modifications", key=f"save_{exo['id']}"):
                exo["question"] = new_q.strip() or exo["question"]
                exo["options"] = [o.strip() for o in new_opts.splitlines() if o.strip()] or exo["options"]
                exo["answer"] = new_ans.strip() or exo["answer"]
                st.success("Modifications enregistrées.")

        # Affichage attendu (POC)
        st.caption(f"ℹ️ Réponse attendue : **{exo.get('answer','')}**")

    # ----- Open -----
    else:
        st.markdown(f"**Question** : {exo['question']}")
        txt_key = f"open_{exo['id']}"
        user_txt = st.text_area("Votre réponse :", height=140, key=txt_key)
        if st.button("💾 Enregistrer la réponse", key=f"saveans_{exo['id']}"):
            st.success("Réponse enregistrée ✅")

        with st.expander("⚙️ Régler / modifier cet exercice"):
            exo["keep"] = st.checkbox("✅ Conserver cet exercice", value=exo.get("keep", True), key=f"keep_{exo['id']}")
            new_q = st.text_input("Modifier la question :", exo["question"], key=f"editq_{exo['id']}")
            new_exp = st.text_area("Attendus / éléments attendus :", exo.get("expected",""), key=f"editexp_{exo['id']}")
            if st.button("💾 Enregistrer les modifications", key=f"save_{exo['id']}"):
                exo["question"] = new_q.strip() or exo["question"]
                exo["expected"] = new_exp.strip() or exo.get("expected","")
                st.success("Modifications enregistrées.")

        if exo.get("expected"):
            st.caption(f"ℹ️ Attendus : {exo['expected']}")

# rendu
exos = st.session_state.get("poc_exercises", [])
if not exos:
    st.info("💡 Générez des exercices, puis testez-les ici.")
else:
    # groupé par thème pour un rendu lisible
    by_theme: Dict[str, List[Dict[str, Any]]] = {}
    for e in exos:
        by_theme.setdefault(e["theme"], []).append(e)

    for theme, items in by_theme.items():
        st.subheader(f"📚 {theme}")
        for ex in items:
            with st.container():
                render_exercise_card(ex)
            st.markdown("---")

    # Action globale : exporter le jeu POC retenu
    kept = [e for e in exos if e.get("keep", True)]
    if kept:
        colA, colB = st.columns([1,1])
        with colA:
            st.success(f"Exercices retenus : {len(kept)} / {len(exos)}")
        with colB:
            export = st.button("📤 Exporter le POC retenu (JSON)")
        if export:
            payload = {
                "created_at": datetime.utcnow().isoformat() + "Z",
                "slides_used": st.session_state.get("poc_slides", []),
                "themes": st.session_state.get("poc_themes", []),
                "exercises": kept,
            }
            fname = os.path.join(DATA_DIR, f"poc_export_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.json")
            with open(fname, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            st.success(f"JSON exporté : `{fname}`")
    else:
        st.warning("Aucun exercice retenu pour export.")

st.caption("💡 POC : extraction locale + heuristiques. L’IA peut être branchée pour enrichir thèmes et feedbacks.")
# --- auto-préchargement depuis une demande POC ---
REQ_DIR = "data/poc_requests"
req_id = params.get("req_id")
if req_id:
    folder = os.path.join(REQ_DIR, req_id)
    meta_path = os.path.join(folder, "meta.json")
    if os.path.isfile(meta_path):
        meta = json.load(open(meta_path, "r", encoding="utf-8"))
        # Charger le PPTX s’il existe
        ppt_path = os.path.join(folder, "slides.pptx")
        pasted_path = os.path.join(folder, "pasted.txt")

        if os.path.isfile(ppt_path):
            with open(ppt_path, "rb") as f:
                from io import BytesIO
                st.session_state["poc_slides"] = extract_text_from_pptx(BytesIO(f.read()))
        elif os.path.isfile(pasted_path):
            txt = open(pasted_path, "r", encoding="utf-8").read()
            st.session_state["poc_slides"] = [{"title": "Texte collé", "body": txt}]
        st.toast(f"Demande {req_id} chargée", icon="✅")


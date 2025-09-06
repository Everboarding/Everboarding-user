# admin.py
import os
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import List, Dict, Any, Tuple
from datetime import date

import streamlit as st
from pptx import Presentation

# =====================================================
# EVERBOARDING — Admin (Local/Cloud) + Cadre 3 semaines par défaut
# - Upload PPTX → extraction des slides
# - Mode LOCAL/CLOUD (GPT-4o) pour thèmes + exercices
# - Validation manuelle & publication en **liste plate**
#   -> data/exercices_valides.json
# - 🧹 Maintenance (purge themes/exercices brouillons)
# - 🗓️ Cadre temporel par défaut (3 semaines à partir d’aujourd’hui)
#   -> data/planning.json : {enabled, start_date, weeks}
# =====================================================

st.set_page_config(page_title="Espace Admin - EVERBOARDING", layout="wide")
st.title("🧠 Génération d'exercices d’ancrage — Admin")

DATA_DIR = "data"
os.makedirs(DATA_DIR, exist_ok=True)

THEMES_PATH = os.path.join(DATA_DIR, "themes.json")
DRAFT_PATH = os.path.join(DATA_DIR, "exercices.json")
PUBLISH_PATH = os.path.join(DATA_DIR, "exercices_valides.json")
MODE_PATH = os.path.join(DATA_DIR, "mode.json")
PLANNING_PATH = os.path.join(DATA_DIR, "planning.json")

# =========================
#   TOGGLE MODE LOCAL/CLOUD
# =========================
try:
    default_mode = json.load(open(MODE_PATH, "r", encoding="utf-8")).get("mode", "local")
except Exception:
    default_mode = "local"

mode_local = st.sidebar.toggle("🔌 Mode local (aucun token OpenAI)", value=(default_mode == "local"))
json.dump({"mode": "local" if mode_local else "cloud"}, open(MODE_PATH, "w", encoding="utf-8"))

client = None
if not mode_local:
    try:
        from openai import OpenAI
        api_key = st.secrets.get("OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY")
        if api_key:
            client = OpenAI(api_key=api_key)
        else:
            st.warning("⚠️ Clé OpenAI absente → bascule en mode local.")
            mode_local = True
    except Exception as e:
        st.warning(f"⚠️ Lib OpenAI indisponible ({e}) → bascule en mode local.")
        mode_local = True

# --- 🧹 Maintenance ---
st.sidebar.markdown("### 🧹 Maintenance")
if st.sidebar.button("🧹 Effacer les brouillons (themes/exercices)"):
    for p in (THEMES_PATH, DRAFT_PATH):
        try:
            os.remove(p)
        except FileNotFoundError:
            pass
    for k in ["slides", "themes", "validated_themes", "exercises_flat"]:
        st.session_state.pop(k, None)
    st.success("Brouillons effacés.")
    st.rerun()

# =========================
#   HELPERS
# =========================
def extract_json(text: str, key_hint: str = None):
    """Extrait un bloc JSON potentiel, tolérant aux réponses verbeuses."""
    try:
        if key_hint in ("themes", "exercices"):
            pattern = r'{\s*"' + re.escape(key_hint) + r'"\s*:\s*\[.*?\]}'
            m = re.search(pattern, text, re.DOTALL)
            if m:
                return json.loads(m.group())
        m = re.search(r'{.*}', text, re.DOTALL)
        if m:
            return json.loads(m.group())
        return json.loads(text)
    except Exception:
        return {"themes": []} if key_hint == "themes" else {"exercices": []}

@dataclass
class Slide:
    idx: int
    title: str
    text: str

def extract_slides(prs: Presentation) -> List[Slide]:
    slides: List[Slide] = []
    for i, slide in enumerate(prs.slides):
        title = ""
        if slide.shapes.title and getattr(slide.shapes.title, "text", None):
            title = (slide.shapes.title.text or "").strip()
        parts = []
        for shape in slide.shapes:
            if hasattr(shape, "has_text_frame") and shape.has_text_frame:
                try:
                    txt = shape.text.strip()
                except Exception:
                    txt = ""
                if txt:
                    parts.append(txt)
        body = "\n".join([p for p in parts if p and p != title])
        slides.append(Slide(i, title or f"Slide {i+1}", body))
    return slides

# =========================
#   MODE LOCAL — Thèmes & Exercices
# =========================
STOPWORDS = set("""
les des une un le la de du au aux d’ d' et ou où pour avec sans dans par sur entre selon
ce cette ces en à a vos nos leurs leur il elle ils elles nous vous je tu on plus moins très
tout tous toutes ainsi comme afin ne pas ni soit être avoir faire pouvoir devoir aller venir
""".split())
TOKEN_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9]+")
GENERIC = {"introduction", "conclusion", "agenda", "summary", "objectif", "objectifs", "current"}
NOISE = {"slide", "page", "ref", "réf", "annexe", "exemple", "exemples", "doc", "docs", "document", "code", "id"}

def _normalize(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower()).strip()

def _tokens(s: str) -> List[str]:
    toks = [t for t in TOKEN_RE.findall(_normalize(s)) if len(t) > 2 and t not in STOPWORDS]
    return [t for t in toks if not (t.isdigit() and len(t) >= 3) and t not in NOISE]

def _ngrams(ts: List[str], n: int) -> List[str]:
    return [" ".join(ts[i:i+n]) for i in range(len(ts)-n+1)]

def _candidate_phrases(text: str) -> List[str]:
    ts = _tokens(text)
    cands = _ngrams(ts, 3) + _ngrams(ts, 2) + ts
    seen, out = set(), []
    for c in cands:
        if c and c not in seen:
            seen.add(c)
            out.append(c)
    return out

def _sim(a: str, b: str) -> float:
    sa, sb = set(a.split()), set(b.split())
    return len(sa & sb) / len(sa | sb) if (sa or sb) else 1.0

def local_extract_themes(slides: List[Slide], k_min=5, k_max=7) -> List[str]:
    per_slide = []
    df = Counter()
    for s in slides:
        txt = (s.title + " \n " + s.text).strip()
        c = _candidate_phrases(txt)
        cnt = Counter(c)
        per_slide.append(cnt)
        for t in cnt:
            df[t] += 1

    ranked: List[Tuple[str, float]] = []
    N = max(1, len(slides))
    for s, cnt in zip(slides, per_slide):
        title_tokens = set(_tokens(s.title))
        scored = []
        for c, tf in cnt.items():
            if c in GENERIC or any(t in NOISE for t in c.split()):
                continue
            idf = 1.0 + max(0.0, (1.0 - (df[c] / N)))
            pos = 1.3 if any(w in title_tokens for w in c.split()) else 1.0
            scored.append((c, tf * idf * pos))
        scored.sort(key=lambda x: x[1], reverse=True)
        ranked.extend(scored[:5])

    ranked.sort(key=lambda x: x[1], reverse=True)
    kept = []
    for c, _ in ranked:
        if len(c) < 4:
            continue
        if not kept or max(_sim(c, x) for x in kept) < 0.6:
            kept.append(c)
        if len(kept) >= k_max:
            break

    themes = [k.title() for k in kept]
    if len(themes) < k_min:
        bag = []
        for s in slides:
            bag += _tokens(s.title + " " + s.text)
        for w, _ in Counter(bag).most_common(80):
            if w in GENERIC or w in NOISE:
                continue
            t = w.title()
            if all(_sim(t.lower(), k.lower()) < 0.6 for k in themes):
                themes.append(t)
            if len(themes) >= k_min:
                break
    return themes[:k_max]

QCM_TEMPLATES = [
    "Lequel de ces éléments est le plus lié au thème « {theme} » ?",
    "Quel terme décrit le mieux « {theme} » ?",
    "Quelle notion correspond le plus à « {theme} » ?",
]
BLANK_TEMPLATES = [
    "Complétez : Le cœur de « {theme} » réside dans __________.",
    "Complétez : Une bonne pratique clé de « {theme} » est __________.",
]
OPEN_TEMPLATES = [
    "En 5 à 8 lignes, explique deux leviers concrets pour réussir « {theme} » dans ton contexte.",
    "Décris une situation où « {theme} » s’applique et propose un plan d’action en 3 étapes.",
]
CURATED_DISTRACTORS = [
    "Planification", "Communication", "Gestion des risques", "Qualité", "Ressources",
    "Processus", "Indicateurs", "Leadership", "Feedback", "Onboarding", "Conformité",
]

def deck_vocab(slides: List[Slide]) -> List[str]:
    bag = []
    for s in slides:
        bag += _tokens(s.title + " " + s.text)
    vocab = []
    for w, _ in Counter(bag).most_common(120):
        if w in NOISE or w in GENERIC:
            continue
        if w.isdigit() and len(w) >= 3:
            continue
        if len(w) < 3:
            continue
        vocab.append(w.title())
    return vocab

def make_id(prefix: str, theme: str) -> str:
    safe = re.sub(r"[^a-z0-9]+", "_", theme.lower())
    return f"{prefix}_{safe}"

def _sim_str(a: str, b: str) -> float:
    sa, sb = set(a.lower().split()), set(b.lower().split())
    return len(sa & sb) / len(sa | sb) if (sa or sb) else 1.0

def _pick_distractors(theme: str, pool: List[str]) -> List[str]:
    twords = set(theme.lower().split())
    out = []
    for w in pool:
        if w.lower() in twords:
            continue
        if _sim_str(w, theme) >= 0.5:
            continue
        if w not in out:
            out.append(w)
        if len(out) >= 3:
            break
    return out

def generate_local_exercises(themes: List[str], vocab: List[str]) -> List[Dict[str, Any]]:
    pool = [w for w in vocab if w not in NOISE and w not in GENERIC] + CURATED_DISTRACTORS
    flat, used_ids = [], set()
    for t in themes:
        # QCM
        options = [t] + _pick_distractors(t, pool)
        qcm = {
            "id": make_id("qcm", t),
            "type": "QCM",
            "theme": t,
            "question": QCM_TEMPLATES[hash(t) % len(QCM_TEMPLATES)].format(theme=t),
            "options": list(dict.fromkeys(options))[:4],
            "reponses_correctes": [t],
        }
        if qcm["id"] not in used_ids:
            used_ids.add(qcm["id"])
            flat.append(qcm)
        # Fill si 1 mot, sinon Open
        if len(t.split()) == 1:
            blank = {
                "id": make_id("blank", t),
                "type": "Texte à trous",
                "theme": t,
                "question": BLANK_TEMPLATES[hash(t+'b') % len(BLANK_TEMPLATES)].format(theme=t),
                "blanks": [t],
            }
            if blank["id"] not in used_ids:
                used_ids.add(blank["id"])
                flat.append(blank)
        else:
            openq = {
                "id": make_id("open", t),
                "type": "Question ouverte",
                "theme": t,
                "question": OPEN_TEMPLATES[hash(t+'o') % len(OPEN_TEMPLATES)].format(theme=t),
                "mots_cles": [w.title() for w in t.split()[:3]],
            }
            if openq["id"] not in used_ids:
                used_ids.add(openq["id"])
                flat.append(openq)
    return flat

# =========================
#   MODE CLOUD — Helpers
# =========================
def gpt_themes_for_slide(title: str, content: str):
    if client is None:
        return []
    prompt = f"""
Voici une slide :
Titre : {title}
Contenu : {content}

Donne 1 à 2 thèmes (mots-clés courts), format JSON strict :
{{ "themes": ["..."] }}
"""
    try:
        resp = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {"role": "system", "content": "Tu es expert pédagogique."},
                {"role": "user", "content": prompt}
            ],
            temperature=0.3,
        )
        txt = resp.choices[0].message.content
        data = extract_json(txt, key_hint="themes")
        return data.get("themes", [])
    except Exception as e:
        st.warning(f"⚠️ GPT slide KO → ignore. ({e})")
        return []

def gpt_group_themes(raw_themes: List[str]):
    if client is None:
        return []
    prompt = f"""
Voici les thèmes extraits : {raw_themes}
Regroupe-les en 5 à 7 grands thèmes cohérents.
Format JSON strict :
{{ "themes": ["..."] }}
"""
    try:
        resp = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {"role": "system", "content": "Tu es expert pédagogique."},
                {"role": "user", "content": prompt}
            ],
            temperature=0.3,
        )
        txt = resp.choices[0].message.content
        data = extract_json(txt, key_hint="themes")
        return data.get("themes", [])
    except Exception as e:
        st.warning(f"⚠️ GPT regroupement KO → fallback local. ({e})")
        return []

def gpt_generate_exercises_flat(themes: List[str]) -> List[Dict[str, Any]]:
    if client is None:
        return []
    prompt = f"""
Tu es un expert en pédagogie. Pour chaque thème ci-dessous, génère 2 exercices variés (QCM, texte à trous, question ouverte) et
retourne une **liste plate** d’items JSON ayant la structure :
{{
  "id": "string",
  "type": "QCM" | "Texte à trous" | "Question ouverte",
  "theme": "string",
  "question": "string",
  "options": ["..."] (optionnel),
  "reponses_correctes": ["..."] (optionnel),
  "blanks": ["..."] (optionnel),
  "mots_cles": ["..."] (optionnel)
}}
Réponds en JSON strict : {{ "exercices": [ ... ] }}

Thèmes :
- {chr(10).join(themes)}
"""
    try:
        resp = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {"role": "system", "content": "Tu génères des exercices pédagogiques utilisables en production."},
                {"role": "user", "content": prompt}
            ],
            temperature=0.2,
            max_tokens=1200,
        )
        txt = resp.choices[0].message.content
        data = extract_json(txt, key_hint="exercices")
        items = data.get("exercices", [])
        flat = []
        for i, ex in enumerate(items):
            ex = ex or {}
            ex["id"] = ex.get("id") or f"exo_{i+1}"
            flat.append(ex)
        return flat
    except Exception as e:
        st.warning(f"⚠️ GPT génération KO → fallback local. ({e})")
        return []

# =========================
#   UI — Upload PPTX
# =========================
uploaded_file = st.file_uploader("📂 Importer un support de formation (PPTX)", type=["pptx"])
if uploaded_file:
    prs = Presentation(uploaded_file)
    slides = extract_slides(prs)
    st.session_state["slides"] = slides
    st.success(f"✅ {len(slides)} slides extraits avec succès !")

# =========================
#   UI — Extraction des thèmes
# =========================
if "slides" in st.session_state and st.button("🧠 Extraire les thèmes"):
    slides = st.session_state["slides"]
    if mode_local:
        themes = local_extract_themes(slides)
    else:
        per = []
        for s in slides:
            per.extend(gpt_themes_for_slide(s.title, s.text))
        grouped = gpt_group_themes(per)
        themes = grouped or local_extract_themes(slides)

    st.session_state["themes"] = themes
    json.dump({"themes": themes}, open(THEMES_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    st.success("✅ Thèmes sauvegardés (data/themes.json)")

# =========================
#   UI — Validation/édition des thèmes
# =========================
if "themes" in st.session_state:
    st.subheader("✍️ Valider ou modifier les thèmes")
    cols = st.columns(2)
    validated = []
    for i, th in enumerate(st.session_state["themes"]):
        with cols[i % 2]:
            v = st.text_input(f"Thème {i+1}", value=th, key=f"theme_{i}")
            if v.strip():
                validated.append(v.strip())
    if st.button("✅ Valider les thèmes et générer les exercices"):
        st.session_state["validated_themes"] = validated

# =========================
#   UI — Génération des exercices (liste plate)
# =========================
if "validated_themes" in st.session_state:
    st.subheader(f"🧪 Génération des exercices (mode {'LOCAL' if mode_local else 'CLOUD'})")
    themes = st.session_state["validated_themes"]
    slides = st.session_state.get("slides", [])

    if mode_local:
        vocab = deck_vocab(slides)
        generated = generate_local_exercises(themes, vocab)
    else:
        generated = gpt_generate_exercises_flat(themes)
        if not generated:
            vocab = deck_vocab(slides)
            generated = generate_local_exercises(themes, vocab)

    if generated:
        st.session_state["exercises_flat"] = generated
        json.dump(generated, open(DRAFT_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        st.success("✅ Brouillon d’exercices sauvegardé (data/exercices.json)")
    else:
        st.warning("Aucun exercice généré.")

# =========================
#   UI — Prévisualisation & Publication (liste plate)
# =========================
if "exercises_flat" in st.session_state:
    st.subheader("✅ Valider les exercices générés")

    by_theme: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for ex in st.session_state["exercises_flat"]:
        by_theme[ex.get("theme", "Sans thème")].append(ex)

    final: List[Dict[str, Any]] = []
    for theme, items in by_theme.items():
        st.markdown(f"### 🎯 Thème : {theme}")
        for i, ex in enumerate(items):
            q_type = ex.get("type", "?")
            st.markdown(f"- **{q_type}** : {ex.get('question', '')}")
            if ex.get("options"):
                st.markdown("  - Options : " + ", ".join(map(str, ex.get("options", []))))
            if ex.get("reponses_correctes"):
                st.markdown("  - Réponse(s) : " + ", ".join(map(str, ex.get("reponses_correctes", []))))
            if ex.get("blanks"):
                st.markdown("  - Blanks attendus : " + ", ".join(map(str, ex.get("blanks", []))))
            keep = st.checkbox("✅ Conserver cet exercice", value=True, key=f"keep_{ex.get('id', str(i))}_{theme}")
            if keep:
                final.append(ex)

    if st.button("📤 Publier les exercices validés"):
        # 1) Publier les exos
        json.dump(final, open(PUBLISH_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        st.success("📁 Exercices publiés dans data/exercices_valides.json")

        # 2) Écrire le cadre temporel par défaut : 3 semaines à partir d’aujourd’hui
        planning = {
            "enabled": True,
            "start_date": date.today().isoformat(),  # aujourd’hui
            "weeks": 3,
            "cadence": "timeframe_only"
        }
        json.dump(planning, open(PLANNING_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        st.info("🗓️ Cadre temporel par défaut enregistré : **3 semaines** à partir d’aujourd’hui (data/planning.json)")

st.caption("💡 Publie les exercices pour alimenter l’espace apprenant et les dashboards. Un cadre par défaut de 3 semaines est écrit dans `data/planning.json`.")
import os, json, datetime as dt
os.makedirs("data", exist_ok=True)
st.divider()
with st.expander("💬 Laisser un feedback (2 lignes)"):
    txt = st.text_area("Qu’est-ce qui vous plaît / à améliorer ?", height=100)
    who = st.text_input("Votre email (optionnel)")
    if st.button("Envoyer"):
        item = {
            "when": dt.datetime.utcnow().isoformat() + "Z",
            "page": "dashboard",  # ou "admin" / "user"
            "who": who, "text": txt
        }
        path = "data/feedback.json"
        data = []
        if os.path.exists(path):
            data = json.load(open(path, "r", encoding="utf-8"))
        data.append(item)
        json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        st.success("Merci ! Feedback enregistré.")

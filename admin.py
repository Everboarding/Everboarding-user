import os
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import List, Dict, Any, Tuple

import streamlit as st
from pptx import Presentation

# =====================================================
# EVERBOARDING — Admin (Local/Cloud)
# - Upload PPTX, Coller un extrait, Jeu d’essai
# - NOUVEAU :
#     • Sélection manuelle des slides (+ pré-sélection intelligente ≈20 %)
#     • Mode “Résumé (qualité)” (Cloud conseillé) : bullets par slide -> regroupement -> exos
# - Prompts Cloud renforcés pour éviter les distracteurs “bizarres”
# - Publication en liste plate (compat. user.py)
# =====================================================

st.set_page_config(page_title="Espace Admin - EVERBOARDING", layout="wide")
st.title("🧠 Génération d'exercices d'ancrage — Admin")

DATA_DIR = "data"
THEMES_PATH = os.path.join(DATA_DIR, "themes.json")
DRAFT_PATH = os.path.join(DATA_DIR, "exercices.json")
PUBLISH_PATH = os.path.join(DATA_DIR, "exercices_valides.json")
MODE_PATH = os.path.join(DATA_DIR, "mode.json")
SLIDES_CACHE = os.path.join(DATA_DIR, "slides_cache.json")

os.makedirs(DATA_DIR, exist_ok=True)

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

# =========================
#   HELPERS
# =========================
def extract_json(text: str, key_hint: str = None):
    try:
        if key_hint in ("themes", "exercices", "bullets"):
            pattern = r'{\s*"' + re.escape(key_hint) + r'"\s*:\s*\[.*?\]}'
            m = re.search(pattern, text, re.DOTALL)
            if m:
                return json.loads(m.group())
        m = re.search(r'{.*}', text, re.DOTALL)
        if m:
            return json.loads(m.group())
        return json.loads(text)
    except Exception:
        if key_hint == "themes":
            return {"themes": []}
        if key_hint == "exercices":
            return {"exercices": []}
        if key_hint == "bullets":
            return {"bullets": []}
        return {}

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

# ---------- LOCAL themes (humanisés) ----------
STOPWORDS = set("""
les des une un le la de du au aux d’ d' et ou où pour avec sans dans par sur entre selon
ce cette ces en à a vos nos leurs leur il elle ils elles nous vous je tu on plus moins très
tout tous toutes ainsi comme afin ne pas ni soit être avoir faire pouvoir devoir aller venir
""".split())
TOKEN_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9]+")
NOISE = {
    "slide","page","ref","réf","annexe","exemple","exemples","doc","docs","document",
    "code","id","version","index","sommaire","table","tableau","chapitre","section",
    "bon","ok","todo","tbd","draft","template"
}
GENERIC = {"introduction","conclusion","agenda","summary","objectif","objectifs","current"}
ACCENTS = {"acceder":"accéder","acces":"accès"}

def _normalize(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower()).strip()

def _tokens(s: str):
    toks = [t for t in TOKEN_RE.findall(_normalize(s)) if len(t) > 2 and t not in STOPWORDS]
    out = []
    for t in toks:
        if t.isdigit() and len(t) >= 3:
            continue
        if t in NOISE:
            continue
        out.append(ACCENTS.get(t, t))
    return out

def _ngrams(ts: List[str], n: int) -> List[str]:
    return [" ".join(ts[i:i+n]) for i in range(len(ts)-n+1)]

def _candidate_phrases(text: str) -> List[str]:
    ts = _tokens(text)
    cands = _ngrams(ts, 3) + _ngrams(ts, 2) + ts
    seen, out = set(), []
    for c in cands:
        if not c or c in seen:
            continue
        seen.add(c)
        out.append(c)
    return out

def _sim(a: str, b: str) -> float:
    sa, sb = set(a.split()), set(b.split())
    return len(sa & sb) / len(sa | sb) if (sa or sb) else 1.0

def _clean_title_prefixes(s: str) -> str:
    s = re.sub(r"^(slide|page)\s*[:\-–—]*\s*", "", s, flags=re.I)
    s = re.sub(r"\b(ref|réf|code|id)\b", "", s, flags=re.I)
    s = re.sub(r"\b\d{3,}\b", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

def _humanize_theme(raw: str) -> str:
    s = _clean_title_prefixes(raw or "").strip()
    toks = _tokens(s)
    if not toks:
        return "Thème"
    keep_lower = {"au","aux","à","de","des","du","et","ou","en","sur","dans"}
    words = []
    for i, w in enumerate(toks):
        words.append(w if (w in keep_lower and i != 0) else w.capitalize())
    label = " ".join(words)
    return " ".join(label.split()[:5])

def local_extract_themes(slides: List[Slide], k_min=5, k_max=7) -> List[str]:
    per_slide_cnt, df = [], Counter()
    for s in slides:
        title_clean = _clean_title_prefixes(s.title)
        txt = (title_clean + " \n " + s.text).strip()
        cands = _candidate_phrases(txt)
        cands += _tokens(title_clean) * 2  # boost titre
        cnt = Counter(cands)
        per_slide_cnt.append(cnt)
        for c in cnt:
            df[c] += 1
    N = max(1, len(slides))
    ranked_global: List[Tuple[str, float]] = []
    for s, cnt in zip(slides, per_slide_cnt):
        title_tokens = set(_tokens(_clean_title_prefixes(s.title)))
        scored = []
        for c, tf in cnt.items():
            if c in GENERIC or any(t in NOISE for t in c.split()):
                continue
            idf = 1.0 + max(0.0, (1.0 - (df[c] / N)))
            pos = 1.3 if any(w in title_tokens for w in c.split()) else 1.0
            scored.append((c, tf * idf * pos))
        scored.sort(key=lambda x: x[1], reverse=True)
        ranked_global.extend(scored[:5])
    ranked_global.sort(key=lambda x: x[1], reverse=True)

    kept_raw: List[str] = []
    for c, _ in ranked_global:
        if len(c) < 4:
            continue
        if not kept_raw or max(_sim(c, x) for x in kept_raw) < 0.6:
            kept_raw.append(c)
        if len(kept_raw) >= k_max * 2:
            break

    human = []
    for r in kept_raw:
        h = _humanize_theme(r)
        if h.lower() in GENERIC or any(t in NOISE for t in h.lower().split()):
            continue
        if not human or max(_sim(h.lower(), x.lower()) for x in human) < 0.6:
            human.append(h)
        if len(human) >= k_max:
            break

    if len(human) < k_min:
        bag = []
        for s in slides:
            bag += _tokens(_clean_title_prefixes(s.title) + " " + s.text)
        for w, _ in Counter(bag).most_common(80):
            if w in GENERIC or w in NOISE:
                continue
            candidate = _humanize_theme(w)
            if all(_sim(candidate.lower(), t.lower()) < 0.6 for t in human):
                human.append(candidate)
            if len(human) >= k_min:
                break
    return human[:k_max]

# ---------- LOCAL exercises (liste plate) ----------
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
    "Planification","Communication","Gestion des risques","Qualité","Ressources",
    "Processus","Indicateurs","Leadership","Feedback","Onboarding","Conformité",
]

def deck_vocab_from_slides(slides: List[Slide]) -> List[str]:
    bag = []
    for s in slides:
        bag += _tokens(_clean_title_prefixes(s.title) + " " + s.text)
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

def _sim_w(a: str, b: str) -> float:
    sa, sb = set(a.lower().split()), set(b.lower().split())
    return len(sa & sb) / len(sa | sb) if (sa or sb) else 1.0

def _pick_distractors(theme: str, pool: List[str]) -> List[str]:
    theme_words = set(theme.lower().split())
    picked = []
    for w in pool:
        if w.lower() in theme_words: continue
        if _sim_w(w, theme) >= 0.5: continue
        if w not in picked: picked.append(w)
        if len(picked) >= 3: break
    return picked

def generate_local_exercises(themes: List[str], vocab: List[str]) -> List[Dict[str, Any]]:
    pool = [w for w in vocab if w.lower() not in NOISE and w.lower() not in GENERIC]
    pool += CURATED_DISTRACTORS
    flat: List[Dict[str, Any]] = []
    used_ids = set()
    for t in themes:
        t = _humanize_theme(t)
        # QCM
        distractors = _pick_distractors(t, pool)
        options = list(dict.fromkeys([t] + distractors))[:4]
        qcm = {
            "id": make_id("qcm", t),
            "type": "QCM",
            "theme": t,
            "question": QCM_TEMPLATES[hash(t) % len(QCM_TEMPLATES)].format(theme=t),
            "options": options,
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

# ---------- CLOUD helpers (améliorés) ----------
def gpt_themes_for_slide(title: str, content: str):
    if client is None:
        return []
    prompt = f"""
Tu agis comme un ingénieur pédagogique senior. À partir d'une slide ci-dessous, renvoie 1–2 thèmes (mots clés clairs, 1–3 mots chacun).
Réponds en JSON STRICT : {{"themes": ["..."]}}.

Slide
Titre : {title}
Contenu : {content}
"""
    try:
        resp = client.chat.completions.create(
            model="gpt-4o",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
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
Voici des thèmes bruts : {raw_themes}.
Regroupe-les en 5 à 7 grands thèmes cohérents (1–4 mots chacun).
JSON STRICT : {{"themes": ["..."]}}
"""
    try:
        resp = client.chat.completions.create(
            model="gpt-4o",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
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
Tu es concepteur d’évaluations. Pour chaque thème ci-dessous, génère 2 exercices variés (QCM, texte à trous, question ouverte).
Contraintes **QCM** :
- 4 options max ; **exactement 1** bonne réponse.
- Les options sont des **concepts plausibles** liés au domaine (1–3 mots). **Pas d'adjectifs isolés** (ex. “rapide”, “mineure”), pas de remplissage.
- Conserve le **même type grammatical** entre la bonne réponse et les distracteurs.

Réponds en JSON STRICT :
{{
  "exercices": [
    {{
      "id": "string",
      "type": "QCM" | "Texte à trous" | "Question ouverte",
      "theme": "string",
      "question": "string",
      "options": ["..."] (si QCM),
      "reponses_correctes": ["..."] (si QCM),
      "blanks": ["..."] (si texte à trous)
    }}
  ]
}}

Thèmes :
- {chr(10).join(themes)}
"""
    try:
        resp = client.chat.completions.create(
            model="gpt-4o",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1400,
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

# ---------- Mode résumé (qualité) ----------
def gpt_bullets_from_slides(slides: List[Slide]) -> List[str]:
    """1 bullet (≤12 mots) par slide, axé "compétence/notion"."""
    if client is None:
        return []
    bullets: List[str] = []
    for s in slides:
        prompt = f"""
Synthétise **UNE** “compétence/notion clé” (≤12 mots) tirée de la slide suivante.
Sortie **texte brut** (pas de numérotation, pas d’explication).

Titre : {s.title}
Contenu : {s.text}
"""
        try:
            resp = client.chat.completions.create(
                model="gpt-4o",
                messages=[{"role": "user", "content": prompt}],
                temperature=0.1,
                max_tokens=64,
            )
            bullets.append(resp.choices[0].message.content.strip().replace("\n"," "))
        except Exception as e:
            st.warning(f"⚠️ Résumé slide {s.idx+1} KO : {e}")
    return [b for b in bullets if b]

def local_bullets_from_slides(slides: List[Slide]) -> List[str]:
    """Fallback local simple : 3 meilleurs n-grammes par slide -> 1 bullet."""
    outs = []
    for s in slides:
        cands = _candidate_phrases((s.title or "") + " " + (s.text or ""))
        top = [w for w, _ in Counter(cands).most_common(3)]
        if top:
            outs.append(", ".join([t.title() for t in top[:3]]))
    return outs

def gpt_themes_from_bullets(bullets: List[str]) -> List[str]:
    if client is None:
        return []
    prompt = f"""
Tu reçois des bullets (compétences/notions). Regroupe en 5–7 **thèmes clairs** (1–4 mots chacun).
JSON STRICT : {{"themes": ["..."]}}

Bullets :
- {chr(10).join(bullets)}
"""
    try:
        resp = client.chat.completions.create(
            model="gpt-4o",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
        )
        data = extract_json(resp.choices[0].message.content, key_hint="themes")
        return data.get("themes", [])
    except Exception as e:
        st.warning(f"⚠️ GPT thèmes(à partir des bullets) KO : {e}")
        return []

def gpt_generate_from_bullets(bullets: List[str], themes: List[str]) -> List[Dict[str, Any]]:
    """Exos à partir d’un résumé. Même garde-fous QCM que plus haut."""
    if client is None:
        return []
    prompt = f"""
À partir de ces bullets (résumé du support), génère des exercices par thème ci-dessous (2/ex. : QCM, texte à trous, ouverte).
Respecte EXACTEMENT les mêmes contraintes QCM que précédemment.
Réponds en JSON STRICT : {{"exercices":[...]}}.

Bullets :
- {chr(10).join(bullets)}

Thèmes :
- {chr(10).join(themes)}
"""
    try:
        resp = client.chat.completions.create(
            model="gpt-4o",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1600,
        )
        data = extract_json(resp.choices[0].message.content, key_hint="exercices")
        return data.get("exercices", [])
    except Exception as e:
        st.warning(f"⚠️ GPT génération depuis bullets KO : {e}")
        return []

# ---------- Sélection manuelle (UI) ----------
def smart_preselect(slides: List[Slide], target_ratio=0.2) -> List[int]:
    n = len(slides)
    if n == 0:
        return []
    k = max(1, int(round(n * max(0.05, min(0.9, target_ratio)))))
    dens = [(s.idx, len(_tokens((s.title or "") + " " + (s.text or "")))) for s in slides]
    dens.sort(key=lambda x: x[1], reverse=True)
    top_dense = {i for i, _ in dens[: max(1, int(round(k * 0.6)))]}
    anchors = {0, n - 1}
    selected = set(top_dense) | anchors
    step = max(1, n // k)
    for i in range(0, n, step):
        selected.add(i)
        if len(selected) >= k:
            break
    return sorted(selected)[:k]

# =========================
#   SIDEBAR — Maintenance & Démo
# =========================
st.sidebar.markdown("### 🧹 Maintenance")
if st.sidebar.button("🧹 Effacer les brouillons (themes/exercices)"):
    for p in (THEMES_PATH, DRAFT_PATH, SLIDES_CACHE):
        try: os.remove(p)
        except FileNotFoundError: pass
    for k in ["slides","manual_selected","bullets","themes","validated_themes","exercises_flat"]:
        st.session_state.pop(k, None)
    st.success("Brouillons effacés.")
    st.rerun()

st.sidebar.markdown("---")
st.sidebar.markdown("### 🧪 Démo (sans upload)")
if st.sidebar.button("📦 Importer un jeu d’essai"):
    sample = [
        {"id":"qcm_communication","type":"QCM","theme":"Communication","question":"Quel terme décrit le mieux « Communication » ?","options":["Communication","Qualité","Ressources","Processus"],"reponses_correctes":["Communication"]},
        {"id":"blank_leadership","type":"Texte à trous","theme":"Leadership","question":"Complétez : Le cœur de « Leadership » réside dans __________.","blanks":["Leadership"]},
        {"id":"open_organisation","type":"Question ouverte","theme":"Organisation","question":"Décris une situation où « Organisation » s’applique et propose un plan d’action en 3 étapes."},
        {"id":"qcm_feedback","type":"QCM","theme":"Feedback","question":"Lequel est le plus lié au thème « Feedback » ?","options":["Feedback","Conformité","Qualité","Onboarding"],"reponses_correctes":["Feedback"]},
        {"id":"open_collaboration","type":"Question ouverte","theme":"Collaboration","question":"En 5 à 8 lignes, explique deux leviers concrets pour réussir « Collaboration » dans ton contexte."}
    ]
    json.dump(sample, open(PUBLISH_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    st.success("✅ Jeu d’essai publié dans data/exercices_valides.json (tu peux aller dans l’Espace Apprenant)")

# =========================
#   UI — Coller un EXTRAIT (option anti-upload)
# =========================
with st.expander("📝 Coller un EXTRAIT (démo rapide, traitement PARTIEL)"):
    st.caption("Colle 5–8 slides séparées par une ligne `---`. Utilisable en LOCAL ou CLOUD.")
    pasted = st.text_area("Colle ici…", height=220, placeholder="Titre slide 1\nPoints clés…\n---\nTitre slide 2\n…")
    if st.button("⚡ Créer un mini-deck depuis cet extrait"):
        if not pasted.strip():
            st.warning("Colle du texte pour continuer.")
        else:
            chunks = [c.strip() for c in pasted.split("\n---\n") if c.strip()]
            slides = []
            for i, ch in enumerate(chunks[:12]):
                lines = [l.strip() for l in ch.splitlines() if l.strip()]
                title = lines[0] if lines else f"Slide {i+1}"
                body = "\n".join(lines[1:]) if len(lines) > 1 else ""
                slides.append(Slide(i, title, body))
            st.session_state["slides"] = slides
            st.session_state["manual_selected"] = list(range(len(slides)))
            json.dump([s.__dict__ for s in slides], open(SLIDES_CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
            st.success(f"✅ {len(slides)} slides d’extrait prêtes. Utilise la sélection manuelle / résumé ci-dessous.")

# =========================
#   UI — Upload PPTX
# =========================
uploaded_file = st.file_uploader("📂 Importer un support de formation (PPTX)", type=["pptx"])
if uploaded_file:
    prs = Presentation(uploaded_file)
    slides = extract_slides(prs)
    st.session_state["slides"] = slides
    st.session_state["manual_selected"] = []
    st.session_state.pop("bullets", None)
    json.dump([s.__dict__ for s in slides], open(SLIDES_CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    st.success(f"✅ {len(slides)} slides extraits avec succès !")

# =========================
#   Source d'analyse
# =========================
source_choice = None
if "slides" in st.session_state:
    st.subheader("🎚️ Choisir la source d’analyse")
    source_choice = st.radio("", ["Deck complet", "Sélection manuelle", "Résumé (qualité)"], horizontal=True)

    # --- Sélection manuelle ---
    if source_choice == "Sélection manuelle":
        slides = st.session_state["slides"]
        if "manual_selected" not in st.session_state:
            st.session_state["manual_selected"] = []

        with st.expander("🧩 Sélectionne les slides à inclure", expanded=True):
            cols = st.columns(2)
            pre = cols[0].button("🪄 Pré-sélection intelligente (≈20 %)")
            clear = cols[1].button("♻️ Réinitialiser la sélection")

            if pre:
                st.session_state["manual_selected"] = smart_preselect(slides, 0.2)
            if clear:
                st.session_state["manual_selected"] = []

            selected = set(st.session_state["manual_selected"])
            for i, s in enumerate(slides):
                checked = st.checkbox(f"[{i+1}] {s.title}", value=(i in selected), key=f"pick_{i}")
                if checked: selected.add(i)
                else: selected.discard(i)
            st.session_state["manual_selected"] = sorted(selected)

            st.info(f"Slides sélectionnées : {len(st.session_state['manual_selected'])}/{len(slides)}")

    # --- Mode résumé ---
    if source_choice == "Résumé (qualité)":
        st.caption("Cloud conseillé. On extrait des bullets (1/slide), puis on regroupe et on génère.")
        if st.button("⚡ Produire le résumé"):
            slides = st.session_state["slides"]
            if client is None or mode_local:
                bullets = local_bullets_from_slides(slides)
            else:
                bullets = gpt_bullets_from_slides(slides)
            st.session_state["bullets"] = bullets
            st.success(f"Résumé : {len(bullets)} bullet(s) produit(s).")

        if st.session_state.get("bullets"):
            with st.expander("📝 Aperçu du résumé"):
                for b in st.session_state["bullets"]:
                    st.markdown(f"- {b}")

# =========================
#   EXTRACTION DES THÈMES
# =========================
if "slides" in st.session_state and st.button("🧠 Extraire les thèmes"):
    if source_choice == "Résumé (qualité)" and st.session_state.get("bullets"):
        bullets = st.session_state["bullets"]
        if client is None or mode_local:
            # fallback : thèmes locaux depuis bullets
            fake_slides = [Slide(i, b, "") for i, b in enumerate(bullets)]
            themes = local_extract_themes(fake_slides)
        else:
            themes = gpt_themes_from_bullets(bullets)
    elif source_choice == "Sélection manuelle" and st.session_state.get("manual_selected"):
        sel = [st.session_state["slides"][i] for i in st.session_state["manual_selected"]]
        themes = local_extract_themes(sel) if (mode_local or client is None) else (
            lambda ss: (lambda per: gpt_group_themes(per) or local_extract_themes(ss))(
                [t for s in ss for t in gpt_themes_for_slide(s.title, s.text)]
            )
        )(sel)
    else:
        # Deck complet
        slides = st.session_state["slides"]
        themes = local_extract_themes(slides) if (mode_local or client is None) else (
            lambda ss: (lambda per: gpt_group_themes(per) or local_extract_themes(ss))(
                [t for s in ss for t in gpt_themes_for_slide(s.title, s.text)]
            )
        )(slides)

    st.session_state["themes"] = themes
    json.dump({"themes": themes}, open(THEMES_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    st.success("✅ Thèmes sauvegardés (data/themes.json)")

# =========================
#   VALIDATION/ÉDITION DES THÈMES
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
#   GÉNÉRATION DES EXERCICES
# =========================
if "validated_themes" in st.session_state:
    st.subheader(f"🧪 Génération des exercices (mode {'LOCAL' if (mode_local or client is None) else 'CLOUD'})")
    themes = st.session_state["validated_themes"]
    generated: List[Dict[str, Any]] = []

    if source_choice == "Résumé (qualité)" and st.session_state.get("bullets"):
        bullets = st.session_state["bullets"]
        if client is None or mode_local:
            # local fallback : vocab depuis bullets -> local exos
            fake_slides = [Slide(i, b, "") for i, b in enumerate(bullets)]
            vocab = deck_vocab_from_slides(fake_slides)
            generated = generate_local_exercises(themes, vocab)
        else:
            generated = gpt_generate_from_bullets(bullets, themes)
            if not generated:
                # fallback local
                fake_slides = [Slide(i, b, "") for i, b in enumerate(bullets)]
                vocab = deck_vocab_from_slides(fake_slides)
                generated = generate_local_exercises(themes, vocab)
    else:
        # sélection manuelle ou deck complet
        if client is None or mode_local:
            base_slides = (
                [st.session_state["slides"][i] for i in st.session_state.get("manual_selected", [])]
                if (source_choice == "Sélection manuelle" and st.session_state.get("manual_selected"))
                else st.session_state.get("slides", [])
            )
            vocab = deck_vocab_from_slides(base_slides)
            generated = generate_local_exercises(themes, vocab)
        else:
            generated = gpt_generate_exercises_flat(themes)
            if not generated:
                base_slides = (
                    [st.session_state["slides"][i] for i in st.session_state.get("manual_selected", [])]
                    if (source_choice == "Sélection manuelle" and st.session_state.get("manual_selected"))
                    else st.session_state.get("slides", [])
                )
                vocab = deck_vocab_from_slides(base_slides)
                generated = generate_local_exercises(themes, vocab)

    if generated:
        st.session_state["exercises_flat"] = generated
        json.dump(generated, open(DRAFT_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        st.success("✅ Brouillon d’exercices sauvegardé (data/exercices.json)")
    else:
        st.warning("Aucun exercice généré.")

# =========================
#   PRÉVISUALISATION & PUBLICATION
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
            keep = st.checkbox("✅ Conserver cet exercice", value=True, key=f"keep_{ex.get('id','i')}")
            if keep:
                # compat user.py
                if "answer" not in ex:
                    if ex.get("reponses_correctes"):
                        ex["answer"] = ex["reponses_correctes"][0]
                    elif ex.get("blanks"):
                        ex["answer"] = ex["blanks"][0]
                final.append(ex)

    if st.button("📤 Publier les exercices validés"):
        json.dump(final, open(PUBLISH_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        st.success("📁 Exercices publiés dans data/exercices_valides.json (liste plate)")

st.caption("💡 Astuce démo : « Sélection manuelle » garde la qualité sans tout analyser ; « Résumé (qualité) » (Cloud) compresse le deck et produit de meilleurs QCM.")













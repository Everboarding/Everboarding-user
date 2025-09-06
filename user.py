# user.py — EVERBOARDING (apprenant) — Exercices + Plan d’action (SMART)
import os, json, re, unicodedata
from datetime import datetime, timezone, date
from typing import Any, Dict, List, Optional

import streamlit as st

# =========================
# Config & chemins
# =========================
st.set_page_config(page_title="Espace Apprenant - EVERBOARDING", layout="wide")
st.title("🎓 Espace Apprenant - EVERBOARDING")

DATA_DIR = "data"
EXO_PATH = os.path.join(DATA_DIR, "exercices_valides.json")
MODE_PATH = os.path.join(DATA_DIR, "mode.json")
PROGRESS_PATH = os.path.join(DATA_DIR, "user_progress.json")
ACTION_PLANS_PATH = os.path.join(DATA_DIR, "action_plans.json")
os.makedirs(DATA_DIR, exist_ok=True)

# =========================
# Mode (cloud/local) pour l'éval ouverte & Coach IA
# =========================
try:
    mode = json.load(open(MODE_PATH, "r", encoding="utf-8")).get("mode", "local")
except Exception:
    mode = "local"

# =========================
# OpenAI client (optionnel)
# =========================
try:
    from openai import OpenAI
except Exception:
    OpenAI = None

def get_openai_client():
    if mode != "cloud":
        return None
    api_key = st.secrets.get("OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key or OpenAI is None:
        return None
    try:
        return OpenAI(api_key=api_key)
    except Exception:
        return None

client = get_openai_client()

# =========================
# Helpers généraux
# =========================
def safe_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

def to01(x: Any) -> float:
    """Normalise un score en [0..1]. Si l'entrée est 2..5 (qualitatif), map → (s-2)/3."""
    try:
        v = float(x)
    except Exception:
        return 0.0
    if 0.0 <= v <= 1.0:
        return v
    if 2.0 <= v <= 5.0:
        return max(0.0, min(1.0, (v - 2.0) / 3.0))
    return max(0.0, min(1.0, v))

def norm(s: str) -> str:
    s = (s or "").strip().lower()
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()

def fuzzy_equal(a: str, b: str, tolerance: float = 0.2) -> bool:
    """
    Compare deux chaînes avec tolérance (distance approx).
    tolerance = part max de différences autorisées (0.2 = 20%)
    """
    a, b = norm(a), norm(b)
    if not a or not b:
        return False
    import difflib
    ratio = difflib.SequenceMatcher(None, a, b).ratio()  # 1.0 = identique
    return (1.0 - ratio) <= tolerance

# =========================
# Chargement des exercices
# =========================
def normalize_exercises(data: Any) -> Dict[str, List[Dict[str, Any]]]:
    """
    Retourne un dict {theme: [exos]}.
    Accepte :
      - dict {theme: [exos]}
      - list [{theme:..., exercises:[...]}]
      - list [exo, ...] (chaque exo a 'theme')
    """
    if isinstance(data, dict):
        return {str(k): (v if isinstance(v, list) else []) for k, v in data.items()}

    if isinstance(data, list) and all(isinstance(x, dict) for x in data):
        if all(("theme" in x and "exercises" in x and isinstance(x["exercises"], list)) for x in data):
            return {str(x["theme"]): x["exercises"] for x in data}
        out: Dict[str, List[Dict[str, Any]]] = {}
        for ex in data:
            th = str(ex.get("theme", "Sans thème"))
            out.setdefault(th, []).append(ex)
        return out
    return {}

DATA: Dict[str, List[Dict[str, Any]]] = {}
if os.path.exists(EXO_PATH):
    try:
        raw = json.load(open(EXO_PATH, "r", encoding="utf-8"))
        DATA = normalize_exercises(raw)
    except Exception as e:
        st.error(f"❌ Impossible de lire/normaliser les exercices : {e}")

THEMES = list(DATA.keys()) if DATA else []

# =========================
# Sidebar : identité & thème
# =========================
with st.sidebar:
    st.header("🪪 Identifiant")
    user_email = st.text_input("Votre e-mail (ou pseudo)", value="demo.user@everboarding.fr").strip()
    st.caption("Utilisé pour l’historique (dashboard & plans d’action).")
    st.divider()
    st.header("📚 Thème")
    if THEMES:
        selected_theme = st.selectbox("Thème", THEMES, index=0)
    else:
        selected_theme = st.text_input("Thème (pour le plan d’action)", value="Générique").strip()
    st.divider()
    st.header("⚙️ Mode")
    st.caption(f"Évaluation IA : **{('Cloud GPT-4o' if client else 'Local (heuristique)')}**")
    st.caption(f"Mode global (Admin) : **{mode.upper()}**")

# =========================
# Session state
# =========================
def init_state():
    st.session_state.setdefault("current_index", 0)
    st.session_state.setdefault("scores", {})            # cumulé par thème
    st.session_state.setdefault("answers", [])           # journal affiché (facultatif)
    st.session_state.setdefault("validated", {})         # {(theme, idx): True}
    st.session_state.setdefault("open_evals", {})        # {(theme, idx): eval dict}
    st.session_state.setdefault("pending_retry", None)
    st.session_state.setdefault("plan_eval_cache", {})   # {(user, theme): last_eval}

init_state()

# Gestion d’un “rejouer” posé au tour précédent
pending = st.session_state.pop("pending_retry", None)
if pending and DATA:
    if pending.get("theme") == selected_theme:
        ridx = int(pending.get("idx", 0))
        st.session_state.pop(f"mc_{selected_theme}_{ridx}", None)
        st.session_state.pop(f"fib_{selected_theme}_{ridx}", None)
        st.session_state.pop(f"oe_{selected_theme}_{ridx}", None)
        st.session_state.validated.pop((selected_theme, ridx), None)
        st.session_state.open_evals.pop((selected_theme, ridx), None)
        st.session_state.current_index = ridx

# =========================
# Utilitaires d’éval ouverte (exercices)
# =========================
CANON_LABELS = [
    "Excellent",
    "C’est vraiment encourageant",
    "Tu es sur la bonne voie",
    "Argh, à renforcer",
]

def label_from_score(score25: int) -> str:
    return {
        5: CANON_LABELS[0],
        4: CANON_LABELS[1],
        3: CANON_LABELS[2],
        2: CANON_LABELS[3],
    }.get(max(2, min(5, int(score25))), CANON_LABELS[2])

def heuristic_open_eval(answer: str, question: str, expected: str = None) -> Dict[str, Any]:
    a = (answer or "").strip()
    if not a:
        return {
            "score": 2,
            "label": label_from_score(2),
            "feedback": "Réponse très courte ou absente.",
            "suggestions": [
                "Structure en 3 points (contexte → actions → résultats).",
                "Ajoute un exemple concret + indicateur chiffré."
            ],
            "improved": "Ex. « Contexte : X. Actions : A, B, C. Résultats : viser +15% en 2 mois. »",
        }
    tokens = re.findall(r"\w+", a.lower())
    uniq = len(set(tokens))
    long = len(a)
    if long > 350 and uniq > 60:
        s = 5
    elif long > 200 and uniq > 40:
        s = 4
    elif long > 80 and uniq > 20:
        s = 3
    else:
        s = 2
    return {
        "score": s,
        "label": label_from_score(s),
        "feedback": "Bonne base ; ajoute un exemple mesurable." if s <= 3 else "Réponse solide ; précise des métriques.",
        "suggestions": ["Contexte → Actions → Résultats", "1 exemple + 1 indicateur"],
        "improved": "Ex. « Contexte… Actions… Résultats attendus (KPI, délai). »",
    }

def gpt_open_eval(answer: str, question: str, expected: str = None) -> Dict[str, Any]:
    if not client:
        return heuristic_open_eval(answer, question, expected)
    try:
        prompt = f"""
Évalue en français cette question ouverte.

Rends un JSON STRICT :
{{
  "score": 2..5,
  "label": "Excellent" | "C’est vraiment encourageant" | "Tu es sur la bonne voie" | "Argh, à renforcer",
  "feedback": "1–2 phrases",
  "suggestions": ["..",".."],
  "improved": "réponse courte améliorée"
}}

Question : {question}
Éléments attendus : {expected or "N/A"}
Réponse de l’apprenant : {answer}
"""
        resp = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {"role": "system", "content": "Tu es un évaluateur pédagogique bienveillant et précis."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
        )
        text = (resp.choices[0].message.content or "").strip()
        data = json.loads(text)
        s = int(data.get("score", 3))
        s = max(2, min(5, s))
        return {
            "score": s,
            "label": data.get("label") or label_from_score(s),
            "feedback": data.get("feedback") or "",
            "suggestions": (data.get("suggestions") or [])[:3],
            "improved": data.get("improved") or "",
        }
    except Exception:
        return heuristic_open_eval(answer, question, expected)

# =========================
# Persistance : user_progress.json (exercices)
# =========================
def load_progress() -> Dict[str, Any]:
    try:
        return json.load(open(PROGRESS_PATH, "r", encoding="utf-8"))
    except Exception:
        return {}

def save_progress(db: Dict[str, Any]):
    json.dump(db, open(PROGRESS_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

def log_attempt(user: str, theme: str, exo: Dict[str, Any], score01: float,
                level: str = "", feedback: str = ""):
    db = load_progress()
    bag = db.setdefault(user, {})
    theme_map = bag.setdefault(theme, {})
    exo_id = exo.get("id") or f"{exo.get('type','exo')}_{abs(hash(exo.get('question','')))%10_000_000}"
    node = theme_map.setdefault(exo_id, {"type": exo.get("type",""), "history": []})
    node["type"] = exo.get("type", node.get("type",""))
    entry = {
        "score": round(score01, 4),
        "level": level,
        "feedback": feedback,
        "timestamp": safe_now_iso(),
        "type": exo.get("type",""),
        "question": exo.get("question",""),
    }
    node["history"].append(entry)
    node["latest"] = entry
    save_progress(db)

# =========================
# Persistance : action_plans.json (plans d’action SMART)
# =========================
def load_plans() -> Dict[str, Any]:
    try:
        return json.load(open(ACTION_PLANS_PATH, "r", encoding="utf-8"))
    except Exception:
        return {}

def save_plans(db: Dict[str, Any]):
    json.dump(db, open(ACTION_PLANS_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

def get_plan_node(db: Dict[str, Any], user: str, theme: str) -> Dict[str, Any]:
    user_map = db.setdefault(user, {})
    return user_map.setdefault(theme, {"latest": {}, "history": []})

def parse_date(s: Optional[str]) -> Optional[date]:
    try:
        if not s:
            return None
        y, m, d = map(int, str(s).split("-"))
        return date(y, m, d)
    except Exception:
        return None

# =========================
# Coach IA — Plan d’action (SMART)
# =========================
def heuristic_plan_eval(objective: str, context: str, actions: List[str], obstacles: str,
                        kpis: str, deadline: Optional[str]) -> Dict[str, Any]:
    txt_all = " ".join([objective or "", context or "", obstacles or "", kpis or ""] + [a or "" for a in actions])
    tokens = re.findall(r"\w+", txt_all.lower())

    # Critères SMART (très simple)
    specific = len(objective.strip()) >= 20 if objective else False
    measurable = bool(re.search(r"(\d+|%|taux|kpi|score|indicateur|x\/\d)", (objective + " " + kpis).lower()))
    achievable = sum(1 for a in actions if (a or "").strip()) >= 2
    relevant = len(context.strip()) >= 15 if context else False
    timebound = bool(deadline)

    score = sum([specific, measurable, achievable, relevant, timebound])
    if score >= 4: s = 5
    elif score == 3: s = 4
    elif score == 2: s = 3
    else: s = 2

    missing = []
    if not specific:  missing.append("Rends l’objectif plus **spécifique** (verbe d’action, périmètre).")
    if not measurable: missing.append("Ajoute des **indicateurs chiffrés** (%/nombre, seuils, fréquence).")
    if not achievable: missing.append("Détaille **2–3 actions concrètes** (qui fait quoi, quand).")
    if not relevant:   missing.append("Relie à l’**impact métier** (qualité, délai, risque, satisfaction).")
    if not timebound:  missing.append("Fixe une **échéance** (date précise).")

    # Proposition SMART courte
    d = f" d’ici le {deadline}" if deadline else " sous 6 semaines"
    improved = f"« {objective.strip() if objective else 'Définir un objectif'}{d}, mesuré par {kpis or 'un indicateur (%/nb)'} ; " \
               f"mise en œuvre via {', '.join([a for a in actions if (a or '').strip()][:3])}. »"

    return {
        "score": s,
        "label": label_from_score(s),
        "feedback": "Plan cohérent." if s >= 4 else "Plan à préciser sur certains critères SMART.",
        "suggestions": missing[:3] if missing else ["Conserve le suivi hebdomadaire des indicateurs."],
        "improved": improved
    }

def gpt_plan_eval(objective: str, context: str, actions: List[str], obstacles: str,
                  kpis: str, deadline: Optional[str]) -> Dict[str, Any]:
    if not client:
        return heuristic_plan_eval(objective, context, actions, obstacles, kpis, deadline)
    try:
        prompt = f"""
Tu joues le rôle d’un Coach IA. Évalue ce plan d’action au regard des critères SMART et renvoie un JSON STRICT :

{{
  "score": 2..5,
  "label": "Excellent" | "C’est vraiment encourageant" | "Tu es sur la bonne voie" | "Argh, à renforcer",
  "feedback": "1–2 phrases de synthèse",
  "suggestions": ["3 conseils concrets maximum"],
  "improved": "réécriture SMART synthétique en 2–3 lignes"
}}

Contexte : {context}
Objectif : {objective}
Actions : {actions}
Obstacles : {obstacles}
KPIs : {kpis}
Échéance : {deadline or "N/A"}
"""
        resp = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {"role": "system", "content": "Tu es un coach pédagogique exigeant et bienveillant."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            max_tokens=500,
        )
        text = (resp.choices[0].message.content or "").strip()
        data = json.loads(text)
        s = int(data.get("score", 3))
        s = max(2, min(5, s))
        return {
            "score": s,
            "label": data.get("label") or label_from_score(s),
            "feedback": data.get("feedback") or "",
            "suggestions": (data.get("suggestions") or [])[:3],
            "improved": data.get("improved") or "",
        }
    except Exception:
        return heuristic_plan_eval(objective, context, actions, obstacles, kpis, deadline)

# =========================
# Onglets : Exercices / Plan d’action
# =========================
tab_exo, tab_plan = st.tabs(["📝 Exercices", "🗺️ Plan d’action (SMART)"])

# =========================
# Onglet 1 — Exercices
# =========================
with tab_exo:
    if not DATA:
        st.info("ℹ️ Aucun exercice publié pour l’instant. Utilise l’Admin pour publier des exercices.")
    else:
        exercises = [ex for ex in DATA.get(selected_theme, []) if isinstance(ex, dict) and ex.get("question")]
        total = len(exercises)
        if total == 0:
            st.info("ℹ️ Aucun exercice pour ce thème.")
        else:
            if st.session_state.current_index >= total:
                st.session_state.current_index = 0
            idx = st.session_state.current_index
            exo = exercises[idx]

            def type_key(s: str) -> str:
                s = (s or "").strip().lower()
                if s in ("multiple choice", "qcm"):
                    return "multiple_choice"
                if s in ("fill in the blank", "fill-in-the-blank", "texte à trous", "texte a trous"):
                    return "fill_blank"
                if s in ("open ended", "open question", "question ouverte"):
                    return "open_ended"
                return s

            exo_tk = type_key(exo.get("type"))
            st.subheader(f"📝 Exercice {idx+1} / {total}")
            st.markdown(f"**Type** : {exo.get('type','?')} • **Thème** : {selected_theme}")
            st.markdown(f"**Question** : {exo.get('question','')}")

            # QCM
            if exo_tk == "multiple_choice":
                options = exo.get("options", [])
                correct = (exo.get("answer") or (exo.get("reponses_correctes", [None])[0]) or "")
                mc_key = f"mc_{selected_theme}_{idx}"
                try:
                    selected = st.radio("Choisissez une réponse :", options, index=None, key=mc_key)
                except TypeError:
                    placeholder = "— Sélectionnez —"
                    selected = st.radio("Choisissez une réponse :", [placeholder] + options, index=0, key=mc_key)
                    if selected == placeholder:
                        selected = None

                if st.button("✅ Valider ma réponse", key=f"val_mc_{selected_theme}_{idx}"):
                    if selected is None:
                        st.warning("Veuillez sélectionner une réponse.")
                    else:
                        is_correct = (selected == correct)
                        if not st.session_state.validated.get((selected_theme, idx)):
                            st.session_state.scores[selected_theme] = st.session_state.scores.get(selected_theme, 0) + (1 if is_correct else 0)
                        st.session_state.validated[(selected_theme, idx)] = True

                        if is_correct:
                            st.success("✅ Bonne réponse")
                            fb = "Bonne réponse"
                        else:
                            st.error(f"❌ Mauvaise réponse — attendu : {correct}")
                            fb = f"Mauvaise réponse — attendu : {correct}"

                        log_attempt(user_email, selected_theme, exo, 1.0 if is_correct else 0.0, level="", feedback=fb)

                if st.button("🔁 Rejouer cet exercice", key=f"retry_mc_{selected_theme}_{idx}"):
                    st.session_state["pending_retry"] = {"theme": selected_theme, "idx": idx}
                    st.rerun()

            # Texte à trous
            elif exo_tk == "fill_blank":
                fib_key = f"fib_{selected_theme}_{idx}"
                expected_raw = (exo.get("answer") or (exo.get("blanks", [None])[0]) or "")
                st.text_input("Votre réponse :", key=fib_key)

                if st.button("✅ Valider ma réponse", key=f"val_fib_{selected_theme}_{idx}"):
                    user_answer = st.session_state.get(fib_key, "")
                    expected = str(expected_raw).strip().lower()
                    given = str(user_answer).strip().lower()
                    is_correct = bool(expected) and (given == expected or fuzzy_equal(given, expected, tolerance=0.2))

                    if not st.session_state.validated.get((selected_theme, idx)):
                        st.session_state.scores[selected_theme] = st.session_state.scores.get(selected_theme, 0) + (1 if is_correct else 0)
                    st.session_state.validated[(selected_theme, idx)] = True

                    if expected:
                        if is_correct:
                            st.success("✅ Bonne réponse")
                            fb = "Bonne réponse"
                        else:
                            st.error(f"❌ Mauvaise réponse — attendu : {expected_raw}")
                            fb = f"Mauvaise réponse — attendu : {expected_raw}"
                    else:
                        st.info("Réponse enregistrée.")
                        fb = "Réponse enregistrée"

                    log_attempt(user_email, selected_theme, exo, 1.0 if is_correct else 0.0, level="", feedback=fb)

                if st.button("🔁 Rejouer cet exercice", key=f"retry_fib_{selected_theme}_{idx}"):
                    st.session_state["pending_retry"] = {"theme": selected_theme, "idx": idx}
                    st.rerun()

            # Ouverte
            elif exo_tk == "open_ended":
                oe_key = f"oe_{selected_theme}_{idx}"
                st.text_area("Votre réponse :", height=160, key=oe_key)

                if st.button("✅ Valider ma réponse", key=f"val_oe_{selected_theme}_{idx}"):
                    user_answer = st.session_state.get(oe_key, "")
                    expected = exo.get("answer")
                    evaluation = gpt_open_eval(user_answer, exo.get("question",""), expected)
                    st.session_state.open_evals[(selected_theme, idx)] = evaluation

                    s25 = int(evaluation["score"])
                    s01 = to01(s25)

                    st.success(f"**{evaluation['label']}** — score {s25}/5")
                    if evaluation.get("feedback"):
                        st.info(f"💬 {evaluation['feedback']}")
                    if evaluation.get("suggestions"):
                        st.markdown("💡 **Pistes concrètes**")
                        for s in evaluation["suggestions"]:
                            st.markdown(f"- {s}")
                    if evaluation.get("improved"):
                        st.markdown("✍️ **Exemple de réponse améliorée (court)**")
                        st.code(evaluation["improved"], language="markdown")

                    log_attempt(
                        user_email, selected_theme, exo, s01,
                        level=evaluation["label"],
                        feedback=evaluation.get("feedback","")
                    )

                if st.button("🔁 Rejouer cet exercice", key=f"retry_oe_{selected_theme}_{idx}"):
                    st.session_state["pending_retry"] = {"theme": selected_theme, "idx": idx}
                    st.rerun()

            # Navigation
            cols = st.columns([1,1,5])
            with cols[0]:
                if st.button("⬅️ Revenir", key=f"prev_{selected_theme}_{idx}") and idx > 0:
                    st.session_state.current_index -= 1
                    st.rerun()
            with cols[1]:
                if st.button("➡️ Suivant", key=f"next_{selected_theme}_{idx}"):
                    if idx + 1 < total:
                        st.session_state.current_index += 1
                        st.rerun()
                    else:
                        st.success("🎉 Vous avez terminé tous les exercices de ce thème.")

# =========================
# Onglet 2 — Plan d’action (SMART)
# =========================
with tab_plan:
    st.subheader(f"🗺️ Plan d’action — {selected_theme or 'Générique'}")
    st.caption("Objectif SMART → Contexte → Actions → Obstacles → KPIs → Échéance. "
               "Valide avec l’IA (si dispo) puis enregistre.")

    # Charger le dernier plan existant (pré-remplissage)
    plans_db = load_plans()
    node = get_plan_node(plans_db, user_email or "anonymous", selected_theme or "Générique")
    latest = node.get("latest") or {}

    # Champs
    objectif = st.text_area("🎯 Objectif (SMART)", value=latest.get("objective",""), height=90,
                            placeholder="Ex. Augmenter le taux de complétion de 60% à 80% sur 6 semaines.")
    contexte = st.text_area("🏞️ Contexte (où/pourquoi)", value=latest.get("context",""), height=90)
    colA, colB, colC = st.columns(3)
    with colA:
        action1 = st.text_input("🛠️ Action 1", value=(latest.get("actions", ["","",""])+["","",""])[0])
    with colB:
        action2 = st.text_input("🛠️ Action 2", value=(latest.get("actions", ["","",""])+["","",""])[1])
    with colC:
        action3 = st.text_input("🛠️ Action 3 (facultatif)", value=(latest.get("actions", ["","",""])+["","",""])[2])
    obstacles = st.text_area("🧱 Obstacles (à lever)", value=latest.get("obstacles",""), height=70)
    kpis = st.text_area("📈 Indicateurs / KPIs", value=latest.get("kpis",""), height=70,
                        placeholder="Ex. % de complétion, délai moyen, score qualité…")
    deadline_default = parse_date(latest.get("deadline")) or date.today()
    deadline = st.date_input("🗓️ Échéance", value=deadline_default)

    actions_list = [action1, action2, action3]

    # Boutons
    cols = st.columns([1,1,2,2])
    with cols[0]:
        validate_ai = st.button("🧪 Valider avec l’IA")
    with cols[1]:
        save_btn = st.button("💾 Enregistrer le plan")

    # Évaluation (AI ou heuristique)
    plan_eval = None
    if validate_ai:
        plan_eval = gpt_plan_eval(objectif, contexte, actions_list, obstacles, kpis, deadline.isoformat() if deadline else None)
        st.session_state["plan_eval_cache"][(user_email, selected_theme)] = plan_eval

    # Affichage de la dernière évaluation (de cette session) si présente
    if not plan_eval:
        plan_eval = st.session_state["plan_eval_cache"].get((user_email, selected_theme))

    if plan_eval:
        st.success(f"**{plan_eval['label']}** — score {plan_eval['score']}/5")
        if plan_eval.get("feedback"):
            st.info(f"💬 {plan_eval['feedback']}")
        if plan_eval.get("suggestions"):
            st.markdown("💡 **Pistes d’amélioration**")
            for sgt in plan_eval["suggestions"]:
                st.markdown(f"- {sgt}")
        if plan_eval.get("improved"):
            st.markdown("✍️ **Version SMART proposée**")
            st.code(plan_eval["improved"], language="markdown")

    # Enregistrement
    if save_btn:
        entry = {
            "objective": objectif,
            "context": contexte,
            "actions": [a for a in actions_list if (a or "").strip()],
            "obstacles": obstacles,
            "kpis": kpis,
            "deadline": deadline.isoformat() if deadline else "",
            "timestamp": safe_now_iso(),
            "evaluation": plan_eval or heuristic_plan_eval(objectif, contexte, actions_list, obstacles, kpis, deadline.isoformat() if deadline else None),
        }
        node["history"].append(entry)
        node["latest"] = entry
        save_plans(plans_db)
        st.success("✅ Plan d’action enregistré.")

# user.py — EVERBOARDING (apprenant) — Version end-user centric
# - Accueil personnalisé + "Reprendre là où tu t’es arrêté"
# - Progression par thème (barre), objectifs jour/semaine (simples)
# - CTA plus clairs, célébrations, fin de thème => bascule Plan d’action
# - Conserve : rejouer, éval IA/locale, fuzzy pour texte à trous, persistance JSON

import os, json, re, unicodedata, difflib
from datetime import datetime, timezone, date, timedelta
from typing import Any, Dict, List, Optional

import streamlit as st

# =========================
# Config & chemins
# =========================
st.set_page_config(page_title="Ta progression EVERBOARDING", layout="wide")
st.title("🎓 Ta progression EVERBOARDING")

DATA_DIR = "data"
EXO_PATH = os.path.join(DATA_DIR, "exercices_valides.json")
MODE_PATH = os.path.join(DATA_DIR, "mode.json")
PROGRESS_PATH = os.path.join(DATA_DIR, "user_progress.json")
ACTION_PLANS_PATH = os.path.join(DATA_DIR, "action_plans.json")
PLANNING_PATH = os.path.join(DATA_DIR, "planning.json")
os.makedirs(DATA_DIR, exist_ok=True)

# =========================
# Mode (cloud/local) & OpenAI client (optionnel)
# =========================
try:
    mode = json.load(open(MODE_PATH, "r", encoding="utf-8")).get("mode", "local")
except Exception:
    mode = "local"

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
    try:
        v = float(x)
    except Exception:
        return 0.0
    if 0.0 <= v <= 1.0: return v
    if 2.0 <= v <= 5.0: return max(0.0, min(1.0, (v - 2.0) / 3.0))
    return max(0.0, min(1.0, v))

def norm(s: str) -> str:
    s = (s or "").strip().lower()
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()

def fuzzy_equal(a: str, b: str, tolerance: float = 0.2) -> bool:
    a, b = norm(a), norm(b)
    if not a or not b: return False
    ratio = difflib.SequenceMatcher(None, a, b).ratio()
    return (1.0 - ratio) <= tolerance

def today_local() -> date:
    # Simplifié : utilise la date locale du serveur
    return datetime.now().date()

# =========================
# Chargement des exercices
# =========================
def normalize_exercises(data: Any) -> Dict[str, List[Dict[str, Any]]]:
    # dict {theme:[...]}
    if isinstance(data, dict):
        return {str(k): (v if isinstance(v, list) else []) for k, v in data.items()}
    # list [{theme, exercises:[...]}]
    if isinstance(data, list) and all(isinstance(x, dict) for x in data):
        if all(("theme" in x and "exercises" in x and isinstance(x["exercises"], list)) for x in data):
            return {str(x["theme"]): x["exercises"] for x in data}
        # liste plate : regrouper par theme si présent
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
# Persistance : progress & plans
# =========================
def load_json(path: str, default: Any):
    try: return json.load(open(path, "r", encoding="utf-8"))
    except Exception: return default

def save_json(path: str, payload: Any):
    # écriture atomique pour éviter corruption
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)

def load_progress() -> Dict[str, Any]: return load_json(PROGRESS_PATH, {})
def save_progress(db: Dict[str, Any]): save_json(PROGRESS_PATH, db)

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

def load_plans() -> Dict[str, Any]: return load_json(ACTION_PLANS_PATH, {})
def save_plans(db: Dict[str, Any]): save_json(ACTION_PLANS_PATH, db)

def get_plan_node(db: Dict[str, Any], user: str, theme: str) -> Dict[str, Any]:
    return db.setdefault(user, {}).setdefault(theme, {"latest": {}, "history": []})

# =========================
# Planification RH (pour contexte utilisateur)
# =========================
def load_planning() -> Dict[str, Any]:
    p = load_json(PLANNING_PATH, {})
    if not isinstance(p, dict): return {"enabled": False}
    return {
        "enabled": bool(p.get("enabled")),
        "start_date": p.get("start_date"),
        "weeks": int(p.get("weeks", 3)),
    }

def parse_date_iso(s: str) -> Optional[date]:
    try:
        y, m, d = map(int, str(s).split("-"))
        return date(y, m, d)
    except Exception:
        return None

# =========================
# Évaluation ouverte (exercices)
# =========================
CANON_LABELS = ["Excellent", "C’est vraiment encourageant", "Tu es sur la bonne voie", "Argh, à renforcer"]

def label_from_score(score25: int) -> str:
    return {
        5: CANON_LABELS[0], 4: CANON_LABELS[1], 3: CANON_LABELS[2], 2: CANON_LABELS[3],
    }.get(max(2, min(5, int(score25))), CANON_LABELS[2])

def heuristic_open_eval(answer: str, question: str, expected: str = None) -> Dict[str, Any]:
    a = (answer or "").strip()
    if not a:
        return {
            "score": 2, "label": label_from_score(2),
            "feedback": "Réponse très courte ou absente.",
            "suggestions": ["Contexte → Actions → Résultats", "Ajoute un exemple + un indicateur."],
            "improved": "Ex. « Contexte : X. Actions : A,B,C. Résultats visés : +15% en 2 mois. »",
        }
    tokens = re.findall(r"\w+", a.lower()); uniq = len(set(tokens)); long = len(a)
    s = 5 if (long > 350 and uniq > 60) else 4 if (long > 200 and uniq > 40) else 3 if (long > 80 and uniq > 20) else 2
    return {
        "score": s, "label": label_from_score(s),
        "feedback": "Bonne base ; ajoute des métriques." if s <= 3 else "Solide ; précise des métriques.",
        "suggestions": ["Structure ta réponse", "1 exemple concret + 1 KPI"],
        "improved": "Ex. « Contexte… Actions… KPI & délai. »",
    }

def gpt_open_eval(answer: str, question: str, expected: str = None) -> Dict[str, Any]:
    if not client: return heuristic_open_eval(answer, question, expected)
    try:
        prompt = f"""
Évalue en français cette question ouverte. JSON STRICT :
{{
  "score": 2..5,
  "label": "Excellent" | "C’est vraiment encourageant" | "Tu es sur la bonne voie" | "Argh, à renforcer",
  "feedback": "1–2 phrases",
  "suggestions": ["..",".."],
  "improved": "réponse courte améliorée"
}}
Question : {question}
Éléments attendus : {expected or "N/A"}
Réponse : {answer}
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
        s = max(2, min(5, int(data.get("score", 3))))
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
# Session state
# =========================
def init_state():
    st.session_state.setdefault("current_index", 0)
    st.session_state.setdefault("scores", {})            # cumul par thème (session)
    st.session_state.setdefault("validated", {})         # {(theme, idx): True}
    st.session_state.setdefault("open_evals", {})        # {(theme, idx): dict}
    st.session_state.setdefault("pending_retry", None)
    st.session_state.setdefault("plan_eval_cache", {})   # {(user, theme): last_eval}

init_state()

# =========================
# Sidebar : identité, thème, mode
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
        selected_theme = st.text_input("Thème (si aucun exercice)", value="Générique").strip()
    st.divider()
    st.header("⚙️ Mode")
    st.caption(f"Évaluation IA : **{('Cloud GPT-4o' if client else 'Locale (heuristique)')}**")
    st.caption(f"Mode global : **{mode.upper()}**")

# =========================
# Accueil end-user : reprise + contexte RH + objectifs
# =========================
colA, colB, colC = st.columns([2,2,3])

with colA:
    st.subheader(f"👋 Bienvenue{f' {user_email}' if user_email else ''}")
    # Trouver le premier exercice non validé (dans cette session)
    total_for_theme = len([ex for ex in (DATA.get(selected_theme, []) if DATA else []) if isinstance(ex, dict) and ex.get("question")])
    first_unvalidated = None
    for i in range(total_for_theme):
        if not st.session_state.validated.get((selected_theme, i)):
            first_unvalidated = i; break
    if first_unvalidated is not None:
        if st.button("▶️ Reprendre là où tu t’es arrêté"):
            st.session_state.current_index = first_unvalidated
            st.experimental_rerun()

with colB:
    # Objectifs journaliers/hebdo simples basés sur user_progress
    db = load_progress()
    user_log = (db.get(user_email, {}) if user_email else {})
    today = today_local()
    week_start = today - timedelta(days=today.weekday())   # lundi
    done_today = 0; done_week = 0
    for theme, exmap in user_log.items():
        if not isinstance(exmap, dict): continue
        for _, node in exmap.items():
            for att in (node.get("history") or []):
                try:
                    dt = datetime.fromisoformat(str(att.get("timestamp","")).replace("Z","+00:00")).date()
                except Exception:
                    continue
                if dt == today: done_today += 1
                if week_start <= dt <= week_start + timedelta(days=6): done_week += 1
    DAILY_GOAL = 3; WEEKLY_GOAL = 10
    st.metric("🔥 Exercices aujourd’hui", f"{done_today}/{DAILY_GOAL}")
    st.metric("📅 Cette semaine", f"{done_week}/{WEEKLY_GOAL}")

with colC:
    plan_cfg = load_planning()
    if plan_cfg.get("enabled") and plan_cfg.get("start_date"):
        sd = parse_date_iso(plan_cfg["start_date"])
        if sd:
            ed = sd + timedelta(days=plan_cfg.get("weeks", 3) * 7 - 1)
            # Contexte (J restant)
            days_left = (ed - today_local()).days
            st.subheader("🗓️ Fenêtre RH")
            st.caption(f"Du **{sd.isoformat()}** au **{ed.isoformat()}** ({plan_cfg['weeks']} sem.)")
            st.caption(f"⏳ Jours restants : **{max(0, days_left)}**")

st.divider()

# =========================
# Onglets
# =========================
tab_exo, tab_plan = st.tabs(["📝 Exercices", "🗺️ Plan d’action (SMART)"])

# =========================
# Onglet — Exercices
# =========================
with tab_exo:
    if not DATA:
        st.info("ℹ️ Aucun exercice publié pour l’instant. Va dans l’espace Admin et clique « Publier ».")
    else:
        exos = [ex for ex in DATA.get(selected_theme, []) if isinstance(ex, dict) and ex.get("question")]
        total = len(exos)
        if total == 0:
            st.info("ℹ️ Aucun exercice pour ce thème.")
        else:
            # Progression par thème (session = validations cette session)
            validated_count = sum(1 for i in range(total) if st.session_state.validated.get((selected_theme, i)))
            st.progress(validated_count / max(1, total), text=f"Progression — {validated_count}/{total} exercices validés")

            # "pending_retry" : efface la saisie précédente et repositionne
            pending = st.session_state.pop("pending_retry", None)
            if pending and pending.get("theme") == selected_theme:
                ridx = int(pending.get("idx", 0))
                st.session_state.pop(f"mc_{selected_theme}_{ridx}", None)
                st.session_state.pop(f"fib_{selected_theme}_{ridx}", None)
                st.session_state.pop(f"oe_{selected_theme}_{ridx}", None)
                st.session_state.validated.pop((selected_theme, ridx), None)
                st.session_state.open_evals.pop((selected_theme, ridx), None)
                st.session_state.current_index = ridx

            if st.session_state.current_index >= total:
                st.session_state.current_index = 0
            idx = st.session_state.current_index
            exo = exos[idx]

            def type_key(s: str) -> str:
                s = (s or "").strip().lower()
                if s in ("multiple choice", "qcm"): return "multiple_choice"
                if s in ("fill in the blank", "fill-in-the-blank", "texte à trous", "texte a trous"): return "fill_blank"
                if s in ("open ended", "open question", "question ouverte"): return "open_ended"
                return s

            kind = type_key(exo.get("type"))
            st.subheader(f"📝 Exercice {idx+1}/{total} • {exo.get('type','?')}")
            st.markdown(f"**Thème :** {selected_theme}")
            st.markdown(f"**Question :** {exo.get('question','')}")

            # --- QCM ---
            if kind == "multiple_choice":
                options = exo.get("options", [])
                correct = (exo.get("answer") or (exo.get("reponses_correctes", [None])[0]) or "")
                mc_key = f"mc_{selected_theme}_{idx}"
                try:
                    selected = st.radio("Choisissez une réponse :", options, index=None, key=mc_key)
                except TypeError:
                    placeholder = "— Sélectionnez —"
                    selected = st.radio("Choisissez une réponse :", [placeholder] + options, index=0, key=mc_key)
                    if selected == placeholder: selected = None

                c1, c2 = st.columns([1,1])
                with c1:
                    if st.button("✅ Valider", key=f"val_mc_{selected_theme}_{idx}"):
                        if selected is None:
                            st.warning("Sélectionne une réponse pour valider.")
                        else:
                            is_correct = (selected == correct)
                            first_time = not st.session_state.validated.get((selected_theme, idx))
                            if first_time:
                                st.session_state.scores[selected_theme] = st.session_state.scores.get(selected_theme, 0) + (1 if is_correct else 0)
                            st.session_state.validated[(selected_theme, idx)] = True

                            if is_correct:
                                st.success("✅ Bonne réponse")
                                if first_time: st.balloons()
                                fb = "Bonne réponse"
                            else:
                                st.error(f"❌ Mauvaise réponse — attendu : {correct}")
                                fb = f"Mauvaise réponse — attendu : {correct}"

                            log_attempt(user_email, selected_theme, exo, 1.0 if is_correct else 0.0, level="", feedback=fb)

                with c2:
                    if st.button("🔁 Rejouer", key=f"retry_mc_{selected_theme}_{idx}"):
                        st.session_state["pending_retry"] = {"theme": selected_theme, "idx": idx}
                        st.experimental_rerun()

            # --- Texte à trous ---
            elif kind == "fill_blank":
                fib_key = f"fib_{selected_theme}_{idx}"
                st.text_input("Votre réponse :", key=fib_key)
                expected_raw = (exo.get("answer") or (exo.get("blanks", [None])[0]) or "")
                c1, c2 = st.columns([1,1])
                with c1:
                    if st.button("✅ Valider", key=f"val_fib_{selected_theme}_{idx}"):
                        user_answer = st.session_state.get(fib_key, "")
                        expected = str(expected_raw).strip().lower()
                        given = str(user_answer).strip().lower()
                        is_correct = bool(expected) and (given == expected or fuzzy_equal(given, expected, tolerance=0.2))
                        first_time = not st.session_state.validated.get((selected_theme, idx))
                        if first_time:
                            st.session_state.scores[selected_theme] = st.session_state.scores.get(selected_theme, 0) + (1 if is_correct else 0)
                        st.session_state.validated[(selected_theme, idx)] = True

                        if expected:
                            if is_correct:
                                st.success("✅ Bonne réponse")
                                if first_time: st.balloons()
                                fb = "Bonne réponse"
                            else:
                                st.error(f"❌ Mauvaise réponse — attendu : {expected_raw}")
                                fb = f"Mauvaise réponse — attendu : {expected_raw}"
                        else:
                            st.info("Réponse enregistrée.")
                            fb = "Réponse enregistrée"

                        log_attempt(user_email, selected_theme, exo, 1.0 if is_correct else 0.0, level="", feedback=fb)
                with c2:
                    if st.button("🔁 Rejouer", key=f"retry_fib_{selected_theme}_{idx}"):
                        st.session_state["pending_retry"] = {"theme": selected_theme, "idx": idx}
                        st.experimental_rerun()

            # --- Question ouverte ---
            elif kind == "open_ended":
                oe_key = f"oe_{selected_theme}_{idx}"
                st.text_area("Votre réponse :", height=170, key=oe_key)
                c1, c2 = st.columns([1,1])
                with c1:
                    if st.button("✅ Valider", key=f"val_oe_{selected_theme}_{idx}"):
                        user_answer = st.session_state.get(oe_key, "")
                        expected = exo.get("answer")
                        evaluation = gpt_open_eval(user_answer, exo.get("question",""), expected)
                        st.session_state.open_evals[(selected_theme, idx)] = evaluation

                        s25 = int(evaluation["score"]); s01 = to01(s25)
                        st.success(f"**{evaluation['label']}** — score {s25}/5")
                        if evaluation.get("feedback"): st.info(f"💬 {evaluation['feedback']}")
                        if evaluation.get("suggestions"):
                            st.markdown("💡 **Pistes concrètes**")
                            for sgt in evaluation["suggestions"]:
                                st.markdown(f"- {sgt}")
                        if evaluation.get("improved"):
                            st.markdown("✍️ **Exemple de réponse améliorée (court)**")
                            st.code(evaluation["improved"], language="markdown")
                        if s25 == 5: st.balloons()

                        log_attempt(user_email, selected_theme, exo, s01, level=evaluation["label"], feedback=evaluation.get("feedback",""))
                with c2:
                    if st.button("🔁 Rejouer", key=f"retry_oe_{selected_theme}_{idx}"):
                        st.session_state["pending_retry"] = {"theme": selected_theme, "idx": idx}
                        st.experimental_rerun()

            # --- Navigation ---
            st.markdown("---")
            nav1, nav2 = st.columns([1,1])
            with nav1:
                if st.button("⬅️ Précédent", key=f"prev_{selected_theme}_{idx}") and idx > 0:
                    st.session_state.current_index -= 1
                    st.experimental_rerun()
            with nav2:
                if st.button("➡️ Suivant", key=f"next_{selected_theme}_{idx}"):
                    if idx + 1 < total:
                        st.session_state.current_index += 1
                        st.experimental_rerun()
                    else:
                        st.success("🎉 Tu as terminé tous les exercices de ce thème !")
                        st.info("Passe au **Plan d’action (SMART)** pour transformer l’intention en actions concrètes.")
                        st.balloons()

# =========================
# Onglet — Plan d’action (SMART)
# =========================
with tab_plan:
    st.subheader(f"🗺️ Plan d’action — {selected_theme or 'Générique'}")
    st.caption("Objectif SMART → Contexte → Actions → Obstacles → KPIs → Échéance. "
               "Valide avec l’IA (si dispo) puis enregistre.")

    plans_db = load_plans()
    node = get_plan_node(plans_db, user_email or "anonymous", selected_theme or "Générique")
    latest = node.get("latest") or {}

    objectif = st.text_area("🎯 Objectif (SMART)", value=latest.get("objective",""), height=90,
                            placeholder="Ex. Augmenter le taux de complétion de 60% à 80% sur 6 semaines.")
    contexte = st.text_area("🏞️ Contexte (où/pourquoi)", value=latest.get("context",""), height=90)
    cA, cB, cC = st.columns(3)
    with cA:
        action1 = st.text_input("🛠️ Action 1", value=(latest.get("actions", ["","",""])+["","",""])[0])
    with cB:
        action2 = st.text_input("🛠️ Action 2", value=(latest.get("actions", ["","",""])+["","",""])[1])
    with cC:
        action3 = st.text_input("🛠️ Action 3 (facultatif)", value=(latest.get("actions", ["","",""])+["","",""])[2])
    obstacles = st.text_area("🧱 Obstacles (à lever)", value=latest.get("obstacles",""), height=70)
    kpis = st.text_area("📈 Indicateurs / KPIs", value=latest.get("kpis",""), height=70,
                        placeholder="Ex. % de complétion, délai moyen, score qualité…")
    default_deadline = None
    try:
        if latest.get("deadline"):
            y,m,d = map(int, str(latest["deadline"]).split("-"))
            default_deadline = date(y,m,d)
    except Exception:
        pass
    if default_deadline is None: default_deadline = today_local()
    deadline = st.date_input("🗓️ Échéance", value=default_deadline)
    actions_list = [action1, action2, action3]

    colx, coly = st.columns([1,1])
    with colx:
        validate_ai = st.button("🧪 Valider avec l’IA")
    with coly:
        save_btn = st.button("💾 Enregistrer")

    plan_eval = None
    if validate_ai:
        # heuristique si client indisponible
        def heuristic_plan_eval(objective, context, actions, obstacles, kpis, deadline_iso):
            specific = len((objective or "").strip()) >= 20
            measurable = bool(re.search(r"(\d+|%|taux|kpi|score|indicateur|x\/\d)", (objective + " " + (kpis or "")).lower()))
            achievable = sum(1 for a in actions if (a or "").strip()) >= 2
            relevant = len((context or "").strip()) >= 15
            timebound = bool(deadline_iso)
            score = sum([specific, measurable, achievable, relevant, timebound])
            s = 5 if score >= 4 else 4 if score == 3 else 3 if score == 2 else 2
            d = f" d’ici le {deadline_iso}" if deadline_iso else " sous 6 semaines"
            improved = f"« {objective.strip() or 'Définir un objectif'}{d}, mesuré par {kpis or 'un indicateur'} ; " \
                       f"mise en œuvre via {', '.join([a for a in actions if (a or '').strip()][:3])}. »"
            missing = []
            if not specific:  missing.append("Rends l’objectif plus spécifique (verbe d’action, périmètre).")
            if not measurable: missing.append("Ajoute des indicateurs chiffrés (%/nombre, seuils).")
            if not achievable: missing.append("Détaille 2–3 actions concrètes (qui fait quoi, quand).")
            if not relevant:   missing.append("Relie à l’impact métier (qualité, délai, risque, satisfaction).")
            if not timebound:  missing.append("Fixe une date précise.")
            return {
                "score": s, "label": label_from_score(s),
                "feedback": "Plan cohérent." if s >= 4 else "Plan à préciser (SMART).",
                "suggestions": missing[:3] if missing else ["Conserve un suivi hebdomadaire des indicateurs."],
                "improved": improved
            }

        deadline_iso = deadline.isoformat() if deadline else None
        if client:
            # Eval GPT sinon heuristique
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
Contexte : {contexte}
Objectif : {objectif}
Actions : {actions_list}
Obstacles : {obstacles}
KPIs : {kpis}
Échéance : {deadline_iso or "N/A"}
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
                data = json.loads((resp.choices[0].message.content or "").strip())
                s = max(2, min(5, int(data.get("score", 3))))
                plan_eval = {
                    "score": s,
                    "label": data.get("label") or label_from_score(s),
                    "feedback": data.get("feedback") or "",
                    "suggestions": (data.get("suggestions") or [])[:3],
                    "improved": data.get("improved") or "",
                }
            except Exception:
                plan_eval = heuristic_plan_eval(objectif, contexte, actions_list, obstacles, kpis, deadline_iso)
        else:
            plan_eval = heuristic_plan_eval(objectif, contexte, actions_list, obstacles, kpis, deadline_iso)

        st.session_state["plan_eval_cache"][(user_email, selected_theme)] = plan_eval

    if not plan_eval:
        plan_eval = st.session_state["plan_eval_cache"].get((user_email, selected_theme))

    if plan_eval:
        st.success(f"**{plan_eval['label']}** — score {plan_eval['score']}/5")
        if plan_eval.get("feedback"): st.info(f"💬 {plan_eval['feedback']}")
        if plan_eval.get("suggestions"):
            st.markdown("💡 **Pistes d’amélioration**")
            for sgt in plan_eval["suggestions"]:
                st.markdown(f"- {sgt}")
        if plan_eval.get("improved"):
            st.markdown("✍️ **Version SMART proposée**")
            st.code(plan_eval["improved"], language="markdown")

    if save_btn:
        entry = {
            "objective": objectif,
            "context": contexte,
            "actions": [a for a in actions_list if (a or "").strip()],
            "obstacles": obstacles,
            "kpis": kpis,
            "deadline": deadline.isoformat() if deadline else "",
            "timestamp": safe_now_iso(),
            "evaluation": plan_eval or {
                "score": 3, "label": label_from_score(3), "feedback": "", "suggestions": [], "improved": ""
            },
        }
        node["history"].append(entry)
        node["latest"] = entry
        save_plans(plans_db)
        st.success("✅ Plan d’action enregistré.")

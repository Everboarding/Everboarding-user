# dashboard_rh.py
import os
import json
import re
import unicodedata
from datetime import datetime, date, timedelta, timezone
from typing import Dict, Any, List

import pandas as pd
import numpy as np
import streamlit as st
import altair as alt

# =====================================================
# EVERBOARDING — Dashboard RH (fenêtre RH + hebdomadaire)
# - Lit data/user_progress.json (tentatives apprenants)
# - Lit data/user_plans.json (plans d’action SMART)
# - Lit data/planning.json (fenêtre RH optionnelle)
# - Filtres : apprenant(s), thèmes, période, dernières tentatives, anonymisation
# - KPI + Répartition niveaux + Timeline hebdo + Plans d’action
# =====================================================

st.set_page_config(page_title="Cockpit RH — EVERBOARDING", layout="wide")
st.title("📈 Cockpit RH — EVERBOARDING")

DATA_DIR = "data"
PROGRESS_PATH = os.path.join(DATA_DIR, "user_progress.json")
PLANS_PATH = os.path.join(DATA_DIR, "user_plans.json")
PLANNING_PATH = os.path.join(DATA_DIR, "planning.json")
os.makedirs(DATA_DIR, exist_ok=True)

# ---------- Helpers : dates / scores ----------
def safe_dt(ts: Any) -> datetime:
    """Tolérant : ISO8601 (+Z), timestamp, etc. → timezone aware UTC"""
    if ts is None:
        return datetime.now(timezone.utc)
    try:
        if isinstance(ts, (int, float)):
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        s = str(ts)
        if s.endswith("Z"):
            return datetime.fromisoformat(s.replace("Z", "+00:00"))
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            # on force UTC pour cohérence
            return dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return datetime.now(timezone.utc)

def to_score01(x: Any) -> float:
    """0..1 → 0..1 ; 2..5 (qualitatif) → (score-2)/3 ; clamp sinon"""
    try:
        v = float(x)
    except Exception:
        return 0.0
    if 0.0 <= v <= 1.0:
        return v
    if 2.0 <= v <= 5.0:
        return max(0.0, min(1.0, (v - 2.0) / 3.0))
    return max(0.0, min(1.0, v))

# ---------- Niveaux canoniques ----------
CANON_LEVELS = [
    "Excellent",
    "C’est vraiment encourageant",
    "Tu es sur la bonne voie",
    "Argh, à renforcer",
]

def _strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))

def label_from_score01(s01: float) -> str:
    s01 = max(0.0, min(1.0, float(s01)))
    s25 = int(round(2 + 3 * s01))  # 0..1 → ~2..5
    return {
        5: CANON_LEVELS[0],
        4: CANON_LEVELS[1],
        3: CANON_LEVELS[2],
        2: CANON_LEVELS[3],
    }.get(s25, CANON_LEVELS[2])

def canon_level(raw: Any, score01: float = None) -> str:
    """Normalise un libellé arbitraire vers nos 4 niveaux."""
    if raw is None or not str(raw).strip():
        return label_from_score01(score01 or 0.0)

    t = _strip_accents(str(raw)).lower()
    t = t.replace("’", "'").replace("c'", "c ")
    t = re.sub(r"[^a-z\s]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()

    if "excellent" in t:
        return CANON_LEVELS[0]
    if "encourag" in t or "vraiment" in t:
        return CANON_LEVELS[1]
    if "bonne voie" in t or ("bonne" in t and "voie" in t):
        return CANON_LEVELS[2]
    if "renforc" in t:
        return CANON_LEVELS[3]
    return label_from_score01(score01 or 0.0)

# ---------- Flatten user_progress.json ----------
def flatten_progress(raw: Dict[str, Any]) -> pd.DataFrame:
    rows: List[Dict[str, Any]] = []
    for user, bag in (raw or {}).items():
        if not isinstance(bag, dict):
            continue
        for theme, ex_map in bag.items():
            if theme.startswith("__"):
                continue
            if not isinstance(ex_map, dict):
                continue
            for exo_id, blob in ex_map.items():
                if not isinstance(blob, dict):
                    continue
                hist = blob.get("history") or []
                for i, att in enumerate(hist):
                    s01 = to_score01((att or {}).get("score", 0.0))
                    rows.append({
                        "user": user,
                        "theme": theme,
                        "exercise_id": exo_id,
                        "type": (att or {}).get("type", ""),
                        "score": s01,
                        "level_raw": (att or {}).get("level", ""),
                        "feedback": (att or {}).get("feedback", ""),
                        "timestamp": safe_dt((att or {}).get("timestamp")),
                        "is_latest": False,
                        "attempt_no": i + 1,
                    })
                latest = blob.get("latest") or {}
                if latest:
                    s01 = to_score01(latest.get("score", 0.0))
                    rows.append({
                        "user": user,
                        "theme": theme,
                        "exercise_id": exo_id,
                        "type": latest.get("type", ""),   # <- fix: plus de parenthèse en trop
                        "score": s01,
                        "level_raw": latest.get("level", ""),
                        "feedback": latest.get("feedback", ""),
                        "timestamp": safe_dt(latest.get("timestamp")),
                        "is_latest": True,
                        "attempt_no": len(hist) + 1,
                    })
    if not rows:
        return pd.DataFrame(columns=[
            "user","theme","exercise_id","type","score","level_raw","feedback","timestamp","is_latest","attempt_no","date","level"
        ])
    df = pd.DataFrame(rows)
    df["date"] = df["timestamp"].dt.date
    df["level"] = df.apply(lambda r: canon_level(r.get("level_raw"), r.get("score")), axis=1)
    return df

# ---------- Plans d’action ----------
def flatten_plans(raw: Dict[str, Any]) -> pd.DataFrame:
    """user_plans.json attendu au format :
    {
      "user@email": {
         "theme": [
             {"objective": "...", "quality": 2..5 ou 0..1, "timestamp": "...", "deadline": "...", "level": "..."}
         ]
      }
    }
    """
    rows: List[Dict[str, Any]] = []
    if not isinstance(raw, dict):
        return pd.DataFrame(columns=["user","theme","objective","quality01","level","timestamp","deadline"])
    for user, themes in raw.items():
        if not isinstance(themes, dict):
            continue
        for theme, items in themes.items():
            if not isinstance(items, list):
                continue
            for it in items:
                q01 = to_score01(it.get("quality"))
                lvl = canon_level(it.get("level") or "", q01)
                rows.append({
                    "user": user,
                    "theme": theme,
                    "objective": it.get("objective",""),
                    "quality01": q01,
                    "level": lvl,
                    "timestamp": safe_dt(it.get("timestamp")),
                    "deadline": safe_dt(it.get("deadline")) if it.get("deadline") else None,
                })
    if not rows:
        return pd.DataFrame(columns=["user","theme","objective","quality01","level","timestamp","deadline"])
    df = pd.DataFrame(rows)
    return df

# --- Cadre RH : planning.json ---
def load_planning() -> Dict[str, Any]:
    try:
        p = json.load(open(PLANNING_PATH, "r", encoding="utf-8"))
        if not isinstance(p, dict):
            return {"enabled": False}
        return {
            "enabled": bool(p.get("enabled")),
            "start_date": p.get("start_date"),
            "weeks": int(p.get("weeks", 3)),
        }
    except Exception:
        return {"enabled": False}

def parse_date_iso(s: str) -> date | None:
    try:
        y, m, d = map(int, str(s).split("-"))
        return date(y, m, d)
    except Exception:
        return None

# ---------- Load ----------
if not os.path.exists(PROGRESS_PATH):
    st.info("ℹ️ Aucune donnée d’exercices pour l’instant. Demandez aux apprenants de valider au moins une réponse.")
    st.stop()

try:
    raw_prog = json.load(open(PROGRESS_PATH, "r", encoding="utf-8"))
except Exception as e:
    st.error(f"❌ Lecture de {PROGRESS_PATH} impossible : {e}")
    st.stop()

df = flatten_progress(raw_prog)
if df.empty:
    st.info("ℹ️ Le fichier des tentatives existe mais ne contient aucune donnée exploitable.")
    st.stop()

# ---------- Sidebar ----------
with st.sidebar:
    st.header("🧭 Filtres")

    users = sorted(df["user"].unique())
    themes = sorted(df["theme"].unique())
    pick_users = st.multiselect("Apprenant(s)", users, default=users[: min(5, len(users))])
    pick_themes = st.multiselect("Thèmes", themes, default=themes)

    plan_cfg = load_planning()
    use_trame = False
    sd = ed = None
    if plan_cfg.get("enabled") and plan_cfg.get("start_date"):
        sd = parse_date_iso(plan_cfg["start_date"])
        if sd:
            ed = sd + timedelta(days=plan_cfg["weeks"] * 7 - 1)
            st.markdown("### 🗓️ Cadre RH")
            st.caption(f"Du **{sd.isoformat()}** au **{ed.isoformat()}** — ({plan_cfg['weeks']} semaine(s))")
            use_trame = st.checkbox("Respecter le cadre RH", value=True)

    # Période personnalisée (fallback)
    min_date, max_date = df["date"].min(), df["date"].max()
    default_from = max(min_date, date.today() - timedelta(days=20))
    default_to = max_date

    if use_trame and sd and ed:
        date_range = (sd, ed)
    else:
        date_range = st.date_input("Période d’analyse", (default_from, default_to), min_value=min_date, max_value=max_date)

    latest_only = st.checkbox("N’afficher que les dernières tentatives (exercices)", value=False)
    anonymize = st.checkbox("Anonymiser les identifiants", value=False)

# ---------- Apply filters ----------
flt = df.copy()
if pick_users:
    flt = flt[flt["user"].isin(pick_users)]
if pick_themes:
    flt = flt[flt["theme"].isin(pick_themes)]
if isinstance(date_range, (tuple, list)) and len(date_range) == 2:
    d0, d1 = date_range
    flt = flt[(flt["date"] >= d0) & (flt["date"] <= d1)]
if latest_only:
    flt = flt.sort_values("timestamp").groupby(["user","theme","exercise_id"], as_index=False).tail(1)

if flt.empty:
    st.warning("Aucun enregistrement ne correspond aux filtres.")
    st.stop()

# ---------- KPI ----------
col1, col2, col3, col4 = st.columns(4)
col1.metric("👥 Apprenants actifs", flt["user"].nunique())
col2.metric("📝 Tentatives (filtrées)", len(flt))
col3.metric("🔄 Replays (ensemble)", int((df.groupby(["user","theme","exercise_id"]).size() - 1).clip(lower=0).sum()))
col4.metric("⭐ Score moyen", f"{flt['score'].mean()*100:.1f}%")

# ---------- Répartition des niveaux qualitatifs (exercices) ----------
st.subheader("🎯 Répartition des niveaux qualitatifs (exercices)")
lvl = flt.copy()
lvl["level"] = lvl.apply(lambda r: canon_level(r.get("level"), r.get("score")), axis=1)
lvl_counts = (
    lvl.assign(level=pd.Categorical(lvl["level"], categories=CANON_LEVELS, ordered=True))
       .groupby("level", dropna=False).size().reset_index(name="count")
)
pie = alt.Chart(lvl_counts).mark_arc().encode(
    theta="count:Q",
    color=alt.Color("level:N", title="Niveau", scale=alt.Scale(domain=CANON_LEVELS)),
    tooltip=[alt.Tooltip("level:N"), alt.Tooltip("count:Q")],
).properties(height=320)
st.altair_chart(pie, use_container_width=True)

# ---------- Timeline hebdomadaire des scores ----------
st.subheader("⏱️ Timeline des scores (exercices) — agrégation HEBDO")

timeline = flt[["timestamp", "score", "user"]].copy()
timeline["user_display"] = np.where(
    anonymize,
    timeline["user"].rank(method="dense").astype(int).astype(str).radd("User "),
    timeline["user"],
)
# semaine commençant le lundi
timeline["week_start"] = (
    timeline["timestamp"]
      .dt.to_period("W-MON")
      .apply(lambda p: p.start_time)
)

weekly = (
    timeline.groupby(["user_display", "week_start"], as_index=False)
            .agg(score=("score", "mean"))
)
weekly["week_start"] = pd.to_datetime(weekly["week_start"])

line = (
    alt.Chart(weekly)
       .mark_line(point=True)
       .encode(
           x=alt.X(
               "week_start:T",
               title="Semaine",
               axis=alt.Axis(format="%d %b", labelAngle=0)  # sans heures
           ),
           y=alt.Y("score:Q", title="Score (0..1)", scale=alt.Scale(domain=[0, 1])),
           color=alt.Color("user_display:N", title="Apprenant"),
           tooltip=[
               alt.Tooltip("user_display:N", title="Apprenant"),
               alt.Tooltip("week_start:T", title="Semaine"),
               alt.Tooltip("score:Q", title="Score moyen (hebdo)", format=".2f"),
           ],
       )
       .properties(height=340)
)
st.altair_chart(line, use_container_width=True)

# ---------- Plans d’action : volume & qualité ----------
st.subheader("🧭 Plans d’action — volume & qualité")
plans_df = pd.DataFrame()
if os.path.exists(PLANS_PATH):
    try:
        raw_plans = json.load(open(PLANS_PATH, "r", encoding="utf-8"))
        plans_df = flatten_plans(raw_plans)
    except Exception as e:
        st.warning(f"⚠️ Lecture de {PLANS_PATH} impossible : {e}")

if not plans_df.empty:
    # filtres de cohérence côté plans
    pflt = plans_df.copy()
    if pick_users:
        pflt = pflt[pflt["user"].isin(pick_users)]
    if pick_themes:
        pflt = pflt[pflt["theme"].isin(pick_themes)]
    if isinstance(date_range, (tuple, list)) and len(date_range) == 2:
        d0, d1 = date_range
        pflt = pflt[(pflt["timestamp"].dt.date >= d0) & (pflt["timestamp"].dt.date <= d1)]

    # anonymisation
    pflt["user_display"] = np.where(
        anonymize,
        pflt["user"].rank(method="dense").astype(int).astype(str).radd("User "),
        pflt["user"],
    )

    # Volume par thème
    by_theme = pflt.groupby("theme").size().reset_index(name="plans")
    bar = alt.Chart(by_theme).mark_bar().encode(
        x=alt.X("plans:Q", title="Nombre de plans"),
        y=alt.Y("theme:N", sort="-x", title="Thème"),
        tooltip=[alt.Tooltip("theme:N"), alt.Tooltip("plans:Q")],
    ).properties(height=min(28 * max(1, len(by_theme)), 360))

    # Qualité (niveaux)
    pflt["level"] = pflt.apply(lambda r: canon_level(r.get("level"), r.get("quality01")), axis=1)
    by_level = (
        pflt.assign(level=pd.Categorical(pflt["level"], categories=CANON_LEVELS, ordered=True))
            .groupby("level", dropna=False).size().reset_index(name="count")
    )
    pie_plans = alt.Chart(by_level).mark_arc().encode(
        theta="count:Q",
        color=alt.Color("level:N", title="Niveau (plan)", scale=alt.Scale(domain=CANON_LEVELS)),
        tooltip=[alt.Tooltip("level:N"), alt.Tooltip("count:Q")],
    ).properties(height=320)

    c1, c2 = st.columns((1.1, 1))
    with c1:
        st.altair_chart(bar, use_container_width=True)
    with c2:
        st.altair_chart(pie_plans, use_container_width=True)

    with st.expander("📄 Détail des plans (filtres appliqués)"):
        show = pflt.sort_values("timestamp", ascending=False).copy()
        show["Qualité (0..1)"] = show["quality01"].round(3)
        if anonymize:
            anon_map = {u: f"User {i}" for i, u in enumerate(sorted(show['user'].unique()), start=1)}
            show["user"] = show["user"].map(anon_map)
        pretty = show[[
            "user","theme","objective","level","Qualité (0..1)","timestamp","deadline"
        ]].rename(columns={
            "user": "Apprenant",
            "theme": "Thème",
            "objective": "Objectif",
            "level": "Niveau",
            "timestamp": "Créé le",
            "deadline": "Échéance"
        })
        st.dataframe(pretty, use_container_width=True, height=300)
        csv_pl = pretty.to_csv(index=False).encode("utf-8")
        st.download_button("⬇️ Export CSV — Plans d’action", csv_pl, file_name="evb_plans_filtrés.csv", mime="text/csv")

else:
    st.info("Pas de plans d’action trouvés pour la sélection courante.")

# ---------- Bandeau fenêtre RH ----------
cfg = load_planning()
if cfg.get("enabled") and isinstance(date_range, (tuple, list)) and len(date_range) == 2:
    d0, d1 = date_range
    st.caption(f"🗓️ Fenêtre RH appliquée : {d0.isoformat()} → {d1.isoformat()} (durée {cfg.get('weeks', 3)} semaine(s)).")
else:
    st.caption("🗓️ Conseil : activez une fenêtre RH (ex. 3 semaines) via data/planning.json pour harmoniser l’analyse.")

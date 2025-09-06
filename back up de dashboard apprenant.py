# dashboard_apprenant.py
import os, json, re, unicodedata
from datetime import datetime, timezone, date, timedelta
from typing import Dict, Any, List

import pandas as pd
import numpy as np
import streamlit as st
import altair as alt

# =====================================================
# EVERBOARDING — Dashboard Apprenant
# - Lit data/user_progress.json (+ user_progress_demo.json si présent)
# - Cadre RH (planning.json), filtres, export
# - Colorimétrie par SCORE: 0→rouge, 0.4→orange, 0.7→vert, 1→bleu foncé
# - Ordre : KPI -> Score par thème -> Camembert niveaux -> Timeline -> Table
# =====================================================

st.set_page_config(page_title="Dashboard Apprenant — EVERBOARDING", layout="wide")
st.title("📊 Dashboard Apprenant — EVERBOARDING")

# 🎨 Echelles couleur
SCORE_DOMAIN = [0.0, 0.4, 0.7, 1.0]
SCORE_RANGE  = ['#EF4444', '#F97316', '#10B981', '#1D4ED8']  # rouge → orange → vert → bleu foncé

LEVEL_COLORS = {
    "Excellent": "#1D4ED8",                     # bleu foncé
    "C’est vraiment encourageant": "#3B82F6",   # bleu
    "Tu es sur la bonne voie": "#10B981",       # vert
    "Argh, à renforcer": "#F97316",             # orange
}

LINE_GREY = "#CBD5E1"  # ligne timeline neutre

DATA_DIR = "data"
DATA_PROGRESS = os.path.join(DATA_DIR, "user_progress.json")
PLANNING_PATH = os.path.join(DATA_DIR, "planning.json")
DEMO_PROGRESS = os.path.join(DATA_DIR, "user_progress_demo.json")
os.makedirs(DATA_DIR, exist_ok=True)

# ---------- Helpers : dates / scores ----------
def safe_dt(ts: Any) -> datetime:
    if ts is None:
        return datetime.now(timezone.utc)
    try:
        if isinstance(ts, (int, float)):
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        s = str(ts)
        if s.endswith("Z"):
            return datetime.fromisoformat(s.replace("Z", "+00:00"))
        return datetime.fromisoformat(s)
    except Exception:
        return datetime.now(timezone.utc)

def to_score01(x: Any) -> float:
    try:
        v = float(x)
    except Exception:
        return 0.0
    if 0.0 <= v <= 1.0:
        return v
    if 2.0 <= v <= 5.0:
        return max(0.0, min(1.0, (v - 2.0) / 3.0))
    return max(0.0, min(1.0, v))

# ---------- Niveaux : canon + normalisation ----------
CANON_LEVELS = [
    "Excellent",
    "C’est vraiment encourageant",
    "Tu es sur la bonne voie",
    "Argh, à renforcer",
]

def label_from_score01(s01: float) -> str:
    s01 = max(0.0, min(1.0, float(s01)))
    s25 = int(round(2 + 3 * s01))  # 0..1 -> 2..5 approx
    return {
        5: CANON_LEVELS[0],
        4: CANON_LEVELS[1],
        3: CANON_LEVELS[2],
        2: CANON_LEVELS[3],
    }.get(s25, CANON_LEVELS[2])

def _strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))

def canon_level(raw: Any, score01: float | None = None) -> str:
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

# ---------- Flatten user_progress ----------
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
                        "type": latest.get("type", ""),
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

# ---------- Load data ----------
if not os.path.exists(DATA_PROGRESS):
    st.info("ℹ️ Aucune donnée pour l’instant. Valide au moins une réponse dans l’espace apprenant.")
    st.stop()

try:
    raw = json.load(open(DATA_PROGRESS, "r", encoding="utf-8"))
except Exception as e:
    st.error(f"❌ Lecture de {DATA_PROGRESS} impossible : {e}")
    st.stop()

df = flatten_progress(raw)

demo_note = ""
if os.path.exists(DEMO_PROGRESS):
    try:
        demo_raw = json.load(open(DEMO_PROGRESS, "r", encoding="utf-8"))
        demo_df = flatten_progress(demo_raw)
        if not demo_df.empty:
            df = pd.concat([df, demo_df], ignore_index=True)
            demo_note = f"👥 Données démo chargées : +{demo_df['user'].nunique()} apprenants, {len(demo_df)} tentatives"
    except Exception:
        pass

if df.empty:
    st.info("ℹ️ Le fichier existe mais ne contient aucune tentative.")
    st.stop()

# ---------- Sidebar ----------
with st.sidebar:
    st.header("🧭 Filtres")

    if demo_note:
        st.info(demo_note)

    users = sorted(df["user"].unique())
    themes = sorted(df["theme"].unique())
    pick_users = st.multiselect("Apprenant(s)", users, default=users[: min(5, len(users))])
    pick_themes = st.multiselect("Thèmes", themes, default=themes)

    plan = load_planning()
    use_trame = False
    sd = ed = None
    if plan.get("enabled") and plan.get("start_date"):
        sd = parse_date_iso(plan["start_date"])
        if sd:
            ed = sd + timedelta(days=plan["weeks"] * 7 - 1)
            st.markdown("### 🗓️ Cadre RH")
            st.caption(f"Du **{sd.isoformat()}** au **{ed.isoformat()}** — ({plan['weeks']} semaine(s))")
            use_trame = st.checkbox("Respecter le cadre RH", value=True)

    # Période par défaut
    min_date, max_date = df["date"].min(), df["date"].max()
    default_from = max(min_date, date.today() - timedelta(days=20))
    default_to = max_date

    if use_trame and sd and ed:
        date_range = (sd, ed)
    else:
        date_range = st.date_input("Période", (default_from, default_to), min_value=min_date, max_value=max_date)

    latest_only = st.checkbox("N’afficher que les dernières tentatives", value=False)
    anonymize  = st.checkbox("Anonymiser les identifiants", value=False)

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

# ---------- KPI row ----------
col1, col2, col3, col4 = st.columns(4)
col1.metric("👥 Apprenants actifs", flt["user"].nunique())
col2.metric("📝 Tentatives (filtrées)", len(flt))
col3.metric("🔄 Replays (ensemble)", int((df.groupby(["user","theme","exercise_id"]).size() - 1).clip(lower=0).sum()))
col4.metric("⭐ Score moyen", f"{flt['score'].mean()*100:.1f}%")

# ---------- Score moyen par thème (couleur = score) ----------
st.subheader("📚 Score moyen par thème")
by_theme = flt.groupby("theme")["score"].mean().reset_index().sort_values("score", ascending=False)

chart_theme = alt.Chart(by_theme).mark_bar().encode(
    x=alt.X("score:Q", title="Score moyen (0..1)", scale=alt.Scale(domain=[0, 1])),
    y=alt.Y("theme:N", sort="-x", title="Thème"),
    color=alt.Color("score:Q", title="Score",
                    scale=alt.Scale(domain=SCORE_DOMAIN, range=SCORE_RANGE)),
    tooltip=[alt.Tooltip("theme:N"), alt.Tooltip("score:Q", format=".2f")]
).properties(height=min(28 * len(by_theme), 420))

st.altair_chart(chart_theme, use_container_width=True)

# ---------- (déplacé) Répartition des niveaux (camembert) ----------
st.subheader("🎯 Répartition des niveaux qualitatifs")
lvl = flt.copy()
lvl["level"] = lvl.apply(lambda r: canon_level(r.get("level"), r.get("score")), axis=1)
lvl_counts = (
    lvl.assign(level=pd.Categorical(lvl["level"], categories=CANON_LEVELS, ordered=True))
       .groupby("level", dropna=False).size().reset_index(name="count")
)

pie = alt.Chart(lvl_counts).mark_arc().encode(
    theta="count:Q",
    color=alt.Color(
        "level:N", title="Niveau",
        scale=alt.Scale(
            domain=CANON_LEVELS,
            range=[LEVEL_COLORS[k] for k in CANON_LEVELS]
        )
    ),
    tooltip=[alt.Tooltip("level:N"), alt.Tooltip("count:Q")]
).properties(height=300)

st.altair_chart(pie, use_container_width=True)

# ---------- (après) Timeline : ligne grise + points colorés par score ----------
st.subheader("⏱️ Progression temporelle (timeline des scores)")
timeline = flt.sort_values("timestamp").copy()
timeline["when"] = pd.to_datetime(timeline["timestamp"])
timeline["user_display"] = np.where(
    anonymize,
    timeline["user"].rank(method="dense").astype(int).astype(str).radd("User "),
    timeline["user"]
)

base = alt.Chart(timeline)

line = base.mark_line(color=LINE_GREY, opacity=0.9).encode(
    x=alt.X("when:T", title="Date/heure"),
    y=alt.Y("score:Q", title="Score (0..1)", scale=alt.Scale(domain=[0, 1])),
    detail="user_display:N",
)

pts = base.mark_circle(size=65).encode(
    x="when:T",
    y="score:Q",
    color=alt.Color("score:Q", title="Score",
                    scale=alt.Scale(domain=SCORE_DOMAIN, range=SCORE_RANGE)),
    tooltip=[
        alt.Tooltip("user_display:N", title="Apprenant"),
        alt.Tooltip("theme:N"),
        alt.Tooltip("exercise_id:N", title="Exercice"),
        alt.Tooltip("type:N", title="Type"),
        alt.Tooltip("score:Q", title="Score", format=".2f"),
        alt.Tooltip("when:T", title="Horodatage"),
    ]
)

st.altair_chart((line + pts).properties(height=360), use_container_width=True)

# ---------- Table + export ----------
st.subheader("📄 Détails des tentatives (filtres appliqués)")
show = flt.sort_values("timestamp", ascending=False).copy()
show["level"] = show.apply(lambda r: canon_level(r.get("level"), r.get("score")), axis=1)

if anonymize:
    anon_map = {u: f"User {i}" for i, u in enumerate(sorted(show['user'].unique()), start=1)}
    show["user"] = show["user"].map(anon_map)

pretty = show[[
    "user","theme","exercise_id","type","score","level","feedback","timestamp","attempt_no","is_latest"
]].rename(columns={
    "user":"Apprenant","theme":"Thème","exercise_id":"Exercice","type":"Type",
    "score":"Score (0..1)","level":"Niveau","feedback":"Feedback","timestamp":"Horodatage",
    "attempt_no":"Tentative #","is_latest":"Dernière"
})
st.dataframe(pretty, use_container_width=True, height=360)

csv = pretty.to_csv(index=False).encode("utf-8")
st.download_button("⬇️ Export CSV (filtres appliqués)", csv, file_name="dashboard_apprenant_export.csv", mime="text/csv")

# Banner si fenêtre RH active
plan = load_planning()
if plan.get("enabled") and (isinstance(date_range, (tuple, list)) and len(date_range) == 2):
    d0, d1 = date_range
    st.caption(f"🗓️ Fenêtre RH appliquée : {d0.isoformat()} → {d1.isoformat()} (durée {plan.get('weeks', 3)} semaine(s)).")
else:
    st.caption("🗓️ Conseil : l’Admin peut définir une fenêtre (ex. 3 semaines) écrite dans data/planning.json.")

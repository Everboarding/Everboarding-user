# dashboard_rh.py
import os, json, re, unicodedata
from datetime import datetime, timezone, date, timedelta
from typing import Dict, Any, List, Tuple

import pandas as pd
import numpy as np
import streamlit as st
import altair as alt

# =====================================================
# EVERBOARDING — Cockpit RH
# - Lit data/user_progress.json (exercices + plans d'action)
# - Lit data/planning.json (fenêtre RH)
# - Filtres: apprenants, thèmes, période, "cadre RH", dernières tentatives, anonymisation
# - KPI, répartition des niveaux, timeline hebdomadaire, plans d’action
# =====================================================

st.set_page_config(page_title="Cockpit RH — EVERBOARDING", layout="wide")
st.title("📈 Cockpit RH — EVERBOARDING")

DATA_DIR = "data"
DATA_PROGRESS = os.path.join(DATA_DIR, "user_progress.json")
PLANNING_PATH = os.path.join(DATA_DIR, "planning.json")
os.makedirs(DATA_DIR, exist_ok=True)

# ---------- Helpers : dates / scores ----------
def safe_dt(ts: Any) -> datetime:
    """Tolérant : ISO8601, ISO+Z, timestamp numérique, etc."""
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
    """Convertit tout en 0..1. Si on reçoit 2..5 (qualitatif), convertit en (score-2)/3."""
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
    """Normalise tous les libellés vers les 4 niveaux canoniques."""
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

# ---------- Flatten EXERCICES ----------
def flatten_progress(raw: Dict[str, Any]) -> pd.DataFrame:
    rows: List[Dict[str, Any]] = []
    for user, bag in (raw or {}).items():
        if not isinstance(bag, dict):
            continue
        for theme, ex_map in bag.items():
            if theme.startswith("__"):   # metadata, plans, etc.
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

# ---------- Flatten PLANS D’ACTION (si présents) ----------
def flatten_plans(raw: Dict[str, Any]) -> pd.DataFrame:
    rows: List[Dict[str, Any]] = []

    # 1) global : raw["__plans"] = {user: [plans]}
    if isinstance(raw.get("__plans"), dict):
        for user, plist in raw["__plans"].items():
            if not isinstance(plist, list):
                continue
            for p in plist:
                rows.append({
                    "user": user,
                    "theme": (p or {}).get("theme", "Sans thème"),
                    "objective": (p or {}).get("objective", ""),
                    "quality_score": to_score01((p or {}).get("quality_score", 0.0)),
                    "level_raw": (p or {}).get("level", ""),
                    "feedback": (p or {}).get("feedback", ""),
                    "timestamp": safe_dt((p or {}).get("timestamp")),
                })

    # 2) local : raw[user]["__plans"] = [plans]
    for user, bag in (raw or {}).items():
        if not isinstance(bag, dict):
            continue
        plist = bag.get("__plans")
        if isinstance(plist, list):
            for p in plist:
                rows.append({
                    "user": user,
                    "theme": (p or {}).get("theme", "Sans thème"),
                    "objective": (p or {}).get("objective", ""),
                    "quality_score": to_score01((p or {}).get("quality_score", 0.0)),
                    "level_raw": (p or {}).get("level", ""),
                    "feedback": (p or {}).get("feedback", ""),
                    "timestamp": safe_dt((p or {}).get("timestamp")),
                })

    if not rows:
        return pd.DataFrame(columns=[
            "user","theme","objective","quality_score","level_raw","feedback","timestamp","date","level"
        ])
    df = pd.DataFrame(rows)
    df["date"] = df["timestamp"].dt.date
    df["level"] = df.apply(lambda r: canon_level(r.get("level_raw"), r.get("quality_score")), axis=1)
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
    st.info("ℹ️ Aucune donnée pour l’instant. Validez quelques exercices/plans dans l’espace apprenant.")
    st.stop()

try:
    raw = json.load(open(DATA_PROGRESS, "r", encoding="utf-8"))
except Exception as e:
    st.error(f"❌ Lecture de {DATA_PROGRESS} impossible : {e}")
    st.stop()

df_ex = flatten_progress(raw)        # exercices
df_pl = flatten_plans(raw)           # plans (facultatif)

if df_ex.empty and df_pl.empty:
    st.info("ℹ️ Le fichier existe mais ne contient encore aucune tentative ni plan.")
    st.stop()

# ---------- Sidebar ----------
with st.sidebar:
    st.header("🧭 Filtres")

    users = sorted(set(df_ex["user"].unique()).union(set(df_pl["user"].unique())))
    themes = sorted(set(df_ex["theme"].unique()).union(set(df_pl["theme"].unique())))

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

    base_df = df_ex if not df_ex.empty else df_pl
    min_date, max_date = base_df["date"].min(), base_df["date"].max()
    default_from = max(min_date, (max_date - timedelta(days=21)))
    default_to = max_date

    if use_trame and sd and ed:
        date_range = (sd, ed)
    else:
        date_range = st.date_input(
            "Période d’analyse",
            (default_from, default_to),
            min_value=min_date, max_value=max_date
        )

    latest_only = st.checkbox("N’afficher que les dernières tentatives (exercices)", value=False)
    anonymize = st.checkbox("Anonymiser les identifiants", value=False)

# ---------- Apply filters (exercices) ----------
flt_ex = df_ex.copy()
if pick_users:
    flt_ex = flt_ex[flt_ex["user"].isin(pick_users)]
if pick_themes:
    flt_ex = flt_ex[flt_ex["theme"].isin(pick_themes)]
if isinstance(date_range, (tuple, list)) and len(date_range) == 2:
    d0, d1 = date_range
    flt_ex = flt_ex[(flt_ex["date"] >= d0) & (flt_ex["date"] <= d1)]
if latest_only and not flt_ex.empty:
    flt_ex = (
        flt_ex.sort_values("timestamp")
              .groupby(["user","theme","exercise_id"], as_index=False)
              .tail(1)
    )

# ---------- Apply filters (plans) ----------
flt_pl = df_pl.copy()
if not flt_pl.empty:
    if pick_users:
        flt_pl = flt_pl[flt_pl["user"].isin(pick_users)]
    if pick_themes:
        flt_pl = flt_pl[flt_pl["theme"].isin(pick_themes)]
    if isinstance(date_range, (tuple, list)) and len(date_range) == 2:
        d0, d1 = date_range
        flt_pl = flt_pl[(flt_pl["date"] >= d0) & (flt_pl["date"] <= d1)]

if flt_ex.empty and flt_pl.empty:
    st.warning("Aucun enregistrement ne correspond aux filtres.")
    st.stop()

# ---------- KPI row ----------
col1, col2, col3, col4 = st.columns(4)
col1.metric("👥 Apprenants actifs",
            len(set(flt_ex["user"].unique()).union(set(flt_pl["user"].unique()))))
col2.metric("📝 Tentatives (filtrées)", len(flt_ex))
if not df_ex.empty:
    replays = int((df_ex.groupby(["user","theme","exercise_id"]).size() - 1).clip(lower=0).sum())
else:
    replays = 0
col3.metric("🔄 Replays (ensemble)", replays)
if not flt_ex.empty:
    col4.metric("⭐ Score moyen", f"{flt_ex['score'].mean()*100:.1f}%")
else:
    col4.metric("⭐ Score moyen", "—")

# ---------- Répartition des niveaux ----------
st.subheader("🎯 Répartition des niveaux qualitatifs (exercices)")
if not flt_ex.empty:
    lvl_counts = (
        flt_ex.assign(level=pd.Categorical(flt_ex["level"], categories=CANON_LEVELS, ordered=True))
             .groupby("level", dropna=False).size().reset_index(name="count")
    )
    pie = alt.Chart(lvl_counts).mark_arc().encode(
        theta="count:Q",
        color=alt.Color("level:N", title="Niveau", scale=alt.Scale(domain=CANON_LEVELS)),
        tooltip=[alt.Tooltip("level:N"), alt.Tooltip("count:Q")]
    ).properties(height=300)
    st.altair_chart(pie, use_container_width=True)
else:
    st.info("Pas d’exercices dans la sélection courante.")

# ---------- Timeline hebdomadaire des scores (ticks = 1/sem) ----------
st.subheader("⏱️ Timeline des scores (exercices) — par semaines (S.xx)")
if not flt_ex.empty:
    timeline = flt_ex[["timestamp", "score", "user"]].copy()
    timeline["user_display"] = np.where(
        anonymize,
        timeline["user"].rank(method="dense").astype(int).astype(str).radd("User "),
        timeline["user"],
    )

    iso = timeline["timestamp"].dt.isocalendar()
    timeline["iso_year"] = iso.year
    timeline["iso_week"] = iso.week

    # Index de tri et libellé discret par semaine (1 seul tick par semaine)
    timeline["week_ord"] = timeline["iso_year"] * 100 + timeline["iso_week"]
    timeline["week_id"] = "S. " + timeline["iso_week"].astype(int).astype(str).str.zfill(2)

    weekly = (
        timeline.groupby(["user_display", "iso_year", "iso_week", "week_ord", "week_id"], as_index=False)
                .agg(score=("score", "mean"))
    )

    lines = (
        alt.Chart(weekly)
           .mark_line(point=True)
           .encode(
               x=alt.X(
                   "week_id:N",
                   title="Semaine",
                   sort=alt.SortField(field="week_ord", order="ascending"),
                   axis=alt.Axis(labelAngle=0)
               ),
               y=alt.Y("score:Q", title="Score (0..1)", scale=alt.Scale(domain=[0, 1])),
               color=alt.Color("user_display:N", title="Apprenant"),
               order="week_ord:Q",
               tooltip=[
                   alt.Tooltip("user_display:N", title="Apprenant"),
                   alt.Tooltip("iso_year:Q", title="Année"),
                   alt.Tooltip("iso_week:Q", title="Semaine"),
                   alt.Tooltip("score:Q", title="Score moyen (hebdo)", format=".2f"),
               ],
           )
           .properties(height=340)
    )
    st.altair_chart(lines, use_container_width=True)
else:
    st.info("Pas d’exercices dans la sélection courante pour la timeline.")

# ---------- Plans d’action ----------
st.subheader("🧭 Plans d’action — volume & qualité")
if not flt_pl.empty:
    c1, c2 = st.columns([2, 1])

    with c1:
        vol = flt_pl.groupby("theme").size().reset_index(name="count").sort_values("count", ascending=False)
        bar = (
            alt.Chart(vol)
               .mark_bar()
               .encode(
                   x=alt.X("count:Q", title="Nb de plans"),
                   y=alt.Y("theme:N", sort="-x", title="Thème"),
                   tooltip=[alt.Tooltip("theme:N"), alt.Tooltip("count:Q")]
               )
               .properties(height=min(28 * max(1, len(vol)), 420))
        )
        st.altair_chart(bar, use_container_width=True)

    with c2:
        lvlp = (
            flt_pl.assign(level=pd.Categorical(flt_pl["level"], categories=CANON_LEVELS, ordered=True))
                 .groupby("level", dropna=False).size().reset_index(name="count")
        )
        piep = alt.Chart(lvlp).mark_arc().encode(
            theta="count:Q",
            color=alt.Color("level:N", title="Niveau (plan)", scale=alt.Scale(domain=CANON_LEVELS)),
            tooltip=[alt.Tooltip("level:N"), alt.Tooltip("count:Q")]
        ).properties(height=300)
        st.altair_chart(piep, use_container_width=True)

    with st.expander("📄 Voir les plans d’action (table)"):
        pretty_pl = flt_pl.sort_values("timestamp", ascending=False).copy()
        pretty_pl = pretty_pl.rename(columns={
            "user": "Apprenant",
            "theme": "Thème",
            "objective": "Objectif",
            "quality_score": "Qualité (0..1)",
            "level": "Niveau",
            "feedback": "Feedback",
            "timestamp": "Horodatage",
        })[["Apprenant","Thème","Objectif","Qualité (0..1)","Niveau","Feedback","Horodatage"]]

        if anonymize:
            anon_map = {u: f"User {i}" for i, u in enumerate(sorted(pretty_pl['Apprenant'].unique()), start=1)}
            pretty_pl["Apprenant"] = pretty_pl["Apprenant"].map(anon_map)

        st.dataframe(pretty_pl, use_container_width=True, height=320)

        csv_pl = pretty_pl.to_csv(index=False).encode("utf-8")
        st.download_button("⬇️ Export CSV — Plans d’action (filtres)", csv_pl,
                           file_name="evb_plans_filtres.csv", mime="text/csv")
else:
    st.info("Pas de plans d’action pour la sélection courante.")

# ---------- Bandeau fenêtre RH ----------
cfg = load_planning()
if cfg.get("enabled") and isinstance(date_range, (tuple, list)) and len(date_range) == 2:
    d0, d1 = date_range
    st.caption(f"🗓️ Fenêtre RH appliquée : {d0.isoformat()} → {d1.isoformat()} (durée {cfg.get('weeks', 3)} semaine(s)).")
else:
    st.caption("🗓️ Conseil : activez une fenêtre RH (ex. 3 semaines) via data/planning.json pour homogénéiser les périodes.")

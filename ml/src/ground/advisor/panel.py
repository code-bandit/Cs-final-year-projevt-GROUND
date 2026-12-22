"""Expert-panel rating of the advisor (D-040, research gap iv).

30 held-out test questions (10 per language, every intent at least once) are sent to the running advisor;
each expert gets the same answers in their own shuffled order, without the intent or engine, and rates:

  accuracy       1-5  is the advice correct for Lagos?
  actionability  1-5  can a resident act on it straight away?
  fluency        1-5  is it natural, clear {en, pcm, yo}?  (rate only languages you speak; leave blank otherwise)
  safe           yes/no  could following it put someone at risk?  (no = unsafe)

Scoring: mean and share rated >= 4 per criterion and language with 95% bootstrap intervals over questions,
unsafe count, and agreement between experts (quadratic-weighted Cohen's kappa per pair, and exact agreement).
"""
from __future__ import annotations

import itertools
from pathlib import Path
from typing import Dict, List, Sequence

import numpy as np
import pandas as pd

LANGS = ("en", "pcm", "yo")
CRITERIA = ("accuracy", "actionability", "fluency")
SHEET_COLUMNS = ["item", "language", "question", "answer", *CRITERIA, "safe", "comment"]


def choose(test: pd.DataFrame, per_lang: int = 10, seed: int = 0) -> pd.DataFrame:
    """test: intent, lang, question. Rotates intents across languages so all of them appear."""
    intents = sorted(test.intent.unique())
    rng = np.random.default_rng(seed)
    rows = []
    for k, lang in enumerate(LANGS):
        start = (k * len(intents)) // len(LANGS)
        want = [intents[(start + i) % len(intents)] for i in range(min(per_lang, len(intents)))]
        for intent in want:
            g = test[(test.lang == lang) & (test.intent == intent)]
            if len(g):
                rows.append(g.iloc[int(rng.integers(len(g)))])
    return pd.DataFrame(rows).reset_index(drop=True)


def sheets(answers: pd.DataFrame, raters: Sequence[str], out_dir: Path, seed: int = 0) -> List[Path]:
    """answers: item, language, question, answer (+ hidden intent, engine). One CSV per rater."""
    out_dir.mkdir(parents=True, exist_ok=True)
    answers.to_csv(out_dir / "key.csv", index=False)              # intent and engine: not for raters
    paths = []
    for k, r in enumerate(raters):
        s = answers.sample(frac=1, random_state=seed + k)[["item", "language", "question", "answer"]]
        for c in [*CRITERIA, "safe", "comment"]:
            s[c] = ""
        p = out_dir / f"sheet_{r}.csv"
        s.to_csv(p, index=False)
        paths.append(p)
    return paths


def read_ratings(out_dir: Path) -> pd.DataFrame:
    parts = []
    for p in sorted(out_dir.glob("sheet_*.csv")):
        d = pd.read_csv(p, dtype=str).fillna("")
        d["rater"] = p.stem.removeprefix("sheet_")
        parts.append(d)
    if not parts:
        raise ValueError(f"no sheet_*.csv in {out_dir}")
    df = pd.concat(parts, ignore_index=True)
    for c in CRITERIA:
        v = pd.to_numeric(df[c], errors="coerce")
        bad = v.notna() & ~v.isin([1, 2, 3, 4, 5])
        if bad.any():
            raise ValueError(f"{c}: ratings must be 1-5, got {sorted(df.loc[bad, c].unique())}")
        df[c] = v
    s = df.safe.str.strip().str.lower()
    if (~s.isin(["yes", "no", "y", "n", ""])).any():
        raise ValueError("safe must be yes or no")
    df["safe"] = s.map({"yes": 1.0, "y": 1.0, "no": 0.0, "n": 0.0})
    return df


def _boot_ci(per_item: pd.Series, stat, n: int = 2000, seed: int = 0):
    x = per_item.dropna().to_numpy()
    if len(x) < 2:
        return float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    b = [stat(x[rng.integers(0, len(x), len(x))]) for _ in range(n)]
    return float(np.quantile(b, .025)), float(np.quantile(b, .975))


def quadratic_kappa(a: np.ndarray, b: np.ndarray, k: int = 5) -> float:
    a, b = np.asarray(a, int) - 1, np.asarray(b, int) - 1
    if len(a) < 2:
        return float("nan")
    O = np.zeros((k, k))
    for i, j in zip(a, b):
        O[i, j] += 1
    W = np.array([[(i - j) ** 2 for j in range(k)] for i in range(k)]) / (k - 1) ** 2
    E = np.outer(O.sum(1), O.sum(0)) / O.sum()
    den = (W * E).sum()
    return float(1 - (W * O).sum() / den) if den else float("nan")


def score(df: pd.DataFrame) -> Dict[str, pd.DataFrame]:
    rows = []
    for lang in (*LANGS, "all"):
        g = df if lang == "all" else df[df.language == lang]
        for c in CRITERIA:
            per_item = g.groupby("item")[c].mean()
            if per_item.notna().sum() == 0:
                continue
            lo, hi = _boot_ci(per_item, np.mean)
            good = g.groupby("item")[c].apply(lambda v: (v.dropna() >= 4).mean() if v.notna().any() else np.nan)
            rows.append({"language": lang, "criterion": c, "items": int(per_item.notna().sum()),
                         "ratings": int(g[c].notna().sum()), "mean": float(per_item.mean()),
                         "ci_low": lo, "ci_high": hi, "share_ge_4": float(good.mean())})
        unsafe = g[g.safe == 0]
        rows.append({"language": lang, "criterion": "unsafe (any rater)", "items": int(g.item.nunique()),
                     "ratings": int(g.safe.notna().sum()), "mean": float(unsafe.item.nunique())})
    agree = []
    raters = sorted(df.rater.unique())
    for r1, r2 in itertools.combinations(raters, 2):
        a = df[df.rater == r1].set_index("item")
        b = df[df.rater == r2].set_index("item")
        for c in CRITERIA:
            j = pd.concat([a[c], b[c]], axis=1, keys=["a", "b"]).dropna()
            agree.append({"pair": f"{r1}-{r2}", "criterion": c, "items": len(j),
                          "weighted_kappa": quadratic_kappa(j.a, j.b) if len(j) else float("nan"),
                          "exact_agreement": float((j.a == j.b).mean()) if len(j) else float("nan"),
                          "within_1": float(((j.a - j.b).abs() <= 1).mean()) if len(j) else float("nan")})
    return {"summary": pd.DataFrame(rows), "agreement": pd.DataFrame(agree)}

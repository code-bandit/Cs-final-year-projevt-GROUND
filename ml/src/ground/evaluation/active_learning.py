"""Active-learning simulation (D-040): does choosing which cell-windows to label beat labelling at random?

Pool-based and retrospective: the training season is the pool, its labels play the reviewer (they are
revealed only when a window is "sent for review"), and every model is scored on the development
season. Each strategy starts from the same small seed set and adds one batch per round:

  random        windows drawn uniformly from the unlabelled pool
  uncertainty   the windows the current model is least sure about (probability nearest 0.5 after
                class balancing), the classic uncertainty-sampling rule
  ground        GROUND's review rule: uncertainty, at most `max_per_window` per issue window and
                round-robin over spatial blocks, so one storm or one area can't fill a batch

The model is the logistic regression from Stage B (median imputation, standardise, balanced L2), fixed C,
so the comparison is about which rows are labelled, not about tuning.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Sequence

import numpy as np
import pandas as pd

from ground.evaluation import metrics
from ground.models.logreg import make_pipeline

STRATEGIES = ("random", "uncertainty", "ground")


@dataclass
class SimConfig:
    seed_size: int = 40
    seed_positives: int = 5
    batch: int = 40
    rounds: int = 20
    repeats: int = 10
    C: float = 1.0
    max_per_window: int = 3


def _seed_set(y: np.ndarray, cfg: SimConfig, rng: np.random.Generator) -> np.ndarray:
    pos, neg = np.flatnonzero(y == 1), np.flatnonzero(y == 0)
    k = min(cfg.seed_positives, len(pos))
    return np.concatenate([rng.choice(pos, k, replace=False), rng.choice(neg, cfg.seed_size - k, replace=False)])


def _pick(strategy: str, p: np.ndarray, pool: np.ndarray, windows: np.ndarray, blocks: np.ndarray,
          n: int, cfg: SimConfig, rng: np.random.Generator) -> np.ndarray:
    if strategy == "random":
        return rng.choice(pool, min(n, len(pool)), replace=False)
    unc = 1 - np.abs(2 * p[pool] - 1)
    order = pool[np.lexsort((rng.random(len(pool)), -unc))]
    if strategy == "uncertainty":
        return order[:n]
    df = pd.DataFrame({"i": order, "w": windows[order], "b": blocks[order]})
    df = df[df.groupby("w").cumcount() < cfg.max_per_window]
    df = df.assign(r=df.groupby("b").cumcount()).sort_values("r", kind="stable")
    return df.i.to_numpy()[:n]


def _fit_score(X: pd.DataFrame, y: np.ndarray, idx: np.ndarray, Xd: pd.DataFrame, yd: np.ndarray, C: float):
    m = make_pipeline(C).fit(X.iloc[idx], y[idx])
    return m, metrics.average_precision(yd, m.predict_proba(Xd)[:, 1])


def simulate(train: pd.DataFrame, dev: pd.DataFrame, features: Sequence[str], cfg: SimConfig = SimConfig(),
             seed: int = 0) -> pd.DataFrame:
    """One row per (strategy, repeat, round): labels used, development PR-AUC, positives found."""
    train = train[train.label.notna()].reset_index(drop=True)
    dev = dev[dev.label.notna()]
    X, y = train[list(features)].astype(float), train.label.astype(int).to_numpy()
    Xd, yd = dev[list(features)].astype(float), dev.label.astype(int).to_numpy()
    windows = train.window_start.astype(str).to_numpy()
    blocks = train.cv_block.astype(str).to_numpy()
    rows: List[Dict] = []
    for rep in range(cfg.repeats):
        seed_idx = _seed_set(y, cfg, np.random.default_rng(seed + rep))
        for strategy in STRATEGIES:
            rng = np.random.default_rng(1000 * (seed + rep) + STRATEGIES.index(strategy))
            labelled = seed_idx.copy()
            for rnd in range(cfg.rounds + 1):
                m, ap = _fit_score(X, y, labelled, Xd, yd, cfg.C)
                rows.append({"strategy": strategy, "repeat": rep, "round": rnd, "labels": len(labelled),
                             "positives": int(y[labelled].sum()), "dev_pr_auc": ap})
                if rnd == cfg.rounds:
                    break
                pool = np.setdiff1d(np.arange(len(y)), labelled)
                p = m.predict_proba(X.iloc[pool])[:, 1] if strategy != "random" else None
                p_full = np.zeros(len(y))
                if p is not None:
                    p_full[pool] = p
                labelled = np.concatenate([labelled, _pick(strategy, p_full, pool, windows, blocks, cfg.batch, cfg, rng)])
    return pd.DataFrame(rows)


def full_pool_score(train: pd.DataFrame, dev: pd.DataFrame, features: Sequence[str], C: float = 1.0) -> float:
    train, dev = train[train.label.notna()], dev[dev.label.notna()]
    return _fit_score(train[list(features)].astype(float), train.label.astype(int).to_numpy(),
                      np.arange(len(train)), dev[list(features)].astype(float), dev.label.astype(int).to_numpy(), C)[1]


def summarise(curves: pd.DataFrame) -> pd.DataFrame:
    """Per strategy: mean PR-AUC at a few budgets, area under the curve (mean over rounds) with a
    paired 95% interval against random, and labels needed (median over repeats) to match the score
    random labelling reaches with the whole budget."""
    aulc = curves.groupby(["strategy", "repeat"]).dev_pr_auc.mean().unstack(0)
    budgets = sorted(curves["labels"].unique())
    target = float(curves[(curves.strategy == "random") & (curves["labels"] == budgets[-1])].dev_pr_auc.mean())
    out = []
    picks = [budgets[0], budgets[len(budgets) // 4], budgets[len(budgets) // 2], budgets[-1]]
    for s in STRATEGIES:
        c = curves[curves.strategy == s]
        mean = c.groupby("labels").dev_pr_auc.mean()
        reach = c[c.dev_pr_auc >= target].groupby("repeat")["labels"].min().reindex(range(c.repeat.nunique()))
        d = aulc[s] - aulc["random"]
        row = {"strategy": s, **{f"pr_auc@{b}": mean.get(b, np.nan) for b in picks},
               "aulc": float(aulc[s].mean()),
               "aulc_vs_random": float(d.mean()),
               "aulc_vs_random_95ci": "-" if s == "random" else
               f"{np.quantile(d, .025):+.4f} to {np.quantile(d, .975):+.4f}",
               "repeats_better_than_random": "-" if s == "random" else f"{int((d > 0).sum())}/{len(d)}",
               "labels_to_match_random_max": (f"{reach.median():.0f}" if reach.notna().all()
                                              else f"{reach.median():.0f} ({int(reach.isna().sum())} never)"
                                              if reach.notna().any() else "not reached"),
               "positives_found@max": float(c[c["labels"] == budgets[-1]].positives.mean())}
        out.append(row)
    return pd.DataFrame(out)

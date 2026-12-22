"""Intent model for the resident advisor (D-032).

A resident's question is mapped to one of the reviewed answers in configs/advisor/ (one "## ... {#id}"
section per intent, in English, Nigerian Pidgin and Yoruba). The model never writes text: every
answer it gives is a section two reviewers approve, so it cannot invent advice.

Features are TF-IDF weights of words, word pairs and character 2-4-grams of each word after
removing accents and tone marks (so "ìkún omi" and "ikun omi" match) and lower-casing. Character
n-grams make the model tolerant of the many spellings of Pidgin and of Yoruba typed without tone
marks. The classifier is multinomial logistic regression, with C chosen by stratified
cross-validation. The fitted weights are exported as JSON; the C# API (Domain/IntentModel.cs)
computes exactly the same features and scores, which `checks` in the export lets it verify.

A question whose best intent has probability below `threshold` is not matched; the API then falls
back to passage search, or says it does not know.
"""
from __future__ import annotations

import csv
import json
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np

MODEL_VERSION = "intent-v1"
CHAR_N = (2, 4)
LANGS = ("en", "pcm", "yo")
_HEAD = re.compile(r"^## (.+?)\s*\{#([a-z_]+)\}\s*$")


def normalise(text: str) -> str:
    """Lower-case, strip accents and tone marks, keep letters and digits only. Mirrored in C#."""
    s = unicodedata.normalize("NFKD", text)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").lower()
    s = "".join(c if c.isalnum() else " " for c in s)
    return " ".join(s.split())


def features(text: str) -> List[str]:
    """Words (w:), adjacent word pairs (b:) and character n-grams of each padded word (c:)."""
    words = normalise(text).split()
    out = [f"w:{w}" for w in words]
    out += [f"b:{a}_{b}" for a, b in zip(words, words[1:])]
    for w in words:
        p = f" {w} "
        for n in range(CHAR_N[0], CHAR_N[1] + 1):
            out += [f"c:{p[i:i + n]}" for i in range(len(p) - n + 1)]
    return out


def read_sections(path: Path) -> Dict[str, Tuple[str, str]]:
    """{intent id: (title, text)} for every '## Title {#id}' section of one markdown file."""
    out: Dict[str, Tuple[str, str]] = {}
    cur, title, body = None, "", []
    for line in path.read_text(encoding="utf-8").splitlines() + ["## end {#_end}"]:
        m = _HEAD.match(line)
        if m:
            if cur:
                out[cur] = (title, "\n".join(body).strip())
            title, cur, body = m.group(1), m.group(2), []
        elif cur:
            body.append(line)
    return out


def answers(advisor_dir: Path) -> Dict[str, Dict[str, Tuple[str, str]]]:
    """{language: {intent: (title, text)}}; English from the top folder, others from pcm/ and yo/."""
    out: Dict[str, Dict[str, Tuple[str, str]]] = {}
    for lang in LANGS:
        d = advisor_dir if lang == "en" else advisor_dir / lang
        out[lang] = {}
        for f in sorted(d.glob("*.md")):
            if f.name != "README.md":
                out[lang].update(read_sections(f))
    return out


def read_questions(path: Path) -> List[Tuple[str, str, str]]:
    with path.open(encoding="utf-8") as fh:
        return [(r["intent"], r["lang"], r["question"]) for r in csv.DictReader(fh)]


@dataclass
class Vectoriser:
    vocab: Dict[str, int]
    idf: np.ndarray

    @classmethod
    def fit(cls, texts: Sequence[str]) -> "Vectoriser":
        df: Counter = Counter()
        for t in texts:
            df.update(set(features(t)))
        vocab = {f: i for i, f in enumerate(sorted(df))}
        n = len(texts)
        idf = np.array([math.log((1 + n) / (1 + df[f])) + 1 for f in sorted(df)])
        return cls(vocab, idf)

    def transform(self, texts: Sequence[str]) -> np.ndarray:
        X = np.zeros((len(texts), len(self.vocab)))
        for r, t in enumerate(texts):
            for f, c in Counter(features(t)).items():
                j = self.vocab.get(f)
                if j is not None:
                    X[r, j] = (1 + math.log(c)) * self.idf[j]
            norm = np.linalg.norm(X[r])
            if norm > 0:
                X[r] /= norm
        return X


def _fit(texts, y, C):
    from sklearn.linear_model import LogisticRegression
    vec = Vectoriser.fit(texts)
    clf = LogisticRegression(C=C, max_iter=5000)
    clf.fit(vec.transform(texts), y)
    return vec, clf


def _proba(vec, clf, texts) -> np.ndarray:
    return clf.predict_proba(vec.transform(texts))


def cross_validate(texts, y, C, folds=5, seed=0) -> np.ndarray:
    """Out-of-fold class probabilities (stratified folds), columns in sorted class order."""
    from sklearn.model_selection import StratifiedKFold
    classes = sorted(set(y))
    P = np.zeros((len(texts), len(classes)))
    y = np.asarray(y)
    for tr, te in StratifiedKFold(folds, shuffle=True, random_state=seed).split(texts, y):
        vec, clf = _fit([texts[i] for i in tr], y[tr], C)
        p = _proba(vec, clf, [texts[i] for i in te])
        for k, c in enumerate(clf.classes_):
            P[te, classes.index(c)] = p[:, k]
    return P


def scores(P: np.ndarray, classes: List[str], y: Sequence[str], threshold: float) -> dict:
    pred = [classes[i] for i in P.argmax(1)]
    top = P.max(1)
    y = list(y)
    ok = np.array([a == b for a, b in zip(pred, y)])
    acc = top >= threshold
    return {"n": len(y), "accuracy": float(ok.mean()),
            "answered": float(acc.mean()),
            "accuracy_when_answered": float(ok[acc].mean()) if acc.any() else float("nan"),
            "pred": pred, "top": top}


def train(questions: List[Tuple[str, str, str]], grid=(1, 3, 10, 30, 100, 300, 1000), threshold: float = 0.3):
    texts = [q for _, _, q in questions]
    y = [i for i, _, _ in questions]
    classes = sorted(set(y))
    cv = {}
    for C in grid:
        cv[C] = scores(cross_validate(texts, y, C), classes, y, threshold)
    best = max(grid, key=lambda C: (cv[C]["accuracy"], -C))
    vec, clf = _fit(texts, y, best)
    return vec, clf, best, cv


def export(vec: Vectoriser, clf, C: float, threshold: float, path: Path, check_texts: Sequence[str]) -> dict:
    """Write the model as JSON for the C# API, with reference outputs it must reproduce."""
    P = _proba(vec, clf, check_texts)
    model = {
        "version": MODEL_VERSION,
        "trained_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "features": {"char_ngram": list(CHAR_N), "words": True, "word_pairs": True,
                     "tf": "1+ln(count)", "idf": "ln((1+n)/(1+df))+1", "norm": "l2",
                     "normalise": "NFKD, drop Mn, lower, non-alphanumeric to space"},
        "C": C,
        "threshold": threshold,
        "classes": list(clf.classes_),
        "vocab": vec.vocab,
        "idf": [round(float(v), 6) for v in vec.idf],
        "intercept": [round(float(v), 6) for v in clf.intercept_],
        "coef": [[round(float(v), 6) for v in row] for row in clf.coef_],
        "checks": [{"text": t, "intent": str(clf.classes_[p.argmax()]), "p": round(float(p.max()), 6)}
                   for t, p in zip(check_texts, P)],
    }
    path.write_text(json.dumps(model, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return model


def check_coverage(questions, ans) -> List[str]:
    """Problems that would make the API give a wrong or missing answer."""
    problems = []
    intents = {i for i, _, _ in questions}
    for i in sorted(intents):
        if i in ("warning_status",):        # answered from live warnings plus replies
            continue
        for lang in LANGS:
            if i not in ans[lang]:
                problems.append(f"no {lang} answer for intent '{i}'")
    for i, lang, _ in questions:
        if lang not in LANGS:
            problems.append(f"unknown language '{lang}' for intent '{i}'")
    return sorted(set(problems))

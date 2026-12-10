"""Pattern learner: estimates the probability a setup reaches +1R before its stop.

Trained on the user's own broker history through the backtester. Guarding against overfitting:
- walk-forward validation (always trained on the past, tested on the future),
- a final untouched out-of-sample period,
- the model is only switched on if it beats chance by a clear margin out-of-sample.
"""
from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

MIN_SAMPLES = 300
MIN_OOS_AUC = 0.55

PARAMS = dict(learning_rate=0.03, max_iter=300, max_leaf_nodes=15, min_samples_leaf=40,
              l2_regularization=5.0, early_stopping=False, random_state=42)


def _new_model():
    from sklearn.ensemble import HistGradientBoostingClassifier
    return HistGradientBoostingClassifier(**PARAMS)


@dataclass
class TrainReport:
    accepted: bool
    message: str
    samples: int
    base_rate: float
    fold_aucs: list[float]
    oos_auc: float
    oos_hit_rate_top: float     # hit rate of the top-scored third out-of-sample
    oos_hit_rate_all: float
    top_features: list[tuple[str, float]]

    def text(self) -> str:
        lines = [self.message,
                 f"Samples: {self.samples}   Base rate reaching 1R: {self.base_rate:.1%}"]
        if self.fold_aucs:
            lines.append("Walk-forward AUC per fold: " + ", ".join(f"{a:.3f}" for a in self.fold_aucs))
        if not math.isnan(self.oos_auc):
            lines.append(f"Out-of-sample AUC: {self.oos_auc:.3f} (0.5 = coin flip)")
            lines.append(f"Out-of-sample: top-scored third reached 1R {self.oos_hit_rate_top:.1%} "
                         f"vs {self.oos_hit_rate_all:.1%} for all setups")
        if self.top_features:
            lines.append("Most useful inputs: " + ", ".join(n for n, _ in self.top_features[:6]))
        return "\n".join(lines)


def _xy(trades) -> tuple[pd.DataFrame, np.ndarray, pd.Series]:
    rows = [{k: v for k, v in t.features.items() if not k.startswith("_")} for t in trades]
    X = pd.DataFrame(rows).fillna(0.0)
    y = np.array([1 if t.reached_1r else 0 for t in trades])
    times = pd.Series([t.signal_time for t in trades])
    order = np.argsort(np.array([pd.Timestamp(t).value for t in times]), kind="stable")
    return X.iloc[order].reset_index(drop=True), y[order], times.iloc[order].reset_index(drop=True)


class PatternModel:
    def __init__(self, booster=None, feature_names: list[str] | None = None, meta: dict | None = None):
        self.booster = booster
        self.feature_names = feature_names or []
        self.meta = meta or {}

    @property
    def ready(self) -> bool:
        return self.booster is not None

    def predict_many(self, feature_dicts: list[dict]) -> np.ndarray:
        X = pd.DataFrame([{k: d.get(k, 0.0) for k in self.feature_names} for d in feature_dicts],
                         columns=self.feature_names)
        return self.booster.predict_proba(X.fillna(0.0).astype(float))[:, 1]

    def predict(self, features: dict) -> float:
        return float(self.predict_many([features])[0])

    # -------------------------------------------------------------- persistence
    def save(self, path: Path) -> None:
        import joblib
        path = Path(path)
        joblib.dump(self.booster, path.with_suffix(".joblib"))
        path.with_suffix(".json").write_text(json.dumps(
            {"feature_names": self.feature_names, "meta": self.meta}, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "PatternModel | None":
        """Load the model this app saved in the user's own app-data folder."""
        import joblib
        path = Path(path)
        mf, js = path.with_suffix(".joblib"), path.with_suffix(".json")
        if not (mf.exists() and js.exists()):
            return None
        try:
            meta = json.loads(js.read_text(encoding="utf-8"))
            return cls(joblib.load(mf), meta["feature_names"], meta.get("meta", {}))
        except Exception as e:
            log.warning("Saved model could not be loaded (%s); retrain from the Model tab", e)
            return None


def _fit(X: pd.DataFrame, y: np.ndarray):
    m = _new_model()
    m.fit(X.astype(float), y)
    return m


def train(trades, n_folds: int = 4, oos_fraction: float = 0.2) -> tuple[PatternModel | None, TrainReport]:
    from sklearn.inspection import permutation_importance
    from sklearn.metrics import roc_auc_score

    if len(trades) < MIN_SAMPLES:
        return None, TrainReport(False, f"Not enough history to train ({len(trades)} setups; need "
                                 f"{MIN_SAMPLES}). Load more history or more markets.",
                                 len(trades), 0.0, [], math.nan, math.nan, math.nan, [])
    X, y, times = _xy(trades)
    n = len(X)
    base = float(y.mean())
    if y.min() == y.max():
        return None, TrainReport(False, "All setups had the same outcome; nothing to learn.",
                                 n, base, [], math.nan, math.nan, math.nan, [])

    n_oos = int(n * oos_fraction)
    dev_X, dev_y = X.iloc[: n - n_oos], y[: n - n_oos]
    oos_X, oos_y = X.iloc[n - n_oos:], y[n - n_oos:]

    # walk-forward on the development period
    fold_aucs = []
    fold_size = len(dev_X) // (n_folds + 1)
    for f in range(1, n_folds + 1):
        tr_end = fold_size * f
        te_end = fold_size * (f + 1)
        ytr, yte = dev_y[:tr_end], dev_y[tr_end:te_end]
        if len(set(ytr)) < 2 or len(set(yte)) < 2:
            continue
        b = _fit(dev_X.iloc[:tr_end], ytr)
        p_fold = b.predict_proba(dev_X.iloc[tr_end:te_end].astype(float))[:, 1]
        fold_aucs.append(float(roc_auc_score(yte, p_fold)))

    booster = _fit(dev_X, dev_y)
    if len(set(oos_y)) < 2:
        return None, TrainReport(False, "Out-of-sample period has only one outcome; need more data.",
                                 n, base, fold_aucs, math.nan, math.nan, math.nan, [])
    p = booster.predict_proba(oos_X.astype(float))[:, 1]
    oos_auc = float(roc_auc_score(oos_y, p))
    top = p >= np.quantile(p, 2 / 3)
    hit_top = float(oos_y[top].mean()) if top.any() else math.nan
    hit_all = float(oos_y.mean())
    pi = permutation_importance(booster, oos_X.astype(float), oos_y, scoring="roc_auc",
                                n_repeats=5, random_state=0)
    imp = sorted(zip(X.columns, pi.importances_mean), key=lambda kv: -kv[1])

    wf_ok = (np.mean(fold_aucs) >= 0.52) if fold_aucs else False
    accepted = oos_auc >= MIN_OOS_AUC and wf_ok and hit_top > hit_all
    if accepted:
        # final model uses all data, including the out-of-sample period
        booster = _fit(X, y)
        msg = "Model ACCEPTED: it ranked setups better than chance on data it never saw."
    else:
        msg = ("Model NOT used: it did not beat chance clearly enough on unseen data. Signals will "
               "use the rule-based score only (this protects you from an overfitted model).")
    rep = TrainReport(accepted, msg, n, base, fold_aucs, oos_auc, hit_top, hit_all,
                      [(k, float(v)) for k, v in imp])
    if not accepted:
        return None, rep
    model = PatternModel(booster, list(X.columns), {
        "trained": datetime.now(timezone.utc).isoformat(), "samples": n,
        "oos_auc": oos_auc, "base_rate": base,
        "period": [str(times.iloc[0]), str(times.iloc[-1])]})
    return model, rep

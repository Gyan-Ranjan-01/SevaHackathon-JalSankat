"""
Model Training & Causal Cross-Validation Splits for JalSanket (v2).
Implements Rule 4 strict temporal protocols cleanly and shares fold generators
directly with tests/test_leakage.py so fold boundaries are unit-tested:
1. Walk-Forward by year (2010..2026): train strictly on < test_start
2. Leave-One-Year-Out (LOYO 1998..2026): drop 14-day buffer on both sides of test year
3. Training-window selectors: all_history, last_20y, last_10y, all_recency_weighted
4. Formulations: direct log-level vs residual log-change, plus Ridge ARX linear baseline
5. Production fit on all available history up to DATA_END_DATE (1997-01-01..2026-12-04)
"""

import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from ml.config import (
    DATA_END_DATE,
    LOYO_BUFFER_DAYS,
    TRAINING_WINDOWS,
    UPSTREAM_CELLS,
)
from ml.features import EPSILON, FEATURE_COLUMNS, build_features_df

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jalsanket.train")

MODELS_DIR = Path("models")
MODELS_DIR.mkdir(parents=True, exist_ok=True)


def get_walk_forward_fold(
    df: pd.DataFrame,
    test_year: int,
    window_mode: str = "all_history",
) -> Tuple[pd.DataFrame, pd.DataFrame, Optional[np.ndarray]]:
    """
    Strictly causal rolling-origin split for a target test year.
    Returns (df_train, df_test, sample_weights_or_none).
    Guarantees every training row date is strictly < test_start.
    """
    if window_mode not in TRAINING_WINDOWS:
        raise ValueError(f"Unknown window_mode '{window_mode}'. Valid: {TRAINING_WINDOWS}")

    work = df.copy()
    work["date"] = pd.to_datetime(work["date"])
    test_start = pd.Timestamp(f"{test_year}-01-01")
    test_end = pd.Timestamp(f"{test_year}-12-31")

    df_test = work[(work["date"] >= test_start) & (work["date"] <= test_end)].copy()
    train_pool = work[work["date"] < test_start].copy()

    if window_mode == "last_20y":
        cutoff = test_start - pd.DateOffset(years=20)
        train_pool = train_pool[train_pool["date"] >= cutoff].copy()
    elif window_mode == "last_10y":
        cutoff = test_start - pd.DateOffset(years=10)
        train_pool = train_pool[train_pool["date"] >= cutoff].copy()

    weights: Optional[np.ndarray] = None
    if window_mode == "all_recency_weighted" and not train_pool.empty:
        max_yr = float(train_pool["date"].dt.year.max())
        yrs = train_pool["date"].dt.year.astype(float).values
        weights = np.clip(np.exp(-0.08 * (max_yr - yrs)), 0.25, 1.0)

    return train_pool.reset_index(drop=True), df_test.reset_index(drop=True), weights


def get_loyo_fold(
    df: pd.DataFrame,
    test_year: int,
    buffer_days: int = LOYO_BUFFER_DAYS,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Leave-One-Year-Out split across the full dataset with a +/- buffer_days exclusion
    around the held-out year to block lag/autocorrelation boundary leakage.
    """
    work = df.copy()
    work["date"] = pd.to_datetime(work["date"])
    test_start = pd.Timestamp(f"{test_year}-01-01")
    test_end = pd.Timestamp(f"{test_year}-12-31")
    buf_lo = test_start - pd.Timedelta(days=buffer_days)
    buf_hi = test_end + pd.Timedelta(days=buffer_days)

    df_test = work[(work["date"] >= test_start) & (work["date"] <= test_end)].copy()
    df_train = work[(work["date"] < buf_lo) | (work["date"] > buf_hi)].copy()
    return df_train.reset_index(drop=True), df_test.reset_index(drop=True)


def fit_arx_linear(X_train: pd.DataFrame, y_train: np.ndarray, sample_weight: Optional[np.ndarray] = None) -> Pipeline:
    pipe = Pipeline([
        ("scaler", StandardScaler()),
        ("ridge", Ridge(alpha=20.0)),
    ])
    if sample_weight is not None:
        pipe.fit(X_train, y_train, ridge__sample_weight=sample_weight)
    else:
        pipe.fit(X_train, y_train)
    return pipe


def fit_hgbr_models(
    X_train: pd.DataFrame,
    y_train: np.ndarray,
    fit_quantiles: bool = True,
    sample_weight: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    params = dict(
        max_iter=150,
        learning_rate=0.06,
        max_depth=5,
        min_samples_leaf=25,
        l2_regularization=1.5,
        random_state=42,
    )
    point = HistGradientBoostingRegressor(loss="squared_error", **params)
    point.fit(X_train, y_train, sample_weight=sample_weight)
    out: Dict[str, Any] = {"point": point}
    if fit_quantiles:
        q_params = dict(
            max_iter=120,
            learning_rate=0.06,
            max_depth=5,
            min_samples_leaf=25,
            l2_regularization=1.5,
            random_state=42,
        )
        for q_alpha, key in [(0.1, "q10"), (0.5, "q50"), (0.9, "q90")]:
            qm = HistGradientBoostingRegressor(loss="quantile", quantile=q_alpha, **q_params)
            qm.fit(X_train, y_train, sample_weight=sample_weight)
            out[key] = qm
    return out


def invert_predictions(
    raw_pred: np.ndarray,
    q_today: np.ndarray,
    formulation: str,
) -> np.ndarray:
    if formulation == "residual":
        base_log = np.log(np.maximum(q_today, 0.0) + EPSILON)
        pred_log = base_log + raw_pred
    else:
        pred_log = raw_pred
    # Clip exponent to avoid numerical blowup in extreme tails
    pred_log = np.clip(pred_log, -10.0, 13.0)
    return np.maximum(0.0, np.exp(pred_log) - EPSILON)


def train_production_models(
    formulation: str = "residual",
    window_mode: str = "all_history",
) -> None:
    """Train final production models across all genuine GloFAS data (DATA_START_DATE..DATA_END_DATE)."""
    stations_path = Path("data/stations.json")
    stations = json.loads(stations_path.read_text(encoding="utf-8"))
    raw_dir = Path("data/raw")

    for st in stations:
        st_id = st["id"]
        csv_path = raw_dir / f"{st_id}_merged.csv"
        df_raw = pd.read_csv(csv_path)
        df_feat = build_features_df(df_raw, include_targets=True)
        df_clean = df_feat.dropna(
            subset=FEATURE_COLUMNS + ["target_log_h1", "target_log_h2", "target_log_h3"]
        ).copy()

        # Apply winning window selection relative to latest date
        if window_mode == "last_20y":
            cutoff = pd.Timestamp(DATA_END_DATE) - pd.DateOffset(years=20)
            df_clean = df_clean[df_clean["date"] >= cutoff].copy()
        elif window_mode == "last_10y":
            cutoff = pd.Timestamp(DATA_END_DATE) - pd.DateOffset(years=10)
            df_clean = df_clean[df_clean["date"] >= cutoff].copy()

        weights: Optional[np.ndarray] = None
        if window_mode == "all_recency_weighted":
            max_yr = float(df_clean["date"].dt.year.max())
            yrs = df_clean["date"].dt.year.astype(float).values
            weights = np.clip(np.exp(-0.08 * (max_yr - yrs)), 0.25, 1.0)

        X = df_clean[FEATURE_COLUMNS]
        target_prefix = "target_res_h" if formulation == "residual" else "target_log_h"

        horizons_out: Dict[str, Any] = {}
        for h in (1, 2, 3):
            y = df_clean[f"{target_prefix}{h}"].values
            horizons_out[f"h{h}"] = fit_hgbr_models(X, y, fit_quantiles=True, sample_weight=weights)

        artifact = {
            "station_id": st_id,
            "feature_columns": FEATURE_COLUMNS,
            "formulation": formulation,
            "training_window": window_mode,
            "sklearn_version": sklearn.__version__,
            "data_start_date": str(df_clean["date"].min().date()),
            "data_end_date": str(df_clean["date"].max().date()),
            "rows_trained": int(len(df_clean)),
            "upstream_cell": UPSTREAM_CELLS.get(st_id),
            "horizons": horizons_out,
        }
        out_path = MODELS_DIR / f"{st_id}_models.joblib"
        joblib.dump(artifact, out_path)
        logger.info(
            "Saved production bundle %s (formulation=%s, window=%s, sklearn=%s, rows=%d)",
            out_path,
            formulation,
            window_mode,
            sklearn.__version__,
            len(df_clean),
        )


if __name__ == "__main__":
    train_production_models()

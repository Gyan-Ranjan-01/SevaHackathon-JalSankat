"""
Model training module for JalSanket.
Trains:
1. Persistence baseline: Q_hat(t+h) = Q(t)
2. Gradient Boosting point model: HistGradientBoostingRegressor (squared error)
3. Quantile Gradient Boosting models for uncertainty: quantiles = [0.1, 0.5, 0.9]
Horizons: t+1, t+2, t+3 days.
Splits:
- Train: 1984-2016
- Validation (config selection): 2017-2020
- Final pre-test fit: 1984-2020 (Train + Val)
- Out-of-sample test (evaluated in ml/evaluate.py): 2021-2025
"""

import json
import logging
from pathlib import Path
from typing import Dict, Any, Tuple
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from ml.features import build_features_df, FEATURE_COLUMNS, EPSILON

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jalsanket.train")

MODELS_DIR = Path("models")
MODELS_DIR.mkdir(parents=True, exist_ok=True)

TRAIN_END = pd.Timestamp("2016-12-31")
VAL_START = pd.Timestamp("2017-01-01")
VAL_END = pd.Timestamp("2020-12-31")
TEST_START = pd.Timestamp("2021-01-01")
TEST_END = pd.Timestamp("2025-12-31")

POINT_CANDIDATES = [
    {"max_iter": 120, "learning_rate": 0.06, "max_depth": 5, "min_samples_leaf": 25, "l2_regularization": 1.0},
    {"max_iter": 150, "learning_rate": 0.08, "max_depth": 6, "min_samples_leaf": 20, "l2_regularization": 1.0},
    {"max_iter": 200, "learning_rate": 0.05, "max_depth": 6, "min_samples_leaf": 20, "l2_regularization": 2.0},
]


def _calc_nse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    denom = float(np.sum((y_true - np.mean(y_true)) ** 2))
    if denom < 1e-9:
        return 0.0
    return float(1.0 - np.sum((y_true - y_pred) ** 2) / denom)


def train_station_models(station_id: str, csv_path: Path) -> Dict[str, Any]:
    logger.info(f"Training models for station: {station_id}...")
    df_raw = pd.read_csv(csv_path)
    df_feat = build_features_df(df_raw, include_targets=True)
    
    # Drop rows where lag features or 3-step targets are NaN
    df_clean = df_feat.dropna(subset=FEATURE_COLUMNS + ["target_log_h1", "target_log_h2", "target_log_h3"]).copy()
    
    # Temporal splits
    train_mask = df_clean["date"] <= TRAIN_END
    val_mask = (df_clean["date"] >= VAL_START) & (df_clean["date"] <= VAL_END)
    test_mask = (df_clean["date"] >= TEST_START) & (df_clean["date"] <= TEST_END)
    
    df_train = df_clean[train_mask]
    df_val = df_clean[val_mask]
    df_test = df_clean[test_mask]
    
    logger.info(
        f"Data splits: Train={len(df_train)} rows ({df_train['date'].min().date()} to {df_train['date'].max().date()}), "
        f"Val={len(df_val)} rows ({df_val['date'].min().date()} to {df_val['date'].max().date()}), "
        f"Test={len(df_test)} rows ({df_test['date'].min().date()} to {df_test['date'].max().date()})"
    )
    
    X_train = df_train[FEATURE_COLUMNS]
    X_val = df_val[FEATURE_COLUMNS]
    
    # Train combined train+val for final model evaluation or use train with early stopping on val
    X_train_val = pd.concat([X_train, X_val])
    
    trained_artifacts = {
        "station_id": station_id,
        "feature_columns": FEATURE_COLUMNS,
        "horizons": {},
        "validation_summary": {}
    }
    
    y_val_raw_map = {h: df_val[f"target_raw_h{h}"].values for h in [1, 2, 3]}

    for h in [1, 2, 3]:
        y_train_log = df_train[f"target_log_h{h}"]
        y_val_log = df_val[f"target_log_h{h}"]
        y_train_val_log = pd.concat([y_train_log, y_val_log])

        # Select point hyperparameters on 2017-2020 validation split
        best_cfg = POINT_CANDIDATES[1]
        best_val_nse = -1e9
        for cfg in POINT_CANDIDATES:
            cand = HistGradientBoostingRegressor(loss="squared_error", random_state=42, **cfg)
            cand.fit(X_train, y_train_log)
            val_pred_raw = np.maximum(0.0, np.exp(cand.predict(X_val)) - EPSILON)
            val_nse = _calc_nse(y_val_raw_map[h], val_pred_raw)
            if val_nse > best_val_nse:
                best_val_nse = val_nse
                best_cfg = cfg

        trained_artifacts["validation_summary"][f"t+{h}d"] = {
            "val_nse_selected": round(best_val_nse, 4),
            "selected_params": best_cfg,
        }

        # 1. Refit final point model on full pre-test window (1984-2020)
        point_model = HistGradientBoostingRegressor(
            loss="squared_error",
            random_state=42,
            **best_cfg,
        )
        point_model.fit(X_train_val, y_train_val_log)
        
        # 2. Quantile models (0.10, 0.50, 0.90)
        q10_model = HistGradientBoostingRegressor(
            loss="quantile",
            quantile=0.10,
            max_iter=120,
            learning_rate=0.08,
            max_depth=5,
            min_samples_leaf=25,
            random_state=42
        )
        q10_model.fit(X_train_val, y_train_val_log)
        
        q50_model = HistGradientBoostingRegressor(
            loss="quantile",
            quantile=0.50,
            max_iter=120,
            learning_rate=0.08,
            max_depth=5,
            min_samples_leaf=25,
            random_state=42
        )
        q50_model.fit(X_train_val, y_train_val_log)
        
        q90_model = HistGradientBoostingRegressor(
            loss="quantile",
            quantile=0.90,
            max_iter=120,
            learning_rate=0.08,
            max_depth=5,
            min_samples_leaf=25,
            random_state=42
        )
        q90_model.fit(X_train_val, y_train_val_log)
        
        trained_artifacts["horizons"][f"h{h}"] = {
            "point": point_model,
            "q10": q10_model,
            "q50": q50_model,
            "q90": q90_model
        }
        logger.info(
            f"Station {station_id} Horizon t+{h} trained (val NSE={best_val_nse:.4f}, "
            f"params={best_cfg})."
        )
        
    # Save artifacts to joblib
    artifact_path = MODELS_DIR / f"{station_id}_models.joblib"
    joblib.dump(trained_artifacts, artifact_path, compress=3)
    logger.info(f"Saved artifacts to {artifact_path} ({artifact_path.stat().st_size / 1024:.1f} KB)")
    
    return trained_artifacts


def main():
    stations_path = Path("data/stations.json")
    if not stations_path.exists():
        raise FileNotFoundError("data/stations.json missing")
        
    with open(stations_path, "r", encoding="utf-8") as f:
        stations = json.load(f)
        
    for st in stations:
        st_id = st["id"]
        csv_path = Path(f"data/raw/{st_id}_merged.csv")
        train_station_models(st_id, csv_path)
        
    logger.info("All station models successfully trained and serialized.")


if __name__ == "__main__":
    main()

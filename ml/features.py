"""
Leak-free Feature Engineering for JalSanket (v2).
Strict temporal separation: every feature at day t depends ONLY on records up to day t.
Includes baseline 21 causal features + Phase 1 upstream channel, multi-day rainfall,
antecedent precipitation / ERA5 soil-moisture proxies, and seasonal monsoon flag.
"""

import numpy as np
import pandas as pd

FEATURE_COLUMNS = [
    "q_lag_0",
    "q_lag_1",
    "q_lag_2",
    "q_lag_3",
    "q_lag_5",
    "q_lag_7",
    "q_lag_14",
    "q_roll_3",
    "q_roll_7",
    "q_roll_14",
    "q_diff_1",
    "q_diff_3",
    "rain_lag_0",
    "rain_lag_1",
    "rain_lag_2",
    "rain_lag_3",
    "rain_roll_3",
    "rain_roll_5",
    "rain_roll_7",
    "rain_roll_14",
    "rain_roll_30",
    "api_decay",
    "up_q_lag_0",
    "up_q_lag_1",
    "up_q_diff_1",
    "up_to_target_ratio",
    "soil_m_lag_0",
    "soil_m_roll_7",
    "is_monsoon",
    "sin_doy",
    "cos_doy",
]

EPSILON = 1e-3


def enforce_quantile_order(q10, center, q90):
    """Guarantee monotonic non-crossing prediction intervals (p10 <= center <= p90)."""
    lower = np.minimum(np.minimum(q10, center), q90)
    upper = np.maximum(np.maximum(q10, center), q90)
    if np.ndim(center) == 0:
        return float(lower), float(center), float(upper)
    return lower, center, upper


def build_features_df(df: pd.DataFrame, include_targets: bool = True) -> pd.DataFrame:
    """
    Transform raw hydrometeorological dataframe into causal feature matrix.
    Every feature at index t is computed using data from <= t ONLY.
    """
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)

    q = df["river_discharge"].astype(float)
    p = df["precipitation_sum"].astype(float).fillna(0.0)
    up_q = (
        df["upstream_discharge"].astype(float)
        if "upstream_discharge" in df.columns
        else q.copy()
    )

    # 1. Target river discharge lags, rolling means, and rates of change
    df["q_lag_0"] = q
    df["q_lag_1"] = q.shift(1)
    df["q_lag_2"] = q.shift(2)
    df["q_lag_3"] = q.shift(3)
    df["q_lag_5"] = q.shift(5)
    df["q_lag_7"] = q.shift(7)
    df["q_lag_14"] = q.shift(14)

    df["q_roll_3"] = q.rolling(window=3, min_periods=3).mean()
    df["q_roll_7"] = q.rolling(window=7, min_periods=7).mean()
    df["q_roll_14"] = q.rolling(window=14, min_periods=14).mean()

    df["q_diff_1"] = q.diff(1)
    df["q_diff_3"] = q.diff(3)

    # 2. Precipitation lags, multi-day accumulations, and causal Antecedent Precipitation Index
    df["rain_lag_0"] = p
    df["rain_lag_1"] = p.shift(1)
    df["rain_lag_2"] = p.shift(2)
    df["rain_lag_3"] = p.shift(3)

    df["rain_roll_3"] = p.rolling(window=3, min_periods=3).sum()
    df["rain_roll_5"] = p.rolling(window=5, min_periods=5).sum()
    df["rain_roll_7"] = p.rolling(window=7, min_periods=7).sum()
    df["rain_roll_14"] = p.rolling(window=14, min_periods=14).sum()
    df["rain_roll_30"] = p.rolling(window=30, min_periods=30).sum()

    # Causal rolling weighted sum over past 14 days (strictly finite window -> cutoff invariance)
    weights = np.array([0.85 ** i for i in range(13, -1, -1)], dtype=float)
    df["api_decay"] = p.rolling(window=14, min_periods=14).apply(
        lambda x: float(np.dot(x, weights)), raw=True
    )

    # 3. Upstream channel routing features
    df["up_q_lag_0"] = up_q
    df["up_q_lag_1"] = up_q.shift(1)
    df["up_q_diff_1"] = up_q.diff(1)
    df["up_to_target_ratio"] = up_q / (q + EPSILON)

    # 4. ERA5 soil moisture (or causal normalized API proxy when synthetic df lacks soil column)
    if "soil_moisture_0_to_7cm" in df.columns:
        sm = df["soil_moisture_0_to_7cm"].astype(float).ffill().bfill().fillna(0.25)
    else:
        sm = np.clip(0.15 + 0.002 * df["api_decay"].fillna(0.0), 0.1, 0.6)
    df["soil_m_lag_0"] = sm
    df["soil_m_roll_7"] = pd.Series(sm, index=df.index).rolling(window=7, min_periods=7).mean()

    # 5. Seasonality
    doy = df["date"].dt.dayofyear
    df["is_monsoon"] = df["date"].dt.month.isin([6, 7, 8, 9, 10]).astype(float)
    df["sin_doy"] = np.sin(2.0 * np.pi * doy / 365.25)
    df["cos_doy"] = np.cos(2.0 * np.pi * doy / 365.25)

    if include_targets:
        log_q_0 = np.log(np.maximum(q, 0.0) + EPSILON)
        for h in (1, 2, 3):
            q_next = q.shift(-h)
            log_q_h = np.log(np.maximum(q_next, 0.0) + EPSILON)
            df[f"target_raw_h{h}"] = q_next
            df[f"target_log_h{h}"] = log_q_h
            df[f"target_res_h{h}"] = log_q_h - log_q_0

    return df


def extract_features_at_date(df_history: pd.DataFrame, asof_date: pd.Timestamp) -> pd.DataFrame:
    """
    Extract 1-row causal feature vector at asof_date, truncating df_history strictly at <= asof_date.
    """
    df_history = df_history.copy()
    df_history["date"] = pd.to_datetime(df_history["date"])
    df_filtered = df_history[df_history["date"] <= asof_date].sort_values("date").reset_index(drop=True)

    if len(df_filtered) < 30:
        raise ValueError(
            f"Insufficient history up to {asof_date.date()} ({len(df_filtered)} days; need >=30)."
        )

    df_feat = build_features_df(df_filtered, include_targets=False)
    row = df_feat[df_feat["date"] == asof_date]
    if row.empty:
        row = df_feat.iloc[[-1]]
    return row[FEATURE_COLUMNS]

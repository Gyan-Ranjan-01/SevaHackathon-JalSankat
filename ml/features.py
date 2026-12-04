"""
Leak-free Feature Engineering for JalSanket.
Strict temporal separation: features for day t depend ONLY on records up to day t.
Future rainfall or discharge are NEVER included in feature computation.
"""

from typing import List, Tuple, Optional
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
    "rain_roll_7",
    "rain_roll_14",
    "sin_doy",
    "cos_doy"
]

EPSILON = 1e-3


def enforce_quantile_order(q10, center, q90):
    """
    Guarantees monotonic non-crossing prediction intervals (p10 <= center <= p90).
    Works identically on scalar floats and NumPy arrays.
    """
    lower = np.minimum(np.minimum(q10, center), q90)
    upper = np.maximum(np.maximum(q10, center), q90)
    if np.ndim(center) == 0:
        return float(lower), float(center), float(upper)
    return lower, center, upper


def build_features_df(df: pd.DataFrame, include_targets: bool = True) -> pd.DataFrame:
    """
    Transforms raw dataframe [date, river_discharge, precipitation_sum] into feature matrix.
    Every feature at index t is computed using data from <= t ONLY.
    """
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)
    
    q = df["river_discharge"]
    p = df["precipitation_sum"]
    
    # 1. Discharge lags (0, 1, 2, 3, 5, 7, 14)
    df["q_lag_0"] = q
    df["q_lag_1"] = q.shift(1)
    df["q_lag_2"] = q.shift(2)
    df["q_lag_3"] = q.shift(3)
    df["q_lag_5"] = q.shift(5)
    df["q_lag_7"] = q.shift(7)
    df["q_lag_14"] = q.shift(14)
    
    # 2. Discharge rolling means (3, 7, 14) - pandas rolling uses current + previous (<= t)
    df["q_roll_3"] = q.rolling(window=3, min_periods=3).mean()
    df["q_roll_7"] = q.rolling(window=7, min_periods=7).mean()
    df["q_roll_14"] = q.rolling(window=14, min_periods=14).mean()
    
    # 3. 1-day and 3-day changes
    df["q_diff_1"] = q.diff(1)
    df["q_diff_3"] = q.diff(3)
    
    # 4. ERA5 rainfall lags (0, 1, 2, 3)
    df["rain_lag_0"] = p
    df["rain_lag_1"] = p.shift(1)
    df["rain_lag_2"] = p.shift(2)
    df["rain_lag_3"] = p.shift(3)
    
    # 5. Rainfall rolling sums (3, 7, 14)
    df["rain_roll_3"] = p.rolling(window=3, min_periods=3).sum()
    df["rain_roll_7"] = p.rolling(window=7, min_periods=7).sum()
    df["rain_roll_14"] = p.rolling(window=14, min_periods=14).sum()
    
    # 6. Sin / Cos day of year
    doy = df["date"].dt.dayofyear
    df["sin_doy"] = np.sin(2.0 * np.pi * doy / 365.25)
    df["cos_doy"] = np.cos(2.0 * np.pi * doy / 365.25)
    
    if include_targets:
        # Targets: log(discharge) at t+1, t+2, t+3
        q_next_1 = q.shift(-1)
        q_next_2 = q.shift(-2)
        q_next_3 = q.shift(-3)
        
        df["target_raw_h1"] = q_next_1
        df["target_raw_h2"] = q_next_2
        df["target_raw_h3"] = q_next_3
        
        df["target_log_h1"] = np.log(np.maximum(q_next_1, 0.0) + EPSILON)
        df["target_log_h2"] = np.log(np.maximum(q_next_2, 0.0) + EPSILON)
        df["target_log_h3"] = np.log(np.maximum(q_next_3, 0.0) + EPSILON)
        
    return df


def extract_features_at_date(df_history: pd.DataFrame, asof_date: pd.Timestamp) -> pd.DataFrame:
    """
    Extracts features for inference at asof_date.
    Filters df_history strictly to date <= asof_date to guarantee zero data leakage.
    Returns a 1-row DataFrame containing FEATURE_COLUMNS.
    """
    df_history = df_history.copy()
    df_history["date"] = pd.to_datetime(df_history["date"])
    past_df = df_history[df_history["date"] <= asof_date].sort_values("date").reset_index(drop=True)
    
    if len(past_df) < 15:
        raise ValueError(f"Need at least 15 historical days up to {asof_date} to build 14-day lag features")
        
    feat_df = build_features_df(past_df, include_targets=False)
    latest_row = feat_df.iloc[[-1]][FEATURE_COLUMNS]
    return latest_row

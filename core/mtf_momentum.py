# ============================================================
# mtf_momentum.py – Tầng 3: Multi-Timeframe Momentum
# ============================================================

import pandas as pd
import numpy as np
from loguru import logger
import pandas_ta as ta

from core.config import (
    EMA_FAST, EMA_MID, EMA_SLOW,
    RSI_PERIOD, RSI_NEUTRAL,
    BB_PERIOD, BB_STD,
    MTF_CONSENSUS_MIN
)


def analyze_mtf(df_1m: pd.DataFrame, df_5m: pd.DataFrame, df_15m: pd.DataFrame) -> dict:
    """
    Phân tích momentum đa khung thời gian.

    Tham số:
        df_1m, df_5m, df_15m: DataFrame với cột ['open','high','low','close','volume']

    Trả về:
        {
            'direction_1m':  str,    # UP / DOWN / NEUTRAL
            'direction_5m':  str,
            'direction_15m': str,
            'consensus':     int,    # 0-3
            'mtf_direction': str,    # hướng cuối
            'score':         float,  # 0-100
            'details':       dict,   # chi tiết từng khung
            'reason':        str
        }
    """
    try:
        result_1m  = _analyze_1m(df_1m)
        result_5m  = _analyze_5m(df_5m)
        result_15m = _analyze_15m(df_15m)

        directions = [result_1m["direction"], result_5m["direction"], result_15m["direction"]]
        up_count   = directions.count("UP")
        down_count = directions.count("DOWN")

        # Xác định hướng đồng thuận
        if up_count >= MTF_CONSENSUS_MIN:
            mtf_dir   = "UP"
            consensus = up_count
        elif down_count >= MTF_CONSENSUS_MIN:
            mtf_dir   = "DOWN"
            consensus = down_count
        else:
            mtf_dir   = "NEUTRAL"
            consensus = 0

        # Tính điểm
        if consensus == 3:
            score = 90
        elif consensus == 2:
            score = 65
        else:
            score = 0  # tầng fail

        label = {3: "3/3 đồng thuận", 2: "2/3 đồng thuận", 0: "Không đồng thuận"}
        reason = f"{label.get(consensus, '?')} {mtf_dir} | 1m={result_1m['direction']} 5m={result_5m['direction']} 15m={result_15m['direction']}"

        logger.debug(f"[MTF] {reason} | Score={score}")

        return {
            "direction_1m":  result_1m["direction"],
            "direction_5m":  result_5m["direction"],
            "direction_15m": result_15m["direction"],
            "consensus":     consensus,
            "mtf_direction": mtf_dir,
            "score":         float(score),
            "details": {
                "1m":  result_1m,
                "5m":  result_5m,
                "15m": result_15m,
            },
            "reason": reason,
        }

    except Exception as e:
        logger.error(f"[MTF] Exception: {e}")
        return _fail_result(str(e))


# ── Phân tích 1m ──────────────────────────────────────────
def _analyze_1m(df: pd.DataFrame) -> dict:
    """1m: slope EMA8, RSI14 vs 50, body/wick ratio."""
    if len(df) < RSI_PERIOD + 5:
        return {"direction": "NEUTRAL", "reason": "Không đủ dữ liệu 1m"}

    ema8       = ta.ema(df['close'], length=EMA_FAST)
    rsi        = ta.rsi(df['close'], length=RSI_PERIOD)
    ema8_now   = float(ema8.iloc[-1])
    ema8_prev  = float(ema8.iloc[-3])
    rsi_now    = float(rsi.iloc[-1])

    # Slope EMA8
    ema_slope_up   = ema8_now > ema8_prev * 1.0002
    ema_slope_down = ema8_now < ema8_prev * 0.9998

    # RSI
    rsi_bull = rsi_now > RSI_NEUTRAL
    rsi_bear = rsi_now < RSI_NEUTRAL

    # Body/wick ratio nến cuối
    last = df.iloc[-1]
    body = abs(float(last['close']) - float(last['open']))
    wick = float(last['high']) - float(last['low'])
    body_ratio = body / wick if wick > 0 else 0

    up_signals   = sum([ema_slope_up,   rsi_bull, body_ratio > 0.5])
    down_signals = sum([ema_slope_down, rsi_bear, body_ratio > 0.5])

    if ema_slope_up and up_signals >= 2:
        direction = "UP"
    elif ema_slope_down and down_signals >= 2:
        direction = "DOWN"
    else:
        direction = "NEUTRAL"

    return {
        "direction":   direction,
        "ema8":        round(ema8_now, 2),
        "rsi":         round(rsi_now, 1),
        "body_ratio":  round(body_ratio, 3),
        "reason":      f"EMA slope={'up' if ema_slope_up else 'down'}, RSI={rsi_now:.0f}, body={body_ratio:.2f}",
    }


# ── Phân tích 5m ──────────────────────────────────────────
def _analyze_5m(df: pd.DataFrame) -> dict:
    """5m: cross EMA8/21, vị trí BB, momentum 5 nến."""
    if len(df) < EMA_MID + 5:
        return {"direction": "NEUTRAL", "reason": "Không đủ dữ liệu 5m"}

    ema8   = ta.ema(df['close'], length=EMA_FAST)
    ema21  = ta.ema(df['close'], length=EMA_MID)
    bb     = ta.bbands(df['close'], length=BB_PERIOD, std=BB_STD)

    e8_now   = float(ema8.iloc[-1])
    e21_now  = float(ema21.iloc[-1])
    close_now = float(df['close'].iloc[-1])

    # EMA8 vs EMA21
    ema_cross_up   = e8_now > e21_now
    ema_cross_down = e8_now < e21_now

    # Vị trí BB
    bb_upper_col = f"BBU_{BB_PERIOD}_{BB_STD}"
    bb_lower_col = f"BBL_{BB_PERIOD}_{BB_STD}"
    above_mid = False
    below_mid = False

    if bb_upper_col in bb.columns:
        bb_mid_col = f"BBM_{BB_PERIOD}_{BB_STD}"
        bb_mid     = float(bb[bb_mid_col].iloc[-1])
        above_mid  = close_now > bb_mid
        below_mid  = close_now < bb_mid

    # Momentum 5 nến: close cuối vs close 5 nến trước
    momentum_up   = float(df['close'].iloc[-1]) > float(df['close'].iloc[-5])
    momentum_down = float(df['close'].iloc[-1]) < float(df['close'].iloc[-5])

    if ema_cross_up and above_mid and momentum_up:
        direction = "UP"
    elif ema_cross_down and below_mid and momentum_down:
        direction = "DOWN"
    elif ema_cross_up and momentum_up:
        direction = "UP"
    elif ema_cross_down and momentum_down:
        direction = "DOWN"
    else:
        direction = "NEUTRAL"

    return {
        "direction":  direction,
        "ema8":       round(e8_now, 2),
        "ema21":      round(e21_now, 2),
        "above_mid":  above_mid,
        "momentum":   "up" if momentum_up else ("down" if momentum_down else "flat"),
        "reason":     f"EMA8{'>' if ema_cross_up else '<'}EMA21, BB={'above' if above_mid else 'below'}, mom={'up' if momentum_up else 'down'}",
    }


# ── Phân tích 15m ─────────────────────────────────────────
def _analyze_15m(df: pd.DataFrame) -> dict:
    """15m: EMA50 trend, swing high/low."""
    if len(df) < EMA_SLOW + 3:
        return {"direction": "NEUTRAL", "reason": "Không đủ dữ liệu 15m"}

    ema50     = ta.ema(df['close'], length=EMA_SLOW)
    e50_now   = float(ema50.iloc[-1])
    close_now = float(df['close'].iloc[-1])

    # Vị trí giá so với EMA50
    above_ema50 = close_now > e50_now
    below_ema50 = close_now < e50_now

    # Swing high/low gần nhất (đơn giản: max/min 10 nến cuối)
    recent       = df.tail(10)
    swing_high   = float(recent['high'].max())
    swing_low    = float(recent['low'].min())
    mid_swing    = (swing_high + swing_low) / 2
    near_high    = close_now > mid_swing
    near_low     = close_now <= mid_swing

    if above_ema50 and near_high:
        direction = "UP"
    elif below_ema50 and near_low:
        direction = "DOWN"
    elif above_ema50:
        direction = "UP"
    elif below_ema50:
        direction = "DOWN"
    else:
        direction = "NEUTRAL"

    return {
        "direction":   direction,
        "ema50":       round(e50_now, 2),
        "above_ema50": above_ema50,
        "swing_high":  round(swing_high, 2),
        "swing_low":   round(swing_low, 2),
        "reason":      f"EMA50={e50_now:.0f}, giá {'trên' if above_ema50 else 'dưới'}, swing_hi={swing_high:.0f}",
    }


def _fail_result(reason: str) -> dict:
    return {
        "direction_1m":  "NEUTRAL",
        "direction_5m":  "NEUTRAL",
        "direction_15m": "NEUTRAL",
        "consensus":     0,
        "mtf_direction": "NEUTRAL",
        "score":         0.0,
        "details":       {},
        "reason":        reason,
    }

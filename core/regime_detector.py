# ============================================================
# regime_detector.py – Tầng 1: Phân loại thị trường
# ============================================================

import pandas as pd
import numpy as np
from loguru import logger
import pandas_ta as ta

from core.config import (
    ADX_PERIOD, ADX_TREND_THRESHOLD,
    BB_PERIOD, BB_STD,
    EMA_FAST, EMA_MID, EMA_SLOW
)

# Các loại regime có thể trả về
REGIME_TRENDING_UP   = "TRENDING_UP"
REGIME_TRENDING_DOWN = "TRENDING_DOWN"
REGIME_RANGING       = "RANGING"
REGIME_TRANSITION    = "TRANSITION"  # bắt buộc SKIP


def detect_regime(df_5m: pd.DataFrame) -> dict:
    """
    Phân loại regime dựa trên DataFrame nến 5m.
    
    Tham số:
        df_5m: DataFrame với các cột ['open','high','low','close','volume']
    
    Trả về:
        {
            'regime': str,        # TRENDING_UP / TRENDING_DOWN / RANGING / TRANSITION
            'adx': float,
            'ema_fast': float,
            'ema_mid': float,
            'bb_width': float,
            'score': float,       # điểm 0-100 cho tầng này
            'reason': str
        }
    """
    try:
        if len(df_5m) < max(ADX_PERIOD, BB_PERIOD, EMA_SLOW) + 5:
            logger.warning("[Regime] Không đủ dữ liệu")
            return _skip_result("Không đủ dữ liệu")

        df = df_5m.copy()

        # ── Tính các chỉ báo ──────────────────────────────
        # ADX(14)
        adx_data = ta.adx(df['high'], df['low'], df['close'], length=ADX_PERIOD)
        adx_col  = f"ADX_{ADX_PERIOD}"
        if adx_col not in adx_data.columns:
            adx_val = 0.0
        else:
            adx_val = float(adx_data[adx_col].iloc[-1])

        # EMA 8, 21, 50
        ema_fast_series = ta.ema(df['close'], length=EMA_FAST)
        ema_mid_series  = ta.ema(df['close'], length=EMA_MID)
        ema_slow_series = ta.ema(df['close'], length=EMA_SLOW)

        ema_fast_val = float(ema_fast_series.iloc[-1])
        ema_mid_val  = float(ema_mid_series.iloc[-1])
        ema_slow_val = float(ema_slow_series.iloc[-1])

        close_now = float(df['close'].iloc[-1])

        # ATR mở rộng (ATR / close)
        atr_series = ta.atr(df['high'], df['low'], df['close'], length=ADX_PERIOD)
        atr_val    = float(atr_series.iloc[-1]) if atr_series is not None else 0.0
        atr_pct    = atr_val / close_now if close_now > 0 else 0.0

        # Bollinger Bands Width
        bb_data  = ta.bbands(df['close'], length=BB_PERIOD, std=BB_STD)
        bb_upper_col = f"BBU_{BB_PERIOD}_{BB_STD}"
        bb_lower_col = f"BBL_{BB_PERIOD}_{BB_STD}"
        bb_mid_col   = f"BBM_{BB_PERIOD}_{BB_STD}"

        if bb_upper_col in bb_data.columns:
            bb_upper = float(bb_data[bb_upper_col].iloc[-1])
            bb_lower = float(bb_data[bb_lower_col].iloc[-1])
            bb_mid   = float(bb_data[bb_mid_col].iloc[-1])
            bb_width = (bb_upper - bb_lower) / bb_mid if bb_mid > 0 else 0.0
        else:
            bb_width = 0.0

        # ── Logic phân loại regime ────────────────────────
        ema_bullish = (ema_fast_val > ema_mid_val > ema_slow_val)
        ema_bearish = (ema_fast_val < ema_mid_val < ema_slow_val)
        is_trending = adx_val >= ADX_TREND_THRESHOLD

        # Phát hiện TRANSITION: EMA chéo nhau gần đây
        prev_ema_fast = float(ema_fast_series.iloc[-3])
        prev_ema_mid  = float(ema_mid_series.iloc[-3])
        just_crossed  = (
            (prev_ema_fast <= prev_ema_mid and ema_fast_val > ema_mid_val) or
            (prev_ema_fast >= prev_ema_mid and ema_fast_val < ema_mid_val)
        )

        if just_crossed:
            regime = REGIME_TRANSITION
            score  = 0
            reason = f"EMA vừa cắt nhau (ADX={adx_val:.1f}) → SKIP"

        elif is_trending and ema_bullish:
            regime = REGIME_TRENDING_UP
            score  = _trend_score(adx_val, atr_pct, bb_width, "UP")
            reason = f"ADX={adx_val:.1f} + EMA stack tăng"

        elif is_trending and ema_bearish:
            regime = REGIME_TRENDING_DOWN
            score  = _trend_score(adx_val, atr_pct, bb_width, "DOWN")
            reason = f"ADX={adx_val:.1f} + EMA stack giảm"

        elif not is_trending and bb_width < 0.02:
            # BB hẹp + ADX thấp → sideway rõ
            regime = REGIME_RANGING
            score  = 70
            reason = f"ADX={adx_val:.1f} + BB narrow={bb_width:.3f}"

        elif not is_trending:
            regime = REGIME_RANGING
            score  = 60
            reason = f"ADX={adx_val:.1f} thấp → RANGING"

        else:
            # ADX cao nhưng EMA không xếp gọn → TRANSITION
            regime = REGIME_TRANSITION
            score  = 0
            reason = f"ADX={adx_val:.1f} nhưng EMA không xếp gọn"

        logger.debug(
            f"[Regime] {regime} | ADX={adx_val:.1f} | "
            f"EMA={ema_fast_val:.0f}/{ema_mid_val:.0f}/{ema_slow_val:.0f} | "
            f"BB_W={bb_width:.3f} | Score={score}"
        )

        return {
            "regime":   regime,
            "adx":      round(adx_val, 2),
            "ema_fast": round(ema_fast_val, 2),
            "ema_mid":  round(ema_mid_val, 2),
            "ema_slow": round(ema_slow_val, 2),
            "bb_width": round(bb_width, 4),
            "atr_pct":  round(atr_pct, 5),
            "score":    score,
            "reason":   reason,
        }

    except Exception as e:
        logger.error(f"[Regime] Exception: {e}")
        return _skip_result(str(e))


def _trend_score(adx: float, atr_pct: float, bb_width: float, direction: str) -> float:
    """Tính điểm cho regime trending."""
    score = 50.0

    # ADX càng cao điểm càng cao
    if adx >= 40:
        score += 30
    elif adx >= 30:
        score += 20
    elif adx >= 22:
        score += 10

    # ATR vừa phải (không quá volatile, không quá flat)
    if 0.001 <= atr_pct <= 0.003:
        score += 15
    elif 0.0005 <= atr_pct < 0.001:
        score += 5

    # BB width vừa phải
    if 0.015 <= bb_width <= 0.04:
        score += 5

    return min(score, 100.0)


def _skip_result(reason: str) -> dict:
    return {
        "regime":   REGIME_TRANSITION,
        "adx":      0.0,
        "ema_fast": 0.0,
        "ema_mid":  0.0,
        "ema_slow": 0.0,
        "bb_width": 0.0,
        "atr_pct":  0.0,
        "score":    0,
        "reason":   reason,
    }

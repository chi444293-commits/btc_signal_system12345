# ============================================================
# volatility_filter.py – Tầng 5: Lọc volatility & Key Level
# ============================================================

import pandas as pd
import numpy as np
from loguru import logger
import pandas_ta as ta

from core.config import (
    ATR_PERIOD, ATR_MIN_PCT, ATR_MAX_PCT,
    VOLUME_RATIO_MIN, VOLUME_AVG_PERIOD,
    FIB_LEVEL, BB_PERIOD, BB_STD
)


def analyze_volatility(
    df_5m: pd.DataFrame,
    df_15m: pd.DataFrame,
    regime: str
) -> dict:
    """
    Lọc volatility, volume và kiểm tra key level (S/R, Fibonacci).

    Tham số:
        df_5m:   DataFrame nến 5m
        df_15m:  DataFrame nến 15m
        regime:  str – 'TRENDING_UP' / 'TRENDING_DOWN' / 'RANGING' / 'TRANSITION'

    Trả về:
        {
            'atr_pct':      float,
            'atr_ok':       bool,
            'volume_ratio': float,
            'volume_ok':    bool,
            'near_key_level': bool,
            'fib_level':    float | None,
            'bb_extreme':   bool,
            'score':        float,
            'reason':       str
        }
    """
    try:
        if len(df_5m) < max(ATR_PERIOD, VOLUME_AVG_PERIOD) + 3:
            return _fail_result("Không đủ dữ liệu 5m")

        close_now = float(df_5m['close'].iloc[-1])

        # ── ATR(14) ───────────────────────────────────────
        atr_series = ta.atr(df_5m['high'], df_5m['low'], df_5m['close'], length=ATR_PERIOD)
        atr_val    = float(atr_series.iloc[-1]) if atr_series is not None else 0.0
        atr_pct    = atr_val / close_now if close_now > 0 else 0.0

        atr_ok = ATR_MIN_PCT <= atr_pct <= ATR_MAX_PCT

        # ── Volume ratio ──────────────────────────────────
        vol_now  = float(df_5m['volume'].iloc[-1])
        vol_avg  = float(df_5m['volume'].tail(VOLUME_AVG_PERIOD).mean())
        vol_ratio = vol_now / vol_avg if vol_avg > 0 else 0.0
        volume_ok = vol_ratio >= VOLUME_RATIO_MIN

        # ── Kiểm tra Key Level ────────────────────────────
        near_key_level, fib_level = _check_key_level(df_5m, df_15m, close_now)

        # ── Kiểm tra BB extreme ───────────────────────────
        bb_extreme = _check_bb_extreme(df_5m, close_now)

        # ── Logic theo regime ─────────────────────────────
        if regime == "RANGING":
            # RANGING: bắt buộc phải chạm S/R rõ ràng
            if not near_key_level:
                reason = f"RANGING nhưng không ở Key Level (ATR={atr_pct*100:.3f}%)"
                logger.debug(f"[Volatility] SKIP: {reason}")
                return _fail_result(reason)

        elif regime in ("TRENDING_UP", "TRENDING_DOWN"):
            # TRENDING: không được ở vùng BB extreme (overextended)
            if bb_extreme:
                reason = "TRENDING nhưng giá ở BB extreme → không vào thêm"
                logger.debug(f"[Volatility] SKIP: {reason}")
                return _fail_result(reason)

        # ── Lọc ATR ───────────────────────────────────────
        if not atr_ok:
            reason = f"ATR={atr_pct*100:.3f}% ngoài khoảng [{ATR_MIN_PCT*100:.2f}%–{ATR_MAX_PCT*100:.2f}%]"
            logger.debug(f"[Volatility] SKIP: {reason}")
            return {
                "atr_pct":        round(atr_pct, 5),
                "atr_ok":         False,
                "volume_ratio":   round(vol_ratio, 3),
                "volume_ok":      volume_ok,
                "near_key_level": near_key_level,
                "fib_level":      fib_level,
                "bb_extreme":     bb_extreme,
                "score":          0,
                "reason":         reason,
            }

        # ── Tính điểm ─────────────────────────────────────
        score = _calc_score(atr_pct, volume_ok, near_key_level, bb_extreme)

        reason = (
            f"ATR={atr_pct*100:.3f}% OK, "
            f"Vol={vol_ratio:.2f}x {'✓' if volume_ok else '✗'}, "
            f"KeyLevel={'có' if near_key_level else 'không'}"
            + (f", Fib={fib_level:.1f}%" if fib_level else "")
        )

        logger.debug(f"[Volatility] {reason} | Score={score}")

        return {
            "atr_pct":        round(atr_pct, 5),
            "atr_ok":         atr_ok,
            "volume_ratio":   round(vol_ratio, 3),
            "volume_ok":      volume_ok,
            "near_key_level": near_key_level,
            "fib_level":      fib_level,
            "bb_extreme":     bb_extreme,
            "score":          score,
            "reason":         reason,
        }

    except Exception as e:
        logger.error(f"[Volatility] Exception: {e}")
        return _fail_result(str(e))


def _check_key_level(df_5m: pd.DataFrame, df_15m: pd.DataFrame, close_now: float) -> tuple:
    """
    Kiểm tra giá có gần S/R hoặc Fibonacci 61.8% không.
    Trả về: (near_key_level: bool, fib_pct: float|None)
    """
    try:
        # S/R đơn giản từ H1 (xấp xỉ 12 nến 5m = 60 phút)
        h1_data = df_5m.tail(12)
        h1_high = float(h1_data['high'].max())
        h1_low  = float(h1_data['low'].min())

        # Ngưỡng gần S/R: trong 0.1% của giá
        tolerance = close_now * 0.001

        near_sr = (
            abs(close_now - h1_high) <= tolerance or
            abs(close_now - h1_low)  <= tolerance
        )

        # Fibonacci 61.8% của swing 15m gần nhất
        fib_level_price = None
        fib_pct_label   = None
        near_fib        = False

        if len(df_15m) >= 10:
            swing_15m  = df_15m.tail(10)
            swing_high = float(swing_15m['high'].max())
            swing_low  = float(swing_15m['low'].min())
            fib_618    = swing_high - (swing_high - swing_low) * FIB_LEVEL
            fib_382    = swing_high - (swing_high - swing_low) * 0.382

            fib_tol = close_now * 0.002  # trong 0.2%
            if abs(close_now - fib_618) <= fib_tol:
                near_fib       = True
                fib_level_price = round(FIB_LEVEL * 100, 1)
            elif abs(close_now - fib_382) <= fib_tol:
                near_fib       = True
                fib_level_price = round(38.2, 1)

        near_key_level = near_sr or near_fib
        return near_key_level, fib_level_price

    except Exception as e:
        logger.warning(f"[Volatility] _check_key_level error: {e}")
        return False, None


def _check_bb_extreme(df_5m: pd.DataFrame, close_now: float) -> bool:
    """Kiểm tra giá có đang ở BB extreme (>95% band) không."""
    try:
        bb = ta.bbands(df_5m['close'], length=BB_PERIOD, std=BB_STD)
        bb_upper_col = f"BBU_{BB_PERIOD}_{BB_STD}"
        bb_lower_col = f"BBL_{BB_PERIOD}_{BB_STD}"

        if bb_upper_col not in bb.columns:
            return False

        bb_upper = float(bb[bb_upper_col].iloc[-1])
        bb_lower = float(bb[bb_lower_col].iloc[-1])
        bb_range = bb_upper - bb_lower

        if bb_range == 0:
            return False

        pos = (close_now - bb_lower) / bb_range  # 0.0 – 1.0
        return pos >= 0.92 or pos <= 0.08

    except Exception:
        return False


def _calc_score(atr_pct: float, volume_ok: bool, near_key_level: bool, bb_extreme: bool) -> float:
    score = 50.0

    # ATR tốt (vừa phải)
    if 0.001 <= atr_pct <= 0.002:
        score += 25
    elif ATR_MIN_PCT <= atr_pct <= ATR_MAX_PCT:
        score += 15

    # Volume
    if volume_ok:
        score += 20

    # Key level
    if near_key_level:
        score += 10

    # BB extreme phạt
    if bb_extreme:
        score -= 20

    return max(0.0, min(100.0, score))


def _fail_result(reason: str) -> dict:
    return {
        "atr_pct":        0.0,
        "atr_ok":         False,
        "volume_ratio":   0.0,
        "volume_ok":      False,
        "near_key_level": False,
        "fib_level":      None,
        "bb_extreme":     False,
        "score":          0,
        "reason":         reason,
    }

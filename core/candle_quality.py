# ============================================================
# candle_quality.py – Tầng 4: Chất lượng nến & cấu trúc giá
# ============================================================

import pandas as pd
import numpy as np
from loguru import logger

from core.config import (
    BODY_RATIO_MIN, BODY_RATIO_DOJI,
    CONSECUTIVE_SAME
)

# Biến trạng thái toàn cục để theo dõi lệnh liên tiếp
# (trong live bot, trạng thái này được truyền vào; trong backtest tự reset)
_consecutive_state = {"direction": None, "count": 0}


def analyze_candle(df_5m: pd.DataFrame, last_signals: list | None = None) -> dict:
    """
    Phân tích chất lượng nến cuối và cấu trúc HH/HL.

    Tham số:
        df_5m: DataFrame nến 5m
        last_signals: list các tín hiệu gần nhất ['UP','UP','DOWN',...] (mới nhất ở cuối)

    Trả về:
        {
            'body_ratio':  float,
            'candle_type': str,    # 'STRONG' / 'NORMAL' / 'DOJI'
            'structure':   str,    # 'HH_HL' / 'LL_LH' / 'MIXED'
            'consecutive_filter': bool,  # True = bị lọc vì quá nhiều lệnh liên tiếp
            'direction':   str,    # UP / DOWN / NEUTRAL
            'score':       float,
            'reason':      str
        }
    """
    try:
        if len(df_5m) < 5:
            return _fail_result("Không đủ dữ liệu")

        last = df_5m.iloc[-1]
        prev = df_5m.iloc[-2]

        # ── Tính body ratio ───────────────────────────────
        open_  = float(last['open'])
        close_ = float(last['close'])
        high_  = float(last['high'])
        low_   = float(last['low'])

        body  = abs(close_ - open_)
        total = high_ - low_
        body_ratio = body / total if total > 0 else 0.0

        # ── Phân loại nến ─────────────────────────────────
        if body_ratio < BODY_RATIO_DOJI:
            candle_type = "DOJI"
            logger.debug(f"[Candle] DOJI (body_ratio={body_ratio:.3f}) → SKIP")
            return {
                "body_ratio":          round(body_ratio, 3),
                "candle_type":         "DOJI",
                "structure":           "MIXED",
                "consecutive_filter":  False,
                "direction":           "NEUTRAL",
                "score":               0,
                "reason":              f"DOJI body_ratio={body_ratio:.3f} < {BODY_RATIO_DOJI}",
            }

        if body_ratio >= BODY_RATIO_MIN:
            candle_type = "STRONG"
        else:
            candle_type = "NORMAL"

        # ── Xác định hướng nến ────────────────────────────
        candle_dir = "UP" if close_ > open_ else "DOWN"

        # ── Phân tích cấu trúc HH/HL ──────────────────────
        structure = _detect_structure(df_5m)

        # ── Bộ lọc liên tiếp ──────────────────────────────
        consecutive_filter = False
        if last_signals and len(last_signals) >= CONSECUTIVE_SAME:
            recent = [s for s in last_signals if s in ("UP", "DOWN")][-CONSECUTIVE_SAME:]
            if len(recent) == CONSECUTIVE_SAME and all(s == candle_dir for s in recent):
                consecutive_filter = True
                logger.debug(f"[Candle] Filter: {CONSECUTIVE_SAME} lệnh {candle_dir} liên tiếp không có pullback → SKIP")

        if consecutive_filter:
            return {
                "body_ratio":          round(body_ratio, 3),
                "candle_type":         candle_type,
                "structure":           structure,
                "consecutive_filter":  True,
                "direction":           "NEUTRAL",
                "score":               0,
                "reason":              f"{CONSECUTIVE_SAME} lệnh {candle_dir} liên tiếp → filter",
            }

        # ── Tính điểm ─────────────────────────────────────
        score = _calc_score(body_ratio, candle_type, structure, candle_dir)

        # ── Kiểm tra cấu trúc hỗ trợ hướng ───────────────
        structure_ok = (
            (candle_dir == "UP"   and structure == "HH_HL") or
            (candle_dir == "DOWN" and structure == "LL_LH") or
            structure == "MIXED"  # cho qua nhưng giảm điểm
        )

        if not structure_ok:
            score = max(0.0, score - 20)

        reason = (
            f"body={body_ratio:.2f} ({candle_type}), "
            f"dir={candle_dir}, structure={structure}"
        )

        logger.debug(f"[Candle] {candle_dir} | {reason} | Score={score}")

        return {
            "body_ratio":          round(body_ratio, 3),
            "candle_type":         candle_type,
            "structure":           structure,
            "consecutive_filter":  False,
            "direction":           candle_dir,
            "score":               score,
            "reason":              reason,
        }

    except Exception as e:
        logger.error(f"[Candle] Exception: {e}")
        return _fail_result(str(e))


def _detect_structure(df: pd.DataFrame) -> str:
    """
    Phát hiện cấu trúc giá: HH/HL (tăng) hay LL/LH (giảm).
    Dùng 5 nến cuối.
    """
    if len(df) < 5:
        return "MIXED"

    recent = df.tail(5)
    highs  = recent['high'].tolist()
    lows   = recent['low'].tolist()

    # HH/HL: high sau > high trước, low sau > low trước
    hh_count = sum(1 for i in range(1, len(highs)) if highs[i] > highs[i-1])
    hl_count = sum(1 for i in range(1, len(lows))  if lows[i]  > lows[i-1])

    # LL/LH: ngược lại
    ll_count = sum(1 for i in range(1, len(highs)) if highs[i] < highs[i-1])
    lh_count = sum(1 for i in range(1, len(lows))  if lows[i]  < lows[i-1])

    if hh_count >= 3 and hl_count >= 3:
        return "HH_HL"
    elif ll_count >= 3 and lh_count >= 3:
        return "LL_LH"
    else:
        return "MIXED"


def _calc_score(body_ratio: float, candle_type: str, structure: str, direction: str) -> float:
    score = 50.0

    # Body ratio
    if candle_type == "STRONG":
        score += 30
    elif candle_type == "NORMAL":
        score += 10

    # Cấu trúc
    if structure in ("HH_HL", "LL_LH"):
        score += 20

    return min(100.0, max(0.0, score))


def _fail_result(reason: str) -> dict:
    return {
        "body_ratio":          0.0,
        "candle_type":         "UNKNOWN",
        "structure":           "MIXED",
        "consecutive_filter":  False,
        "direction":           "NEUTRAL",
        "score":               0,
        "reason":              reason,
    }

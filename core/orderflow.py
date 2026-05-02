# ============================================================
# orderflow.py – Tầng 2: Phân tích Order Flow & OBI
# ============================================================

import json
import os
import pandas as pd
import numpy as np
from loguru import logger

from core.config import (
    OBI_MIN_THRESHOLD, ORDERBOOK_DEPTH,
    CVD_LOOKBACK, SMART_MONEY_VOL_PCT,
    SHARED_DATA_DIR
)


def analyze_orderflow(df_5m: pd.DataFrame, orderbook: dict | None = None) -> dict:
    """
    Phân tích order flow từ order book và CVD nến.

    Tham số:
        df_5m: DataFrame nến 5m (cần cột volume, close)
        orderbook: dict {'bids': [[price, qty],...], 'asks': [[price, qty],...]}
                   Nếu None → đọc từ shared_data/orderbook.json

    Trả về:
        {
            'obi': float,             # Order Book Imbalance [-1, +1]
            'obi_label': str,         # 'mạnh' / 'yếu' / 'trung tính'
            'cvd_trend': str,         # 'UP' / 'DOWN' / 'NEUTRAL'
            'cvd_divergence': bool,   # phân kỳ CVD vs giá
            'smart_money': bool,      # lệnh lớn >20%
            'direction': str,         # 'UP' / 'DOWN' / 'NEUTRAL'
            'score': float,           # 0-100
            'reason': str
        }
    """
    try:
        # ── Load order book ───────────────────────────────
        if orderbook is None:
            ob_path = os.path.join(SHARED_DATA_DIR, "orderbook.json")
            if os.path.exists(ob_path):
                with open(ob_path, "r") as f:
                    orderbook = json.load(f)
            else:
                logger.warning("[OrderFlow] Không tìm thấy orderbook.json")
                return _neutral_result("Không có order book")

        # ── Tính OBI ──────────────────────────────────────
        bids = orderbook.get("bids", [])[:ORDERBOOK_DEPTH]
        asks = orderbook.get("asks", [])[:ORDERBOOK_DEPTH]

        bid_vol = sum(float(b[1]) for b in bids)
        ask_vol = sum(float(a[1]) for a in asks)
        total_ob = bid_vol + ask_vol

        if total_ob == 0:
            return _neutral_result("Order book rỗng")

        obi = (bid_vol - ask_vol) / total_ob  # [-1, +1]

        # ── Tính CVD (Cumulative Volume Delta) ────────────
        # CVD đơn giản: dùng close so với open để ước tính buy/sell
        df = df_5m.copy().tail(CVD_LOOKBACK + 2)
        df["delta"] = df.apply(
            lambda r: r["volume"] if r["close"] >= r["open"] else -r["volume"],
            axis=1
        )
        cvd_series = df["delta"].cumsum()
        cvd_now    = float(cvd_series.iloc[-1])
        cvd_prev   = float(cvd_series.iloc[-2]) if len(cvd_series) >= 2 else 0.0

        # Xu hướng CVD
        if cvd_now > cvd_prev * 1.05:
            cvd_trend = "UP"
        elif cvd_now < cvd_prev * 0.95:
            cvd_trend = "DOWN"
        else:
            cvd_trend = "NEUTRAL"

        # ── Phát hiện phân kỳ CVD vs giá ─────────────────
        price_change = float(df["close"].iloc[-1]) - float(df["close"].iloc[-CVD_LOOKBACK])
        cvd_change   = cvd_now - float(cvd_series.iloc[-CVD_LOOKBACK] if len(cvd_series) > CVD_LOOKBACK else cvd_series.iloc[0])
        cvd_divergence = (price_change > 0 and cvd_change < 0) or (price_change < 0 and cvd_change > 0)

        # ── Phát hiện lệnh lớn (Smart Money) ─────────────
        recent_vol   = df["volume"].tail(5)
        avg_vol      = float(recent_vol.mean())
        last_vol     = float(df["volume"].iloc[-1])
        smart_money  = (avg_vol > 0) and (last_vol > avg_vol * (1 + SMART_MONEY_VOL_PCT / SMART_MONEY_VOL_PCT))
        # Cách chính xác hơn: xem nến đơn lẻ chiếm >20% tổng 5 nến
        total_5_vol  = float(recent_vol.sum())
        smart_money  = (total_5_vol > 0) and (last_vol / total_5_vol > SMART_MONEY_VOL_PCT)

        if smart_money:
            logger.warning(f"[OrderFlow] ⚠ Smart Money phát hiện! Vol nến cuối chiếm {last_vol/total_5_vol*100:.1f}%")

        # ── Lọc |OBI| < 0.15 ─────────────────────────────
        if abs(obi) < OBI_MIN_THRESHOLD:
            logger.debug(f"[OrderFlow] OBI={obi:.3f} < {OBI_MIN_THRESHOLD} → NEUTRAL")
            return {
                "obi": round(obi, 4),
                "obi_label": "trung tính",
                "cvd_trend": cvd_trend,
                "cvd_divergence": cvd_divergence,
                "smart_money": smart_money,
                "direction": "NEUTRAL",
                "score": 20,
                "reason": f"OBI={obi:.3f} quá thấp",
            }

        # ── Xác định hướng và điểm ────────────────────────
        if obi >= OBI_MIN_THRESHOLD:
            raw_dir = "UP"
        else:
            raw_dir = "DOWN"

        # Nếu CVD phân kỳ với OBI → giảm điểm
        cvd_agrees = (cvd_trend == "UP" and raw_dir == "UP") or \
                     (cvd_trend == "DOWN" and raw_dir == "DOWN")

        score = _calc_score(obi, cvd_agrees, cvd_divergence, smart_money)

        # Nhãn OBI
        if abs(obi) >= 0.40:
            obi_label = "rất mạnh"
        elif abs(obi) >= 0.25:
            obi_label = "mạnh"
        else:
            obi_label = "yếu"

        reason = (
            f"OBI={obi:+.3f} ({obi_label}), CVD={cvd_trend}"
            + (", ⚠ phân kỳ" if cvd_divergence else "")
            + (", ⚡ smart money" if smart_money else "")
        )

        logger.debug(f"[OrderFlow] {raw_dir} | {reason} | Score={score}")

        return {
            "obi": round(obi, 4),
            "obi_label": obi_label,
            "cvd_trend": cvd_trend,
            "cvd_divergence": cvd_divergence,
            "smart_money": smart_money,
            "direction": raw_dir,
            "score": score,
            "reason": reason,
        }

    except Exception as e:
        logger.error(f"[OrderFlow] Exception: {e}")
        return _neutral_result(str(e))


def _calc_score(obi: float, cvd_agrees: bool, divergence: bool, smart_money: bool) -> float:
    """Tính điểm cho tầng order flow."""
    score = 50.0

    # OBI strength
    abs_obi = abs(obi)
    if abs_obi >= 0.40:
        score += 30
    elif abs_obi >= 0.25:
        score += 20
    elif abs_obi >= 0.15:
        score += 10

    # CVD đồng thuận
    if cvd_agrees:
        score += 15
    else:
        score -= 10

    # Phân kỳ → cảnh báo, trừ điểm
    if divergence:
        score -= 20

    # Smart money (2 chiều: tốt nếu cùng chiều, xấu nếu ngược)
    if smart_money:
        score += 5  # giả sử smart money đẩy đúng chiều OBI

    return max(0.0, min(100.0, score))


def _neutral_result(reason: str) -> dict:
    return {
        "obi": 0.0,
        "obi_label": "trung tính",
        "cvd_trend": "NEUTRAL",
        "cvd_divergence": False,
        "smart_money": False,
        "direction": "NEUTRAL",
        "score": 0,
        "reason": reason,
    }

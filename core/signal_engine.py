# ============================================================
# signal_engine.py – ARCS v2: Điều phối 5 tầng phân tích
# ============================================================

import os
import time
import csv
from datetime import datetime, timezone, timedelta
from loguru import logger

import pandas as pd

from core.config import CORE_LOGS_DIR, ICT_OFFSET_HOURS
from core.regime_detector    import detect_regime, REGIME_TRANSITION
from core.orderflow          import analyze_orderflow
from core.mtf_momentum       import analyze_mtf
from core.candle_quality     import analyze_candle
from core.volatility_filter  import analyze_volatility
from core.confidence_scorer  import calculate_confidence

# Tạo thư mục log nếu chưa có
os.makedirs(CORE_LOGS_DIR, exist_ok=True)

# ── Cấu hình Loguru ──────────────────────────────────────
DEBUG_LOG_PATH    = os.path.join(CORE_LOGS_DIR, "layer_debug.log")
DECISION_CSV_PATH = os.path.join(CORE_LOGS_DIR, "engine_decisions.csv")

logger.add(DEBUG_LOG_PATH, rotation="10 MB", retention="14 days",
           level="DEBUG", format="{time:YYYY-MM-DD HH:mm:ss} | {level} | {message}")

# Header CSV nếu chưa có
_CSV_HEADER = [
    "timestamp_utc", "timestamp_ict", "source",
    "signal", "direction", "confidence", "up_pct", "down_pct",
    "regime", "obi", "mtf_align", "body_ratio", "atr_pct",
    "processing_time_s", "layer_failed"
]

if not os.path.exists(DECISION_CSV_PATH):
    with open(DECISION_CSV_PATH, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow(_CSV_HEADER)


def run(
    df_1m: pd.DataFrame,
    df_5m: pd.DataFrame,
    df_15m: pd.DataFrame,
    orderbook: dict | None = None,
    last_signals: list | None = None,
    source: str = "live"
) -> dict:
    """
    Chạy toàn bộ engine ARCS v2 (5 tầng).

    Tham số:
        df_1m, df_5m, df_15m: DataFrame nến tương ứng
        orderbook:   dict bid/ask hoặc None (đọc từ file)
        last_signals: list tín hiệu gần nhất cho bộ lọc liên tiếp
        source:      'live' hoặc 'backtest'

    Trả về dict kết quả đầy đủ với signal, confidence, chi tiết từng tầng.
    """
    t_start = time.time()
    now_utc = datetime.now(timezone.utc)
    now_ict = now_utc + timedelta(hours=ICT_OFFSET_HOURS)

    logger.debug("=" * 60)
    logger.debug(f"[Engine] Bắt đầu ARCS v2 | {now_ict.strftime('%H:%M:%S')} ICT | source={source}")

    layer_failed = []
    layer_scores = {}

    # ═══════════════════════════════════════════════════════
    # TẦNG 1 – Regime Detector
    # ═══════════════════════════════════════════════════════
    t1 = detect_regime(df_5m)
    layer_scores["regime"] = t1["score"]
    regime = t1["regime"]

    logger.debug(f"[T1-Regime] {regime} | {t1['reason']} | Score={t1['score']}")

    if regime == REGIME_TRANSITION:
        layer_failed.append("regime")
        return _build_skip(
            "TRANSITION regime – bắt buộc SKIP",
            now_utc, now_ict, source, t1, {}, {}, {}, {}, layer_failed, t_start
        )

    # ═══════════════════════════════════════════════════════
    # TẦNG 2 – Order Flow
    # ═══════════════════════════════════════════════════════
    t2 = analyze_orderflow(df_5m, orderbook)
    layer_scores["orderflow"] = t2["score"]

    logger.debug(f"[T2-OrderFlow] {t2['direction']} | {t2['reason']} | Score={t2['score']}")

    if t2["direction"] == "NEUTRAL" and t2["score"] == 0:
        layer_failed.append("orderflow")
        return _build_skip(
            t2["reason"],
            now_utc, now_ict, source, t1, t2, {}, {}, {}, layer_failed, t_start
        )

    # ═══════════════════════════════════════════════════════
    # TẦNG 3 – MTF Momentum
    # ═══════════════════════════════════════════════════════
    t3 = analyze_mtf(df_1m, df_5m, df_15m)
    layer_scores["mtf"] = t3["score"]

    logger.debug(f"[T3-MTF] {t3['mtf_direction']} | {t3['reason']} | Score={t3['score']}")

    if t3["score"] == 0:
        layer_failed.append("mtf")
        return _build_skip(
            t3["reason"],
            now_utc, now_ict, source, t1, t2, t3, {}, {}, layer_failed, t_start
        )

    # ═══════════════════════════════════════════════════════
    # TẦNG 4 – Candle Quality
    # ═══════════════════════════════════════════════════════
    t4 = analyze_candle(df_5m, last_signals)
    layer_scores["candle"] = t4["score"]

    logger.debug(f"[T4-Candle] {t4['direction']} | {t4['reason']} | Score={t4['score']}")

    if t4["score"] == 0:
        layer_failed.append("candle")
        return _build_skip(
            t4["reason"],
            now_utc, now_ict, source, t1, t2, t3, t4, {}, layer_failed, t_start
        )

    # ═══════════════════════════════════════════════════════
    # TẦNG 5 – Volatility Filter
    # ═══════════════════════════════════════════════════════
    t5 = analyze_volatility(df_5m, df_15m, regime)
    layer_scores["volatility"] = t5["score"]

    logger.debug(f"[T5-Volatility] {t5['reason']} | Score={t5['score']}")

    if t5["score"] == 0:
        layer_failed.append("volatility")
        return _build_skip(
            t5["reason"],
            now_utc, now_ict, source, t1, t2, t3, t4, t5, layer_failed, t_start
        )

    # ═══════════════════════════════════════════════════════
    # Xác định hướng đồng thuận (majority vote giữa các tầng)
    # ═══════════════════════════════════════════════════════
    direction_votes = [
        t2["direction"],      # orderflow
        t3["mtf_direction"],  # mtf
        t4["direction"],      # candle
    ]
    up_count   = direction_votes.count("UP")
    down_count = direction_votes.count("DOWN")

    if up_count > down_count:
        final_direction = "UP"
    elif down_count > up_count:
        final_direction = "DOWN"
    else:
        final_direction = "NEUTRAL"

    # ═══════════════════════════════════════════════════════
    # Confidence Scorer
    # ═══════════════════════════════════════════════════════
    result = calculate_confidence(layer_scores, final_direction)

    processing_time = round(time.time() - t_start, 3)
    logger.debug(f"[Engine] Kết quả: {result['signal']} | confidence={result['confidence']}% | {processing_time}s")

    # ── Ghi CSV ───────────────────────────────────────────
    _write_csv(
        now_utc, now_ict, source,
        result["signal"], final_direction,
        result["confidence"], result["up_pct"], result["down_pct"],
        regime, t2["obi"], t3["consensus"],
        t4["body_ratio"], t5["atr_pct"],
        processing_time, ",".join(layer_failed)
    )

    return {
        "signal":          result["signal"],
        "direction":       final_direction,
        "confidence":      result["confidence"],
        "up_pct":          result["up_pct"],
        "down_pct":        result["down_pct"],
        "session":         result["session"],
        "threshold":       result["threshold"],
        "regime":          regime,
        "obi":             t2["obi"],
        "obi_label":       t2["obi_label"],
        "mtf_align":       f"{t3['consensus']}/3",
        "mtf_direction":   t3["mtf_direction"],
        "body_ratio":      t4["body_ratio"],
        "candle_type":     t4["candle_type"],
        "atr_pct":         t5["atr_pct"],
        "volume_ratio":    t5["volume_ratio"],
        "near_key_level":  t5["near_key_level"],
        "processing_time": processing_time,
        "layer_failed":    layer_failed,
        "layer_scores":    layer_scores,
        "timestamp_utc":   now_utc.isoformat(),
        "timestamp_ict":   now_ict.isoformat(),
    }


# ── Helper: build SKIP result ─────────────────────────────
def _build_skip(reason, now_utc, now_ict, source, t1, t2, t3, t4, t5, failed, t_start):
    processing_time = round(time.time() - t_start, 3)

    obi         = t2.get("obi", 0.0)        if t2 else 0.0
    obi_label   = t2.get("obi_label", "?")  if t2 else "?"
    consensus   = t3.get("consensus", 0)    if t3 else 0
    body_ratio  = t4.get("body_ratio", 0.0) if t4 else 0.0
    candle_type = t4.get("candle_type", "?") if t4 else "?"
    atr_pct     = t5.get("atr_pct", 0.0)   if t5 else 0.0
    vol_ratio   = t5.get("volume_ratio", 0.0) if t5 else 0.0
    regime      = t1.get("regime", "?")     if t1 else "?"

    _write_csv(
        now_utc, now_ict, source,
        "SKIP /X", "NONE", 0, 0, 0,
        regime, obi, consensus,
        body_ratio, atr_pct,
        processing_time, ",".join(failed)
    )

    return {
        "signal":          "SKIP /X",
        "direction":       "NONE",
        "confidence":      0.0,
        "up_pct":          0.0,
        "down_pct":        0.0,
        "session":         "UNKNOWN",
        "threshold":       0,
        "regime":          regime,
        "obi":             obi,
        "obi_label":       obi_label,
        "mtf_align":       f"{consensus}/3",
        "mtf_direction":   "NEUTRAL",
        "body_ratio":      body_ratio,
        "candle_type":     candle_type,
        "atr_pct":         atr_pct,
        "volume_ratio":    vol_ratio,
        "near_key_level":  False,
        "processing_time": processing_time,
        "layer_failed":    failed,
        "layer_scores":    {},
        "timestamp_utc":   now_utc.isoformat(),
        "timestamp_ict":   now_ict.isoformat(),
        "skip_reason":     reason,
    }


# ── Helper: ghi CSV ───────────────────────────────────────
def _write_csv(now_utc, now_ict, source, signal, direction,
               confidence, up_pct, down_pct,
               regime, obi, mtf_align,
               body_ratio, atr_pct,
               processing_time, layer_failed_str):
    try:
        with open(DECISION_CSV_PATH, "a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow([
                now_utc.strftime("%Y-%m-%d %H:%M:%S"),
                now_ict.strftime("%Y-%m-%d %H:%M:%S"),
                source, signal, direction,
                confidence, up_pct, down_pct,
                regime, obi, mtf_align,
                body_ratio, atr_pct,
                processing_time, layer_failed_str
            ])
    except Exception as e:
        logger.error(f"[Engine] Lỗi ghi CSV: {e}")

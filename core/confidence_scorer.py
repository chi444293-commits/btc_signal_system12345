# ============================================================
# confidence_scorer.py – Tổng hợp điểm & kiểm tra ngưỡng phiên
# ============================================================

from datetime import datetime, timezone, timedelta
from loguru import logger

from core.config import (
    LAYER_WEIGHTS, SESSIONS,
    ACTIVE_SESSIONS, OVERLAP_PENALTY,
    DEFAULT_THRESHOLD, ICT_OFFSET_HOURS
)


def calculate_confidence(layer_scores: dict, direction: str) -> dict:
    """
    Tổng hợp điểm từ 5 tầng và xác định tín hiệu cuối.

    Tham số:
        layer_scores: {
            'regime':     float,
            'orderflow':  float,
            'mtf':        float,
            'candle':     float,
            'volatility': float
        }
        direction: 'UP' / 'DOWN' / 'NEUTRAL'

    Trả về:
        {
            'confidence':   float,     # 0-100 sau penalty
            'raw_score':    float,     # trước penalty
            'session':      str,       # tên phiên hiện tại
            'threshold':    float,     # ngưỡng phiên
            'signal':       str,       # 'UP /V' / 'DOWN /V' / 'SKIP /X'
            'up_pct':       float,
            'down_pct':     float,
            'layer_scores': dict,
            'reason':       str
        }
    """
    if direction == "NEUTRAL":
        return _skip_result("Hướng NEUTRAL – không có tín hiệu", layer_scores)

    # ── Tính điểm có trọng số ─────────────────────────────
    raw_score = 0.0
    weight_sum = 0.0
    for layer, weight in LAYER_WEIGHTS.items():
        s = float(layer_scores.get(layer, 0))
        raw_score  += s * weight
        weight_sum += weight

    if weight_sum > 0:
        raw_score = raw_score / weight_sum
    else:
        raw_score = 0.0

    # ── Xác định phiên hiện tại ───────────────────────────
    now_utc   = datetime.now(timezone.utc)
    session   = _get_session(now_utc)
    threshold = _get_threshold(session)

    # ── Penalty nếu là Overlap ────────────────────────────
    confidence = raw_score
    if session == "OVERLAP":
        confidence = max(0.0, raw_score - OVERLAP_PENALTY)

    # ── Kiểm tra phiên có được giao dịch không ────────────
    if session not in ACTIVE_SESSIONS:
        logger.debug(f"[Confidence] Phiên {session} – không giao dịch")
        return _skip_result(f"Ngoài phiên giao dịch ({session})", layer_scores, raw_score, confidence, session, threshold)

    # ── So sánh với ngưỡng ────────────────────────────────
    if confidence < threshold:
        reason = f"Confidence={confidence:.1f}% < ngưỡng {session}={threshold}%"
        logger.debug(f"[Confidence] SKIP: {reason}")
        return _skip_result(reason, layer_scores, raw_score, confidence, session, threshold)

    # ── Tính up_pct / down_pct ────────────────────────────
    if direction == "UP":
        up_pct   = confidence
        down_pct = 100 - confidence
    else:
        down_pct = confidence
        up_pct   = 100 - confidence

    signal = f"{direction} /V"
    reason = f"Confidence={confidence:.1f}% ≥ ngưỡng {session}={threshold}%"

    logger.info(f"[Confidence] ✅ {signal} | {reason}")

    return {
        "confidence":   round(confidence, 1),
        "raw_score":    round(raw_score, 1),
        "session":      session,
        "threshold":    threshold,
        "signal":       signal,
        "up_pct":       round(up_pct, 1),
        "down_pct":     round(down_pct, 1),
        "layer_scores": layer_scores,
        "reason":       reason,
    }


def _get_session(now_utc: datetime) -> str:
    """Xác định phiên giao dịch từ giờ UTC."""
    time_str = now_utc.strftime("%H:%M")

    for session_name, cfg in SESSIONS.items():
        start = cfg["start"]
        end   = cfg["end"]

        # Xử lý qua nửa đêm (OFF session "21:00"–"24:00")
        if end == "24:00":
            if time_str >= start:
                return session_name
        else:
            if start <= time_str < end:
                return session_name

    return "OFF"


def _get_threshold(session: str) -> float:
    """Lấy ngưỡng confidence cho phiên."""
    if session in SESSIONS:
        return float(SESSIONS[session]["threshold"])
    return float(DEFAULT_THRESHOLD)


def _skip_result(
    reason: str,
    layer_scores: dict | None = None,
    raw_score: float = 0.0,
    confidence: float = 0.0,
    session: str = "UNKNOWN",
    threshold: float = DEFAULT_THRESHOLD
) -> dict:
    return {
        "confidence":   round(confidence, 1),
        "raw_score":    round(raw_score, 1),
        "session":      session,
        "threshold":    threshold,
        "signal":       "SKIP /X",
        "up_pct":       0.0,
        "down_pct":     0.0,
        "layer_scores": layer_scores or {},
        "reason":       reason,
    }

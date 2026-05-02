# ============================================================
# config.py – Cấu hình toàn hệ thống ARCS v2
# ============================================================

import os
from dotenv import load_dotenv

load_dotenv()

# ─── API Binance ───────────────────────────────────────────
BINANCE_API_KEY    = os.getenv("BINANCE_API_KEY", "")
BINANCE_API_SECRET = os.getenv("BINANCE_API_SECRET", "")
SYMBOL             = "BTCUSDT"

# ─── Khung thời gian ──────────────────────────────────────
TIMEFRAMES = {
    "1m":  {"limit": 30},
    "5m":  {"limit": 30},
    "15m": {"limit": 20},
}
MAIN_TIMEFRAME = "5m"

# ─── Đường dẫn shared data ────────────────────────────────
BASE_DIR         = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHARED_DATA_DIR  = os.path.join(BASE_DIR, "bot1_data", "shared_data")
CORE_LOGS_DIR    = os.path.join(BASE_DIR, "core", "core_logs")
LIVE_LOGS_DIR    = os.path.join(BASE_DIR, "bot2_live", "logs")
BACKTEST_DIR     = os.path.join(BASE_DIR, "bot3_backtest", "results")

# ─── Tầng 1 – Regime Detector ─────────────────────────────
ADX_PERIOD         = 14
ADX_TREND_THRESHOLD = 22      # ADX > 22 → trending
BB_PERIOD          = 20
BB_STD             = 2.0
EMA_FAST           = 8
EMA_MID            = 21
EMA_SLOW           = 50

# ─── Tầng 2 – Order Flow ──────────────────────────────────
OBI_MIN_THRESHOLD  = 0.15     # |OBI| < 0.15 → bỏ qua
ORDERBOOK_DEPTH    = 10       # top 10 bid/ask
CVD_LOOKBACK       = 3        # nến CVD lookback
SMART_MONEY_VOL_PCT = 0.20    # >20% total volume → smart money alert

# ─── Tầng 3 – MTF Momentum ────────────────────────────────
RSI_PERIOD         = 14
RSI_NEUTRAL        = 50
MTF_CONSENSUS_MIN  = 2        # cần ít nhất 2/3 đồng thuận

# ─── Tầng 4 – Candle Quality ──────────────────────────────
BODY_RATIO_MIN     = 0.60     # body ratio tốt
BODY_RATIO_DOJI    = 0.30     # body ratio doji → SKIP
CONSECUTIVE_SAME   = 2        # số lệnh liên tiếp cùng chiều max trước khi filter

# ─── Tầng 5 – Volatility Filter ───────────────────────────
ATR_PERIOD         = 14
ATR_MIN_PCT        = 0.0005   # 0.05% giá
ATR_MAX_PCT        = 0.0035   # 0.35% giá
VOLUME_RATIO_MIN   = 0.80     # volume hiện tại >= 80% trung bình 20 nến
VOLUME_AVG_PERIOD  = 20
FIB_LEVEL          = 0.618

# ─── Confidence Scorer – Trọng số từng tầng ───────────────
LAYER_WEIGHTS = {
    "regime":     0.20,
    "orderflow":  0.25,
    "mtf":        0.25,
    "candle":     0.15,
    "volatility": 0.15,
}

# ─── Ngưỡng Confidence theo phiên ────────────────────────
# Giờ UTC
SESSIONS = {
    "ASIA":    {"start": "00:00", "end": "07:00", "threshold": 82},
    "LONDON":  {"start": "07:00", "end": "12:00", "threshold": 75},
    "OVERLAP": {"start": "12:00", "end": "16:00", "threshold": 72},
    "NY":      {"start": "16:00", "end": "21:00", "threshold": 75},
    "OFF":     {"start": "21:00", "end": "24:00", "threshold": 99},  # không giao dịch
}
OVERLAP_PENALTY      = 3    # trừ 3% confidence khi overlap
ACTIVE_SESSIONS      = ["LONDON", "NY", "OVERLAP"]  # chỉ giao dịch 3 phiên này
DEFAULT_THRESHOLD    = 78

# ─── Backtest ─────────────────────────────────────────────
BACKTEST_DAYS        = 90
BACKTEST_INTERVAL    = "5m"

# ─── Timezone ─────────────────────────────────────────────
ICT_OFFSET_HOURS     = 7    # UTC+7

# ─── Logging ──────────────────────────────────────────────
LOG_LEVEL            = "DEBUG"

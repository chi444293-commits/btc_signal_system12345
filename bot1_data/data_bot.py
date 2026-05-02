# ============================================================
# data_bot.py – Bot 1: Thu thập dữ liệu realtime Binance
# python-binance 1.0.19 | REST API + WebSocket
# ============================================================

import os
import sys
import json
import time
import threading
from datetime import datetime, timezone

# Thêm thư mục gốc vào path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# ── python-binance 1.0.19: dùng Client (REST) + ThreadedWebsocketManager (WS) ──
from binance import Client
from binance import ThreadedWebsocketManager
from loguru import logger
import pandas as pd
import numpy as np
import pandas_ta as ta

from core.config import (
    BINANCE_API_KEY, BINANCE_API_SECRET, SYMBOL,
    SHARED_DATA_DIR, TIMEFRAMES,
    EMA_FAST, EMA_MID, EMA_SLOW,
    ADX_PERIOD, ATR_PERIOD, ORDERBOOK_DEPTH
)

# Tạo thư mục lưu dữ liệu
os.makedirs(SHARED_DATA_DIR, exist_ok=True)

# ── Bộ nhớ đệm nến ────────────────────────────────────────
candle_buffers = {
    "1m":  [],
    "5m":  [],
    "15m": [],
}
orderbook_data = {"bids": [], "asks": [], "lastUpdateId": 0}

# ── Lock để tránh race condition ──────────────────────────
data_lock = threading.Lock()


# ─────────────────────────────────────────────────────────
# Hàm tính chỉ báo và ghi file
# ─────────────────────────────────────────────────────────
def compute_and_save_indicators():
    """Tính ATR, ADX, EMA, Volume Delta từ buffer 5m và ghi indicators.json."""
    try:
        with data_lock:
            candles_5m = candle_buffers["5m"].copy()

        if len(candles_5m) < 25:
            return

        df = pd.DataFrame(candles_5m, columns=["open_time","open","high","low","close","volume",
                                                "close_time","quote_vol","trades","taker_buy_base",
                                                "taker_buy_quote","ignore"])
        df = df[["open_time","open","high","low","close","volume","taker_buy_base"]].copy()
        for col in ["open","high","low","close","volume","taker_buy_base"]:
            df[col] = pd.to_numeric(df[col])

        close_now = float(df["close"].iloc[-1])

        # ATR(14)
        atr_s    = ta.atr(df['high'], df['low'], df['close'], length=ATR_PERIOD)
        atr_val  = float(atr_s.iloc[-1]) if atr_s is not None and not atr_s.isna().all() else 0.0

        # ADX(14)
        adx_data = ta.adx(df['high'], df['low'], df['close'], length=ADX_PERIOD)
        adx_col  = f"ADX_{ADX_PERIOD}"
        adx_val  = float(adx_data[adx_col].iloc[-1]) if adx_col in adx_data.columns else 0.0

        # EMA 8/21/50
        ema8  = float(ta.ema(df['close'], length=EMA_FAST).iloc[-1])
        ema21 = float(ta.ema(df['close'], length=EMA_MID).iloc[-1])
        ema50 = float(ta.ema(df['close'], length=EMA_SLOW).iloc[-1])

        # Volume Delta (buy vol - sell vol)
        df["buy_vol"]  = df["taker_buy_base"]
        df["sell_vol"] = df["volume"] - df["buy_vol"]
        vol_delta = float(df["buy_vol"].iloc[-1] - df["sell_vol"].iloc[-1])

        indicators = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "symbol":        SYMBOL,
            "close":         close_now,
            "atr":           round(atr_val, 2),
            "atr_pct":       round(atr_val / close_now if close_now > 0 else 0, 6),
            "adx":           round(adx_val, 2),
            "ema8":          round(ema8, 2),
            "ema21":         round(ema21, 2),
            "ema50":         round(ema50, 2),
            "volume_delta":  round(vol_delta, 4),
        }

        _safe_write(os.path.join(SHARED_DATA_DIR, "indicators.json"), json.dumps(indicators, indent=2))
        logger.debug(f"[DataBot] indicators.json cập nhật | ATR={atr_val:.2f} ADX={adx_val:.1f}")

    except Exception as e:
        logger.error(f"[DataBot] compute_indicators error: {e}")


def save_candles(timeframe: str):
    """Ghi candles_{tf}.json từ buffer."""
    try:
        with data_lock:
            buf = candle_buffers[timeframe].copy()

        if not buf:
            return

        filename = os.path.join(SHARED_DATA_DIR, f"candles_{timeframe}.json")
        _safe_write(filename, json.dumps(buf, indent=2))

    except Exception as e:
        logger.error(f"[DataBot] save_candles {timeframe}: {e}")


def save_orderbook():
    """Ghi orderbook.json."""
    try:
        with data_lock:
            ob = {
                "bids": orderbook_data["bids"],
                "asks": orderbook_data["asks"],
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            }
        _safe_write(os.path.join(SHARED_DATA_DIR, "orderbook.json"), json.dumps(ob, indent=2))
    except Exception as e:
        logger.error(f"[DataBot] save_orderbook: {e}")


def _safe_write(path: str, content: str):
    """Ghi file an toàn (ghi vào file tạm rồi rename để tránh đọc giữa chừng)."""
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        f.write(content)
    os.replace(tmp_path, path)


# ─────────────────────────────────────────────────────────
# Tải dữ liệu lịch sử ban đầu (REST API)
# ─────────────────────────────────────────────────────────
def load_initial_data(client: Client):
    """Tải 30 nến gần nhất cho từng khung thời gian qua REST API."""
    logger.info("[DataBot] Tải dữ liệu lịch sử ban đầu qua REST API...")
    binance_tf_map = {"1m": "1m", "5m": "5m", "15m": "15m"}

    for tf, cfg in TIMEFRAMES.items():
        limit = cfg["limit"]
        klines = client.get_klines(symbol=SYMBOL, interval=binance_tf_map[tf], limit=limit + 5)

        with data_lock:
            # Bỏ nến đang mở (nến cuối)
            candle_buffers[tf] = [list(k) for k in klines[:-1]][-limit:]

        save_candles(tf)
        logger.info(f"[DataBot] Đã tải {len(candle_buffers[tf])} nến {tf}")

    # Tải order book ban đầu qua REST
    ob = client.get_order_book(symbol=SYMBOL, limit=ORDERBOOK_DEPTH)
    with data_lock:
        orderbook_data["bids"]         = ob["bids"][:ORDERBOOK_DEPTH]
        orderbook_data["asks"]         = ob["asks"][:ORDERBOOK_DEPTH]
        orderbook_data["lastUpdateId"] = ob["lastUpdateId"]

    save_orderbook()
    compute_and_save_indicators()
    logger.info("[DataBot] Dữ liệu ban đầu sẵn sàng ✓")


# ─────────────────────────────────────────────────────────
# WebSocket handlers (nhận realtime liên tục)
# ─────────────────────────────────────────────────────────
_last_save_time = {"1m": 0, "5m": 0, "15m": 0}
_update_counter = 0


def handle_kline_msg(msg):
    """Xử lý message nến từ WebSocket."""
    global _update_counter
    try:
        if msg.get("e") == "error":
            logger.error(f"[DataBot] WS error: {msg}")
            return

        k  = msg["k"]
        tf = k["i"]  # "1m", "5m", "15m"

        if tf not in candle_buffers:
            return

        # Dữ liệu nến: [open_time, open, high, low, close, volume, ...]
        candle = [
            k["t"], k["o"], k["h"], k["l"], k["c"], k["v"],
            k["T"], k["q"], k["n"], k["V"], k["Q"], "0"
        ]

        with data_lock:
            buf   = candle_buffers[tf]
            limit = TIMEFRAMES[tf]["limit"]

            if buf and buf[-1][0] == k["t"]:
                # Cập nhật nến đang mở
                buf[-1] = candle
            else:
                # Nến mới đóng – thêm và cắt bỏ nến cũ
                buf.append(candle)
                if len(buf) > limit + 2:
                    candle_buffers[tf] = buf[-(limit + 2):]

        # Ghi file mỗi 200ms (~5 lần/giây)
        now = time.time()
        if now - _last_save_time[tf] >= 0.2:
            save_candles(tf)
            _last_save_time[tf] = now

        # Cập nhật indicators mỗi giây
        _update_counter += 1
        if _update_counter % 5 == 0:
            compute_and_save_indicators()

    except Exception as e:
        logger.error(f"[DataBot] handle_kline: {e}")


def handle_depth_msg(msg):
    """Xử lý message order book từ WebSocket."""
    try:
        if msg.get("e") == "error":
            return

        with data_lock:
            # Binance depth stream trả về bids/asks dạng [[price, qty],...]
            if "b" in msg:
                orderbook_data["bids"] = msg["b"][:ORDERBOOK_DEPTH]
            if "a" in msg:
                orderbook_data["asks"] = msg["a"][:ORDERBOOK_DEPTH]

        save_orderbook()

    except Exception as e:
        logger.error(f"[DataBot] handle_depth: {e}")


def handle_multiplex(msg):
    """Phân loại và chuyển message đến handler tương ứng."""
    try:
        stream = msg.get("stream", "")
        data   = msg.get("data", msg)

        if "kline" in stream:
            handle_kline_msg(data)
        elif "depth" in stream:
            handle_depth_msg(data)
    except Exception as e:
        logger.error(f"[DataBot] handle_multiplex: {e}")


# ─────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────
def main():
    logger.info("=" * 50)
    logger.info("🤖 Bot 1 – Data Bot khởi động")
    logger.info(f"Symbol: {SYMBOL} | Shared data: {SHARED_DATA_DIR}")
    logger.info("=" * 50)

    # ── REST API: kết nối và tải dữ liệu ban đầu ──────────
    client = Client(BINANCE_API_KEY, BINANCE_API_SECRET)

    try:
        server_time = client.get_server_time()
        logger.info(f"[DataBot] Kết nối Binance REST thành công. Server time: {server_time['serverTime']}")
    except Exception as e:
        logger.error(f"[DataBot] Không thể kết nối Binance: {e}")
        sys.exit(1)

    load_initial_data(client)

    # ── WebSocket: nhận dữ liệu realtime liên tục ─────────
    twm = ThreadedWebsocketManager(
        api_key=BINANCE_API_KEY,
        api_secret=BINANCE_API_SECRET
    )
    twm.start()

    streams = [
        f"{SYMBOL.lower()}@kline_1m",
        f"{SYMBOL.lower()}@kline_5m",
        f"{SYMBOL.lower()}@kline_15m",
        f"{SYMBOL.lower()}@depth{ORDERBOOK_DEPTH}@100ms",
    ]

    logger.info("[DataBot] Kết nối WebSocket streams...")
    twm.start_multiplex_socket(callback=handle_multiplex, streams=streams)
    logger.info("[DataBot] ✅ WebSocket hoạt động. Đang thu thập dữ liệu realtime...")

    try:
        while True:
            time.sleep(60)
            logger.debug("[DataBot] Heartbeat – hệ thống đang chạy")
    except KeyboardInterrupt:
        logger.info("[DataBot] Dừng Bot 1...")
        twm.stop()


if __name__ == "__main__":
    main()
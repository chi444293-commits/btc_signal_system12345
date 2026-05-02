# ============================================================
# live_bot.py – Bot 2: Paper Trading Live Signal Bot
# ============================================================

import os
import sys
import json
import csv
import time
import threading
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from loguru import logger
from rich.console import Console
from rich.panel import Panel
from rich.text import Text
import pandas as pd

import core.signal_engine as signal_engine
from core.config import (
    SHARED_DATA_DIR, LIVE_LOGS_DIR,
    ICT_OFFSET_HOURS, SYMBOL, ACTIVE_SESSIONS
)

os.makedirs(LIVE_LOGS_DIR, exist_ok=True)

console = Console()

# ── Lịch sử tín hiệu (cho bộ lọc liên tiếp) ─────────────
signal_history: list = []  # ['UP','DOWN','SKIP',...]

# ── CSV log ngày ──────────────────────────────────────────
_CSV_HEADER = [
    "timestamp_utc", "timestamp_ict", "signal", "direction", "confidence",
    "up_pct", "down_pct", "regime", "obi", "mtf_align",
    "body_ratio", "atr_pct", "processing_time_s", "layer_failed"
]


def _get_log_path() -> str:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return os.path.join(LIVE_LOGS_DIR, f"live_{today}.csv")


def _init_log_file():
    path = _get_log_path()
    if not os.path.exists(path):
        with open(path, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(_CSV_HEADER)


def _write_log(result: dict):
    path = _get_log_path()
    _init_log_file()
    with open(path, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([
            result.get("timestamp_utc", ""),
            result.get("timestamp_ict", ""),
            result.get("signal", ""),
            result.get("direction", ""),
            result.get("confidence", 0),
            result.get("up_pct", 0),
            result.get("down_pct", 0),
            result.get("regime", ""),
            result.get("obi", 0),
            result.get("mtf_align", ""),
            result.get("body_ratio", 0),
            result.get("atr_pct", 0),
            result.get("processing_time", 0),
            ",".join(result.get("layer_failed", [])),
        ])


# ── Đọc dữ liệu shared ────────────────────────────────────
def _load_df(filename: str) -> pd.DataFrame | None:
    path = os.path.join(SHARED_DATA_DIR, filename)
    if not os.path.exists(path):
        logger.error(f"[LiveBot] Không tìm thấy {filename}")
        return None
    try:
        with open(path, "r") as f:
            raw = json.load(f)
        df = pd.DataFrame(raw, columns=[
            "open_time","open","high","low","close","volume",
            "close_time","quote_vol","trades","taker_buy_base","taker_buy_quote","ignore"
        ])
        for col in ["open","high","low","close","volume"]:
            df[col] = pd.to_numeric(df[col])
        return df
    except Exception as e:
        logger.error(f"[LiveBot] Lỗi đọc {filename}: {e}")
        return None


def _load_orderbook() -> dict | None:
    path = os.path.join(SHARED_DATA_DIR, "orderbook.json")
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r") as f:
            return json.load(f)
    except Exception:
        return None


# ── Hiển thị kết quả đẹp ──────────────────────────────────
def _display_result(result: dict, now_ict: datetime):
    """In kết quả tín hiệu ra CMD theo định dạng box."""
    signal    = result.get("signal", "SKIP /X")
    direction = result.get("direction", "NONE")
    conf      = result.get("confidence", 0)
    up_pct    = result.get("up_pct", 0)
    down_pct  = result.get("down_pct", 0)
    regime    = result.get("regime", "?")
    obi       = result.get("obi", 0)
    obi_label = result.get("obi_label", "?")
    mtf       = result.get("mtf_align", "?")
    mtf_dir   = result.get("mtf_direction", "?")
    body      = result.get("body_ratio", 0)
    candle_t  = result.get("candle_type", "?")
    atr_pct   = result.get("atr_pct", 0)
    proc_time = result.get("processing_time", 0)

    time_str  = now_ict.strftime("%H:%M:%S")

    # Màu sắc tín hiệu
    if "UP" in signal:
        signal_color = "bold green"
    elif "DOWN" in signal:
        signal_color = "bold red"
    else:
        signal_color = "bold yellow"

    body_str = f"Body {body*100:.0f}% — {'tốt' if body >= 0.6 else ('doji' if body < 0.3 else 'bình thường')}"
    atr_str  = f"ATR {atr_pct*100:.3f}% — {'OK' if 0.0005 <= atr_pct <= 0.0035 else 'ngoài ngưỡng'}"
    obi_str  = f"{obi:+.3f} ({obi_label})"
    mtf_str  = f"{mtf} đồng thuận {mtf_dir}"

    content = (
        f"[bold]{time_str} · {SYMBOL[:3]}/{SYMBOL[3:]} 5m[/bold]\n"
        f"Regime    : {regime}\n"
        f"OBI       : {obi_str}\n"
        f"MTF       : {mtf_str}\n"
        f"Candle    : {body_str}\n"
        f"Volatility: {atr_str}\n"
        f"──────────────────────────────────\n"
        f"UP: {up_pct:.0f}%   DOWN: {down_pct:.0f}%\n"
        f"[{signal_color}]TIN HIEU: {signal}[/{signal_color}]"
    )

    console.print(Panel(content, title=f"[cyan]{SYMBOL} Signal[/cyan]", border_style="blue"))
    console.print(f"[dim]Thời gian xử lý: {proc_time:.2f} giây[/dim]")


def _countdown_display(target_ict: datetime):
    """Hiển thị đồng hồ đếm ngược đến chu kỳ tiếp theo."""
    def _run():
        while True:
            now_ict  = datetime.now(timezone.utc) + timedelta(hours=ICT_OFFSET_HOURS)
            remaining = (target_ict - now_ict).total_seconds()
            if remaining <= 0:
                break
            mins = int(remaining // 60)
            secs = int(remaining % 60)
            print(
                f"\r  Chu kỳ tiếp theo: {target_ict.strftime('%H:%M:%S')} ICT   "
                f"còn  {mins:02d}:{secs:02d} giây",
                end="", flush=True
            )
            time.sleep(1)
        print()

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    return t


# ── Vòng lặp chính ────────────────────────────────────────
def _next_5m_boundary(now_utc: datetime) -> datetime:
    """Trả về thời điểm đóng nến 5m tiếp theo (UTC)."""
    minute     = now_utc.minute
    next_min   = ((minute // 5) + 1) * 5
    if next_min >= 60:
        next_time = now_utc.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    else:
        next_time = now_utc.replace(minute=next_min, second=0, microsecond=0)
    return next_time


def run_cycle():
    """Thực hiện một chu kỳ 5 phút."""
    now_utc = datetime.now(timezone.utc)
    now_ict = now_utc + timedelta(hours=ICT_OFFSET_HOURS)

    logger.info(f"[LiveBot] ── Chu kỳ {now_ict.strftime('%H:%M')} ICT ──")

    # Thức dậy ở :04:00 – load dữ liệu
    _wait_until_second(now_utc, 4 * 60)

    now_utc = datetime.now(timezone.utc)
    logger.debug("[LiveBot] XX:04:00 – Load dữ liệu...")
    df_1m  = _load_df("candles_1m.json")
    df_5m  = _load_df("candles_5m.json")
    df_15m = _load_df("candles_15m.json")
    ob     = _load_orderbook()

    if df_1m is None or df_5m is None or df_15m is None:
        logger.error("[LiveBot] Thiếu dữ liệu – bỏ qua chu kỳ này")
        return

    # XX:04:50 – Chạy signal engine
    _wait_until_second(now_utc, 4 * 60 + 50)
    logger.debug("[LiveBot] XX:04:50 – Chạy signal engine...")

    # Lấy last signals (UP/DOWN only) để check consecutive filter
    last_signals = [s for s in signal_history[-5:] if s in ("UP", "DOWN")]

    result = signal_engine.run(
        df_1m=df_1m, df_5m=df_5m, df_15m=df_15m,
        orderbook=ob,
        last_signals=last_signals,
        source="live"
    )

    # XX:05:03 – Hiển thị
    time.sleep(3)
    now_ict_result = datetime.now(timezone.utc) + timedelta(hours=ICT_OFFSET_HOURS)
    _display_result(result, now_ict_result)
    _write_log(result)

    # Lưu lịch sử tín hiệu
    direction = result.get("direction", "NONE")
    if direction in ("UP", "DOWN"):
        signal_history.append(direction)
    elif result.get("signal", "").startswith("SKIP"):
        signal_history.append("SKIP")

    # Giới hạn lịch sử 20 tín hiệu
    if len(signal_history) > 20:
        signal_history.pop(0)


def _wait_until_second(reference_utc: datetime, offset_seconds: int):
    """Chờ đến reference_utc + offset_seconds."""
    target = reference_utc.replace(second=0, microsecond=0) + timedelta(seconds=offset_seconds)
    now    = datetime.now(timezone.utc)
    wait   = (target - now).total_seconds()
    if wait > 0:
        time.sleep(wait)


def main():
    console.print("[bold cyan]🤖 Bot 2 – Live Signal Bot khởi động[/bold cyan]")
    console.print(f"Symbol: {SYMBOL} | Phiên: {', '.join(ACTIVE_SESSIONS)}")
    console.print(f"Shared data: {SHARED_DATA_DIR}\n")

    _init_log_file()

    while True:
        try:
            now_utc  = datetime.now(timezone.utc)
            now_ict  = now_utc + timedelta(hours=ICT_OFFSET_HOURS)

            # Tính chu kỳ 5m hiện tại
            minute       = now_utc.minute
            current_base = now_utc.replace(
                minute=(minute // 5) * 5,
                second=0, microsecond=0
            )

            # Nếu còn chưa đến phút :04 của chu kỳ hiện tại → chờ
            cycle_start = current_base + timedelta(minutes=4)
            wait_secs   = (cycle_start - now_utc).total_seconds()

            if wait_secs > 0:
                next_cycle_ict = cycle_start + timedelta(seconds=60, hours=ICT_OFFSET_HOURS)
                console.print(f"\n[dim]Chờ chu kỳ tiếp theo: {next_cycle_ict.strftime('%H:%M:%S')} ICT[/dim]")
                countdown_t = _countdown_display(next_cycle_ict)
                time.sleep(wait_secs)

            run_cycle()

            # Sau khi chạy, nhảy sang chu kỳ kế tiếp
            now_utc   = datetime.now(timezone.utc)
            next_base = _next_5m_boundary(now_utc)
            wait_to_next = (next_base - now_utc - timedelta(minutes=1)).total_seconds()
            if wait_to_next > 0:
                time.sleep(wait_to_next)

        except KeyboardInterrupt:
            console.print("\n[bold red]Bot 2 dừng.[/bold red]")
            break
        except Exception as e:
            logger.error(f"[LiveBot] Lỗi vòng lặp chính: {e}")
            time.sleep(30)


if __name__ == "__main__":
    main()

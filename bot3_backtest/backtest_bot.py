# ============================================================
# backtest_bot.py – Bot 3: Backtest 90 ngày
# ============================================================

import os
import sys
import csv
import json
import time
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from binance import Client
from loguru import logger
from rich.console import Console
from rich.progress import Progress, BarColumn, TextColumn, TimeRemainingColumn
import pandas as pd
import numpy as np

import core.signal_engine as signal_engine
from core.config import (
    BINANCE_API_KEY, BINANCE_API_SECRET,
    SYMBOL, BACKTEST_DAYS, BACKTEST_INTERVAL,
    BACKTEST_DIR, ICT_OFFSET_HOURS
)

os.makedirs(BACKTEST_DIR, exist_ok=True)
console = Console()

# ── CSV báo cáo chi tiết ──────────────────────────────────
_DETAIL_HEADER = [
    "timestamp_utc", "timestamp_ict", "signal", "direction", "confidence",
    "up_pct", "down_pct", "regime", "obi", "mtf_align", "body_ratio", "atr_pct",
    "layer_failed", "processing_time_s",
    "actual_close_next", "actual_direction", "correct"
]


def _fetch_historical_data(client: Client, interval: str, days: int) -> pd.DataFrame:
    """Tải toàn bộ dữ liệu lịch sử từ Binance REST."""
    console.print(f"[cyan]Tải dữ liệu {SYMBOL} {interval} ({days} ngày)...[/cyan]")

    end_time   = int(datetime.now(timezone.utc).timestamp() * 1000)
    start_time = int((datetime.now(timezone.utc) - timedelta(days=days + 5)).timestamp() * 1000)

    all_klines = []
    current    = start_time

    with Progress(
        TextColumn("[cyan]Tải dữ liệu[/cyan]"),
        BarColumn(),
        TextColumn("{task.percentage:.0f}%"),
        TimeRemainingColumn(),
        console=console,
    ) as progress:
        task = progress.add_task("download", total=days)

        while current < end_time:
            try:
                klines = client.get_klines(
                    symbol=SYMBOL,
                    interval=interval,
                    startTime=current,
                    limit=1000
                )
                if not klines:
                    break

                all_klines.extend(klines)
                current = int(klines[-1][0]) + 1

                # Cập nhật tiến trình
                fetched_days = (current - start_time) / (1000 * 60 * 60 * 24)
                progress.update(task, completed=min(fetched_days, days))
                time.sleep(0.1)  # Rate limit

            except Exception as e:
                logger.error(f"Lỗi tải dữ liệu: {e}")
                time.sleep(5)
                continue

    df = pd.DataFrame(all_klines, columns=[
        "open_time","open","high","low","close","volume",
        "close_time","quote_vol","trades","taker_buy_base","taker_buy_quote","ignore"
    ])

    for col in ["open","high","low","close","volume","taker_buy_base","taker_buy_quote"]:
        df[col] = pd.to_numeric(df[col])

    df["open_time"] = pd.to_numeric(df["open_time"])
    df = df.drop_duplicates("open_time").sort_values("open_time").reset_index(drop=True)

    # Lọc đúng ngày
    cutoff = end_time - days * 24 * 3600 * 1000
    df     = df[df["open_time"] >= cutoff].reset_index(drop=True)

    console.print(f"[green]✓ Đã tải {len(df)} nến {interval}[/green]")
    return df


def _build_sub_df(full_df: pd.DataFrame, end_idx: int, limit: int) -> pd.DataFrame:
    """Trích xuất sub-DataFrame không nhìn tương lai."""
    start = max(0, end_idx - limit + 1)
    return full_df.iloc[start:end_idx + 1].copy().reset_index(drop=True)


def run_backtest():
    """Chạy backtest toàn bộ."""
    console.print("\n[bold cyan]🔄 Bot 3 – Backtest Bot[/bold cyan]")
    console.print(f"Symbol: {SYMBOL} | {BACKTEST_DAYS} ngày | Interval: {BACKTEST_INTERVAL}\n")

    client = Client(BINANCE_API_KEY, BINANCE_API_SECRET)

    # ── Tải dữ liệu cho cả 3 khung ────────────────────────
    df_5m  = _fetch_historical_data(client, "5m",  BACKTEST_DAYS + 2)
    df_1m  = _fetch_historical_data(client, "1m",  BACKTEST_DAYS + 2)
    df_15m = _fetch_historical_data(client, "15m", BACKTEST_DAYS + 2)

    # ── Lưu dữ liệu thô để tham khảo ─────────────────────
    df_5m.to_csv(os.path.join(BACKTEST_DIR, "raw_5m.csv"), index=False)
    console.print("[dim]Đã lưu raw_5m.csv[/dim]")

    # ── Thiết lập CSV báo cáo ──────────────────────────────
    ts_now     = datetime.now().strftime("%Y%m%d_%H%M%S")
    detail_csv = os.path.join(BACKTEST_DIR, f"backtest_detail_{ts_now}.csv")
    summary_csv = os.path.join(BACKTEST_DIR, f"backtest_summary_{ts_now}.txt")

    detail_file = open(detail_csv, "w", newline="", encoding="utf-8")
    detail_writer = csv.writer(detail_file)
    detail_writer.writerow(_DETAIL_HEADER)

    # ── Vòng lặp backtest ─────────────────────────────────
    MIN_WARMUP   = 55          # Cần đủ nến để tính chỉ báo
    MIN_WARMUP_1 = MIN_WARMUP * 5  # 1m cần nhiều hơn
    MIN_WARMUP_15 = MIN_WARMUP // 3

    total_signals = 0
    correct       = 0
    skip_count    = 0
    equity        = 1000.0    # Vốn mô phỏng bắt đầu $1000
    equity_curve  = [equity]
    last_signals  = []        # Lịch sử tín hiệu cho bộ lọc liên tiếp

    # Tổng số nến 5m cần backtest
    start_idx = MIN_WARMUP
    end_idx   = len(df_5m) - 2  # -2 để còn nến sau đó so sánh

    console.print(f"\n[yellow]Bắt đầu backtest {end_idx - start_idx} điểm...[/yellow]\n")

    with Progress(
        TextColumn("[cyan]Backtest[/cyan]"),
        BarColumn(),
        TextColumn("{task.completed}/{task.total}"),
        TimeRemainingColumn(),
        console=console,
    ) as progress:
        task = progress.add_task("backtest", total=end_idx - start_idx)

        for i in range(start_idx, end_idx):
            progress.update(task, advance=1)

            # Lấy timestamp nến 5m hiện tại
            candle_time_ms = int(df_5m.iloc[i]["open_time"])
            candle_time_utc = datetime.fromtimestamp(candle_time_ms / 1000, tz=timezone.utc)

            # ── Xây dựng sub-DataFrames không nhìn tương lai ──
            sub_5m  = _build_sub_df(df_5m,  i, 30)

            # Tìm index 1m tương ứng
            idx_1m  = _find_time_idx(df_1m, candle_time_ms)
            idx_15m = _find_time_idx(df_15m, candle_time_ms)

            if idx_1m is None or idx_15m is None:
                continue

            sub_1m  = _build_sub_df(df_1m,  idx_1m,  30)
            sub_15m = _build_sub_df(df_15m, idx_15m, 20)

            if len(sub_1m) < 25 or len(sub_5m) < 25 or len(sub_15m) < 15:
                continue

            # ── Gọi signal engine ─────────────────────────────
            try:
                result = signal_engine.run(
                    df_1m=sub_1m,
                    df_5m=sub_5m,
                    df_15m=sub_15m,
                    orderbook=None,   # không có order book trong backtest
                    last_signals=last_signals[-5:],
                    source="backtest"
                )
            except Exception as e:
                logger.warning(f"[Backtest] signal_engine error tại {candle_time_utc}: {e}")
                continue

            signal    = result.get("signal", "SKIP /X")
            direction = result.get("direction", "NONE")

            # ── So sánh với giá thực tế nến tiếp theo ────────
            next_close = float(df_5m.iloc[i + 1]["close"])
            curr_close = float(df_5m.iloc[i]["close"])
            actual_dir = "UP" if next_close > curr_close else "DOWN"

            is_correct = None
            if direction in ("UP", "DOWN"):
                is_correct = (direction == actual_dir)
                total_signals += 1
                if is_correct:
                    correct   += 1
                    equity    *= 1.003  # Thắng +0.3%
                else:
                    equity    *= 0.997  # Thua -0.3%
                equity_curve.append(round(equity, 2))

                # Cập nhật lịch sử
                last_signals.append(direction)
                if len(last_signals) > 10:
                    last_signals.pop(0)
            else:
                skip_count += 1

            # ── Ghi chi tiết CSV ──────────────────────────────
            ict_time = candle_time_utc + timedelta(hours=ICT_OFFSET_HOURS)
            detail_writer.writerow([
                candle_time_utc.strftime("%Y-%m-%d %H:%M:%S"),
                ict_time.strftime("%Y-%m-%d %H:%M:%S"),
                signal, direction,
                result.get("confidence", 0),
                result.get("up_pct", 0),
                result.get("down_pct", 0),
                result.get("regime", ""),
                result.get("obi", 0),
                result.get("mtf_align", ""),
                result.get("body_ratio", 0),
                result.get("atr_pct", 0),
                ",".join(result.get("layer_failed", [])),
                result.get("processing_time", 0),
                next_close, actual_dir,
                "YES" if is_correct else ("NO" if is_correct is False else "SKIP"),
            ])

    detail_file.close()

    # ── Tính báo cáo tổng hợp ─────────────────────────────
    winrate = correct / total_signals * 100 if total_signals > 0 else 0
    total_return = (equity - 1000) / 1000 * 100

    # Max drawdown
    peak       = 1000.0
    max_dd     = 0.0
    for e in equity_curve:
        if e > peak:
            peak = e
        dd = (peak - e) / peak * 100
        if dd > max_dd:
            max_dd = dd

    summary = f"""
╔══════════════════════════════════════════════╗
║        BACKTEST SUMMARY – ARCS v2            ║
╠══════════════════════════════════════════════╣
║  Symbol      : {SYMBOL}                     
║  Interval    : {BACKTEST_INTERVAL}               
║  Số ngày     : {BACKTEST_DAYS}                    
╠══════════════════════════════════════════════╣
║  Tổng tín hiệu (UP/DOWN) : {total_signals:>6}
║  Số SKIP                 : {skip_count:>6}
║  Đúng                    : {correct:>6}
║  Sai                     : {total_signals - correct:>6}
║  Winrate                 : {winrate:>6.1f}%
╠══════════════════════════════════════════════╣
║  Vốn ban đầu             : $1,000.00
║  Vốn cuối                : ${equity:>9.2f}
║  Tổng lợi nhuận          : {total_return:>+.1f}%
║  Max Drawdown            : {max_dd:.1f}%
╠══════════════════════════════════════════════╣
║  Detail CSV: {os.path.basename(detail_csv)}
╚══════════════════════════════════════════════╝
"""
    console.print(summary)

    with open(summary_csv, "w", encoding="utf-8") as f:
        f.write(summary)

    # Lưu equity curve
    eq_df = pd.DataFrame({"equity": equity_curve})
    eq_df.to_csv(os.path.join(BACKTEST_DIR, f"equity_curve_{ts_now}.csv"), index=True)

    console.print(f"[green]✓ Kết quả lưu tại: {BACKTEST_DIR}[/green]")
    return winrate


def _find_time_idx(df: pd.DataFrame, target_ms: int) -> int | None:
    """Tìm index của nến gần nhất với timestamp target_ms."""
    idx_arr = df.index[df["open_time"] <= target_ms]
    if len(idx_arr) == 0:
        return None
    return int(idx_arr[-1])


if __name__ == "__main__":
    run_backtest()

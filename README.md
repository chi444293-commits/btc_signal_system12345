# BTC Signal System – ARCS v2 + 3 Bot

Hệ thống tín hiệu giao dịch BTC/USDT khung 5 phút, kiến trúc 5 tầng phân tích (ARCS v2).

## Cấu trúc

```
btc_signal_system/
├── core/                    # Engine ARCS v2
│   ├── config.py            # Cấu hình toàn hệ thống
│   ├── signal_engine.py     # Điều phối 5 tầng
│   ├── regime_detector.py   # Tầng 1: Phân loại thị trường
│   ├── orderflow.py         # Tầng 2: Order Flow & OBI
│   ├── mtf_momentum.py      # Tầng 3: MTF Momentum
│   ├── candle_quality.py    # Tầng 4: Chất lượng nến
│   ├── volatility_filter.py # Tầng 5: Volatility & Key Level
│   ├── confidence_scorer.py # Tổng hợp điểm & ngưỡng phiên
│   └── core_logs/           # Log tự động
├── bot1_data/
│   ├── data_bot.py          # Bot thu thập dữ liệu realtime
│   └── shared_data/         # JSON tự động tạo
├── bot2_live/
│   ├── live_bot.py          # Bot tín hiệu live (paper trading)
│   └── logs/                # CSV log mỗi ngày
├── bot3_backtest/
│   ├── backtest_bot.py      # Bot backtest 90 ngày
│   └── results/             # Báo cáo backtest
└── requirements.txt
```

## Cài đặt

```bash
# 1. Tạo môi trường Python
python -m venv venv
venv\Scripts\activate        # Windows
source venv/bin/activate     # Linux/Mac

# 2. Cài thư viện
pip install -r requirements.txt

# 3. Tạo file .env
copy .env.example .env
# Chỉnh sửa .env và điền API key Binance (chỉ cần Read-Only)
```

## Chạy hệ thống

### Bước 1: Khởi động Bot 1 (Data Bot) – cửa sổ CMD đầu tiên
```bash
cd btc_signal_system
python bot1_data/data_bot.py
```
Chờ thông báo "Dữ liệu ban đầu sẵn sàng ✓" rồi mới chạy Bot 2.

### Bước 2: Chạy Backtest (tùy chọn)
```bash
python bot3_backtest/backtest_bot.py
```
Kết quả lưu tại `bot3_backtest/results/`.

### Bước 3: Khởi động Bot 2 (Live Bot) – cửa sổ CMD thứ hai
```bash
python bot2_live/live_bot.py
```

## Cấu hình

Chỉnh sửa `core/config.py` để thay đổi:
- Ngưỡng confidence từng phiên
- Các tham số chỉ báo (ADX, ATR, EMA...)
- Phiên giao dịch hoạt động

## Định dạng tín hiệu

```
┌─────────────────────────────────────┐
│  09:05:03 · BTC/USDT 5m              │
│  Regime    : TRENDING_UP             │
│  OBI       : +0.31 (mạnh)            │
│  MTF       : 3/3 đồng thuận UP       │
│  Candle    : Body 72% — tốt          │
│  Volatility: ATR 0.183% — OK         │
│  ──────────────────────────────────  │
│  UP: 84%   DOWN: 16%                 │
│  TIN HIEU: UP /V                     │
└─────────────────────────────────────┘
```

- `UP /V` – Tín hiệu tăng đủ điều kiện
- `DOWN /V` – Tín hiệu giảm đủ điều kiện  
- `SKIP /X` – Bỏ qua (không đủ điều kiện)

## Lưu ý

- Hệ thống chỉ **paper trading** (không đặt lệnh thật)
- Cần API key Binance **Read-Only** (không cần KYC)
- Chạy Bot 1 trước, đợi ít nhất 1 chu kỳ 5m để có đủ dữ liệu
- Log debug tại `core/core_logs/layer_debug.log`

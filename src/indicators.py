"""Vegas Tunnel indicator calculations and signal ranking."""

from dataclasses import dataclass

import pandas as pd

from src.config import EMA_PERIODS, MAX_DISTANCE_PCT, MIN_DISTANCE_PCT
from src.gateio_client import Candle


@dataclass(frozen=True)
class Signal:
    pair: str
    direction: str
    price: float
    distance_pct: float
    resonant: bool
    volume_ratio: float
    tunnel_tightness: float
    score: float


def analyze_pair(pair: str, candles: list[Candle]) -> list[Signal]:
    if len(candles) < 677:
        return []

    frame = pd.DataFrame(
        {
            "close": [candle.close for candle in candles],
            "volume": [candle.base_volume for candle in candles],
        }
    )
    close = frame["close"]
    for period in EMA_PERIODS:
        frame[f"ema_{period}"] = close.ewm(span=period, adjust=False).mean()

    frame["tunnel_high"] = frame[["ema_144", "ema_169"]].max(axis=1)
    frame["tunnel_low"] = frame[["ema_144", "ema_169"]].min(axis=1)
    frame["tunnel_mid"] = (frame["ema_144"] + frame["ema_169"]) / 2
    frame["macro_high"] = frame[["ema_576", "ema_676"]].max(axis=1)
    frame["macro_low"] = frame[["ema_576", "ema_676"]].min(axis=1)

    previous = frame.iloc[-2]
    current = frame.iloc[-1]
    average_volume = frame["volume"].iloc[-21:-1].mean()
    volume_ratio = (
        float(current["volume"] / average_volume) if average_volume > 0 else 0.0
    )
    tunnel_tightness = float(
        (current["tunnel_high"] - current["tunnel_low"]) / current["tunnel_mid"]
    )

    signals: list[Signal] = []
    bullish_cross = (
        previous["close"] <= previous["tunnel_high"]
        and current["close"] > current["tunnel_high"]
        and current["close"] > current["ema_12"]
        and (
            current["ema_12"] > current["tunnel_high"]
            or current["ema_12"] > previous["ema_12"]
        )
    )
    bullish_distance = (
        (current["close"] - current["tunnel_high"]) / current["tunnel_high"]
    )
    if bullish_cross and MIN_DISTANCE_PCT <= bullish_distance <= MAX_DISTANCE_PCT:
        resonant = current["tunnel_low"] > current["macro_high"]
        signals.append(
            _make_signal(
                pair, "bullish", current, bullish_distance, resonant,
                volume_ratio, tunnel_tightness,
            )
        )

    bearish_cross = (
        previous["close"] >= previous["tunnel_low"]
        and current["close"] < current["tunnel_low"]
        and current["close"] < current["ema_12"]
        and (
            current["ema_12"] < current["tunnel_low"]
            or current["ema_12"] < previous["ema_12"]
        )
    )
    bearish_distance = (
        (current["tunnel_low"] - current["close"]) / current["tunnel_low"]
    )
    if bearish_cross and MIN_DISTANCE_PCT <= bearish_distance <= MAX_DISTANCE_PCT:
        resonant = current["tunnel_high"] < current["macro_low"]
        signals.append(
            _make_signal(
                pair, "bearish", current, bearish_distance, resonant,
                volume_ratio, tunnel_tightness,
            )
        )
    return signals


def _make_signal(
    pair: str,
    direction: str,
    current: pd.Series,
    distance_pct: float,
    resonant: bool,
    volume_ratio: float,
    tunnel_tightness: float,
) -> Signal:
    volume_score = min(max(volume_ratio, 0.0), 5.0) * 10
    tightness_score = 20 / (1 + max(tunnel_tightness, 0.0) * 100)
    score = (50 if resonant else 0) + volume_score + tightness_score
    return Signal(
        pair=pair,
        direction=direction,
        price=float(current["close"]),
        distance_pct=float(distance_pct),
        resonant=resonant,
        volume_ratio=float(volume_ratio),
        tunnel_tightness=float(tunnel_tightness),
        score=score,
    )


def rank_signals(
    signals: list[Signal], top_n: int
) -> tuple[list[Signal], list[Signal]]:
    if top_n < 1:
        raise ValueError("top_n must be at least 1.")
    bullish = sorted(
        (signal for signal in signals if signal.direction == "bullish"),
        key=lambda signal: (-signal.score, -signal.volume_ratio, signal.pair),
    )[:top_n]
    bearish = sorted(
        (signal for signal in signals if signal.direction == "bearish"),
        key=lambda signal: (-signal.score, -signal.volume_ratio, signal.pair),
    )[:top_n]
    return bullish, bearish

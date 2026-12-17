import unittest

from src.gateio_client import Candle, normalize_candles
from src.indicators import analyze_pair, rank_signals


def make_candles(last_close: float, last_volume: float = 20.0) -> list[Candle]:
    candles = [
        Candle(
            timestamp=index * 3600,
            quote_volume=1000.0,
            close=100.0,
            high=100.5,
            low=99.5,
            open=100.0,
            base_volume=10.0,
        )
        for index in range(999)
    ]
    candles.append(
        Candle(
            timestamp=999 * 3600,
            quote_volume=2000.0,
            close=last_close,
            high=max(100.5, last_close),
            low=min(99.5, last_close),
            open=100.0,
            base_volume=last_volume,
        )
    )
    return candles


class IndicatorTests(unittest.TestCase):
    def test_detects_new_bullish_and_bearish_breakouts(self) -> None:
        bullish = analyze_pair("UP_USDT", make_candles(101.0))
        bearish = analyze_pair("DOWN_USDT", make_candles(99.0))

        self.assertEqual([signal.direction for signal in bullish], ["bullish"])
        self.assertEqual([signal.direction for signal in bearish], ["bearish"])
        self.assertAlmostEqual(bullish[0].volume_ratio, 2.0)

    def test_ignores_stale_and_excessively_extended_moves(self) -> None:
        already_above = make_candles(101.0)
        already_above[-2] = Candle(
            timestamp=already_above[-2].timestamp,
            quote_volume=1000.0,
            close=101.0,
            high=101.5,
            low=100.5,
            open=101.0,
            base_volume=10.0,
        )
        self.assertEqual(analyze_pair("STALE_USDT", already_above), [])
        self.assertEqual(analyze_pair("EXTENDED_USDT", make_candles(106.0)), [])

    def test_ranks_each_direction_and_applies_top_limit(self) -> None:
        signals = (
            analyze_pair("A_USDT", make_candles(101.0))
            + analyze_pair("B_USDT", make_candles(101.0, last_volume=50.0))
            + analyze_pair("C_USDT", make_candles(99.0))
        )
        bullish, bearish = rank_signals(signals, top_n=1)

        self.assertEqual(len(bullish), 1)
        self.assertEqual(bullish[0].pair, "B_USDT")
        self.assertEqual([signal.pair for signal in bearish], ["C_USDT"])

    def test_candle_normalization_excludes_open_or_invalid_bars(self) -> None:
        rows = [
            ["0", "1", "10", "11", "9", "10", "2", "true"],
            ["3600", "1", "10", "11", "9", "10", "2", "true"],
            ["0", "1", "10", "11", "9", "10", "2", "false"],
            ["7200", "1", "10", "11", "9", "10", "2", "false"],
            ["10800", "1", "nan", "11", "9", "10", "2", "true"],
        ]

        candles = normalize_candles(rows, "1h", now_timestamp=7199)
        self.assertEqual([candle.timestamp for candle in candles], [0])


if __name__ == "__main__":
    unittest.main()

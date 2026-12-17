import unittest

from src.indicators import Signal
from src.notifier import format_report


class NotifierTests(unittest.TestCase):
    def test_report_escapes_pair_names_and_includes_empty_direction(self) -> None:
        signal = Signal(
            pair="A<&>_USDT",
            direction="bullish",
            price=1.234,
            distance_pct=0.01,
            resonant=True,
            volume_ratio=2.0,
            tunnel_tightness=0.01,
            score=90.0,
        )
        messages = format_report("2026-12-17 08:00", 1, [signal], [], 10)

        self.assertEqual(len(messages), 1)
        self.assertIn("A&lt;&amp;&gt;_USDT", messages[0])
        self.assertIn("(UTC+8)", messages[0])
        self.assertIn("本次沒有符合條件的標的。", messages[0])


if __name__ == "__main__":
    unittest.main()

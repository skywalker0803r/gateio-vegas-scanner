"""Run the Gate.io Vegas Tunnel scan and optionally notify Telegram."""

import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import logging
import time

from src.config import CANDLE_LIMIT, INTERVAL, Settings, load_settings
from src.gateio_client import GateIOClient
from src.indicators import Signal, analyze_pair, rank_signals
from src.notifier import TelegramNotifier, format_report

logger = logging.getLogger("vegas_scanner")


async def scan(settings: Settings, dry_run: bool) -> None:
    started_at = time.monotonic()
    async with GateIOClient(settings.min_quote_volume_usdt) as client:
        pairs = await client.get_usdt_pairs()
        logger.info("Liquid USDT spot pairs after filtering: %d", len(pairs))

        results = await asyncio.gather(
            *(
                client.get_candlesticks(
                    pair.currency_pair, interval=INTERVAL, limit=CANDLE_LIMIT
                )
                for pair in pairs
            ),
            return_exceptions=True,
        )

        signals: list[Signal] = []
        successful = 0
        failed = 0
        for pair, result in zip(pairs, results):
            if isinstance(result, BaseException):
                failed += 1
                logger.debug("Candle request failed for %s: %s", pair.currency_pair, result)
                continue
            successful += 1
            signals.extend(analyze_pair(pair.currency_pair, result))

    bullish, bearish = rank_signals(signals, settings.top_n)
    logger.info(
        "Candles fetched: %d succeeded, %d failed; signals: %d bullish, %d bearish",
        successful,
        failed,
        sum(signal.direction == "bullish" for signal in signals),
        sum(signal.direction == "bearish" for signal in signals),
    )
    utc_plus_8 = timezone(timedelta(hours=8))
    scan_time = datetime.now(utc_plus_8).strftime("%Y-%m-%d %H:%M")
    messages = format_report(scan_time, len(pairs), bullish, bearish, settings.top_n)

    if dry_run:
        print("\n\n".join(messages))
    else:
        token, chat_id = settings.require_telegram()
        await TelegramNotifier(token, chat_id).send_messages(messages)

    logger.info("Scan completed in %.1f seconds.", time.monotonic() - started_at)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="scan markets and print the report without sending Telegram messages",
    )
    return parser.parse_args()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    args = parse_args()
    settings = load_settings()
    if not args.dry_run:
        settings.require_telegram()
    asyncio.run(scan(settings, args.dry_run))


if __name__ == "__main__":
    main()

"""Telegram report rendering and delivery."""

import html
import logging

import aiohttp

from src.indicators import Signal

logger = logging.getLogger(__name__)
TELEGRAM_MESSAGE_LIMIT = 4096


def _format_price(price: float) -> str:
    return f"{price:.8g}"


def _format_signal(index: int, signal: Signal) -> str:
    direction = "+" if signal.direction == "bullish" else "-"
    resonance = "🔥共振" if signal.direction == "bullish" else "❄️共振"
    resonance_text = resonance if signal.resonant else "無共振"
    return (
        f"{index}. <b>{html.escape(signal.pair)}</b> | 現價: "
        f"{_format_price(signal.price)} | 距通道: "
        f"{direction}{signal.distance_pct * 100:.2f}% | {resonance_text} | "
        f"量比: {signal.volume_ratio:.2f}x"
    )


def format_report(
    scan_time: str,
    scanned_count: int,
    bullish: list[Signal],
    bearish: list[Signal],
    top_n: int,
) -> list[str]:
    sections = [
        [
            "📊 <b>Gate.io 維加斯通道掃描報告</b>",
            f"🕒 掃描時間：{html.escape(scan_time)} (UTC+8)",
            f"🔍 掃描標的：{scanned_count} 檔 USDT 交易對 (1H 收盤確認)",
        ],
        [f"🟢 <b>正要起漲 Top {top_n}</b>"],
        [
            _format_signal(index, signal)
            for index, signal in enumerate(bullish, start=1)
        ]
        or ["本次沒有符合條件的標的。"],
        [f"🔴 <b>正要起跌 Top {top_n}</b>"],
        [
            _format_signal(index, signal)
            for index, signal in enumerate(bearish, start=1)
        ]
        or ["本次沒有符合條件的標的。"],
        ["⚠️ 免責聲明：自動篩選結果不構成任何投資建議。"],
    ]

    messages: list[str] = []
    current = ""
    for section in sections:
        for line in section:
            candidate = f"{current}\n{line}" if current else line
            if len(candidate) > TELEGRAM_MESSAGE_LIMIT:
                if current:
                    messages.append(current)
                    current = line
                else:
                    raise ValueError("A Telegram report line exceeds the message limit.")
            else:
                current = candidate
    if current:
        messages.append(current)
    return messages


class TelegramNotifier:
    def __init__(self, bot_token: str, chat_id: str) -> None:
        self._bot_token = bot_token
        self._chat_id = chat_id

    async def send_messages(self, messages: list[str]) -> None:
        timeout = aiohttp.ClientTimeout(total=20)
        url = f"https://api.telegram.org/bot{self._bot_token}/sendMessage"
        async with aiohttp.ClientSession(timeout=timeout) as session:
            for index, message in enumerate(messages, start=1):
                try:
                    async with session.post(
                        url,
                        json={
                            "chat_id": self._chat_id,
                            "text": message,
                            "parse_mode": "HTML",
                            "disable_web_page_preview": True,
                        },
                    ) as response:
                        payload = await response.json(content_type=None)
                        if response.status >= 400 or not payload.get("ok", False):
                            description = payload.get("description", "unknown error")
                            raise RuntimeError(
                                f"Telegram rejected message {index}: {description}"
                            )
                except (aiohttp.ClientError, TimeoutError) as exc:
                    logger.error("Telegram delivery failed for message %d.", index)
                    raise RuntimeError(
                        f"Telegram delivery failed for message {index}."
                    ) from exc
        logger.info("Sent %d Telegram message(s).", len(messages))

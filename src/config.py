"""Application configuration loaded from environment variables."""

from dataclasses import dataclass
import math
import os

from dotenv import load_dotenv

API_BASE_URL = "https://api.gateio.ws/api/v4"
INTERVAL = "1h"
CANDLE_LIMIT = 1000
MAX_CONCURRENCY = 15
REQUEST_INTERVAL_SECONDS = 0.1
MAX_RETRIES = 3
EMA_PERIODS = (12, 144, 169, 576, 676)
MIN_DISTANCE_PCT = 0.001
MAX_DISTANCE_PCT = 0.05


@dataclass(frozen=True)
class Settings:
    min_quote_volume_usdt: float
    top_n: int
    telegram_bot_token: str | None
    telegram_chat_id: str | None

    def require_telegram(self) -> tuple[str, str]:
        if not self.telegram_bot_token or not self.telegram_chat_id:
            raise ValueError(
                "Telegram credentials are required. Set TELEGRAM_BOT_TOKEN and "
                "TELEGRAM_CHAT_ID, or use --dry-run to skip notification."
            )
        return self.telegram_bot_token, self.telegram_chat_id


def load_settings() -> Settings:
    load_dotenv()
    try:
        min_quote_volume = float(os.getenv("MIN_QUOTE_VOLUME_USDT", "100000"))
        top_n = int(os.getenv("TOP_N", "10"))
    except ValueError as exc:
        raise ValueError(
            "MIN_QUOTE_VOLUME_USDT must be numeric and TOP_N must be an integer."
        ) from exc

    if not math.isfinite(min_quote_volume) or min_quote_volume < 0:
        raise ValueError("MIN_QUOTE_VOLUME_USDT must be finite and non-negative.")
    if top_n < 1:
        raise ValueError("TOP_N must be at least 1.")

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip() or None
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip() or None
    return Settings(min_quote_volume, top_n, token, chat_id)

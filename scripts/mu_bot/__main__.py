"""Run from the ``scripts`` directory: python -m mu_bot (settings from env or .env)."""

from __future__ import annotations

import logging

import discord

from mu_bot.bot import ReconBot
from mu_bot.config import Settings
from mu_bot.store import Store


def main() -> None:
    discord.utils.setup_logging(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per API call otherwise
    settings = Settings.from_env()
    logging.getLogger(__name__).info("avvio: %r", settings)
    store = Store(settings.db_path)
    try:
        ReconBot(settings, store).run(settings.token, log_handler=None)
    finally:
        store.close()


if __name__ == "__main__":
    main()

import logging

from .config import Config
from .discord_app import create_bot


def main():
    config = Config.from_env()
    if not config.token:
        raise SystemExit("Задайте DISCORD_TOKEN в окружении. Для локальных PNG: python -m svoycoin.demo")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    create_bot(config).run(config.token, log_handler=None)


if __name__ == "__main__":
    main()

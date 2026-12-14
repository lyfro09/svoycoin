"""Start the dashboard on localhost with test data and a disposable database."""
import argparse
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from types import SimpleNamespace

from .config import Config
from .directory_preview import DirectoryPreview
from .panel import Panel, PanelConfig
from .service import Service


async def run(port):
    with TemporaryDirectory(prefix="svoi-dashboard-") as directory:
        config = Config(db=Path(directory) / "preview.sqlite")
        service = Service(config)
        service.storage.migrate()
        bot = SimpleNamespace(service=service, config=config, get_guild=lambda _: True, is_ready=lambda: True,
                              http=DirectoryPreview(), user=SimpleNamespace(id=127999))
        panel = Panel(bot, PanelConfig(f"http://127.0.0.1:{port}", host="127.0.0.1", port=port, demo=True))
        panel.agent_seen = time() + 24 * 3600
        panel.applications["1575296477960474684"] = {
            "defaults": {"approve": True, "interval": 2000, "join_role": "", "tag_role": "",
                         "voice_lobby": "", "voice_banner": True, "publish_logs": False},
            "roles": [{"id": "101", "name": "Участник"}, {"id": "102", "name": "СВОИ"}],
            "channels": [{"id": "201", "name": "Создать комнату"}, {"id": "202", "name": "Гостиная"}],
            "revision": 0,
        }
        await panel.start()
        print(f"http://127.0.0.1:{port}", flush=True)
        try:
            await asyncio.Event().wait()
        finally:
            await panel.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    asyncio.run(run(args.port))

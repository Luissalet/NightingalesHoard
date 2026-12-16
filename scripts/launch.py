"""Start Nightingale's Hoard on a free port and open the browser (Windows: os.startfile)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nightingale.config import Config  # noqa: E402
from nightingale.hoard_link import net  # noqa: E402
from nightingale.hoard_link._process import popen_hidden  # noqa: E402

SERVICE = "nightingale-hoard"


def main() -> int:
    demo = "--demo" in sys.argv[1:]  # seeded demo data in a separate data-demo/ folder
    config = Config.from_env(demo=demo)
    if not demo and net.already_running(SERVICE, config.port):  # a second copy would only start on the next port (the demo gets its own)
        url = f"http://127.0.0.1:{config.port}"
        print(f"Opening {url}", flush=True)
        net.open_in_browser(url)
        return 0
    port = config.port if config.port_strict else net.find_available_port(config.port)
    url = f"http://127.0.0.1:{port}"
    env = {**os.environ, "NIGHTINGALE_PORT": str(port), "PORT_STRICT": "1"}
    child = popen_hidden([sys.executable, "-m", "nightingale", *(["--demo"] if demo else [])], cwd=ROOT, env=env)
    if net.wait_healthy(url, SERVICE, timeout=30.0):
        print(f"Opening {url}", flush=True)
        if not net.open_in_browser(url):
            print(f"Open {url} in your browser.")
    elif child.poll() is not None:
        return child.returncode or 1
    try:
        return child.wait()
    except KeyboardInterrupt:
        child.terminate()
        return 0


if __name__ == "__main__":
    sys.exit(main())

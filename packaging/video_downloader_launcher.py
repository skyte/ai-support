"""Start the downloader from its native bundle."""

import os
import sys

from skyte_tools.video_downloader.__main__ import main


if __name__ == "__main__":
    if getattr(sys, "frozen", False) and sys.platform == "win32":
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = "0"
        os.environ.pop("PLAYWRIGHT_NODEJS_PATH", None)
    raise SystemExit(main())

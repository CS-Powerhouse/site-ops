"""CS Powerhouse Site Ops' installer: `install`, `launch`, `stop` and `uninstall`.

    python installer/site_ops_installer.py install

Standard library only. The double-click files at the top of a release start this.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from site_ops_setup.cli import main  # noqa: E402 -- the folder is put on the path first

if __name__ == "__main__":
    sys.exit(main())

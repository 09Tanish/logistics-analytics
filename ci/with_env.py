"""python ci/with_env.py FILE COMMAND...   runs the command with the settings of the file added.

The passwords of the throwaway server are in that file only, so no command line shows them.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

lines = Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()
settings = dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))
command = [shutil.which(sys.argv[2]) or sys.argv[2], *sys.argv[3:]]
done = subprocess.run(command, env=os.environ | settings, check=False)  # noqa: S603 - no shell
sys.exit(done.returncode)

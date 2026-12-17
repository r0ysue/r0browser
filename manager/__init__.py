"""R0Browser desktop client package.

The client modules import each other by their plain module name so the same
files work as a script (``python manager/server.py``), inside the frozen build
and as a package (``python -m unittest manager.test_lifecycle``). Putting this
directory on the import path keeps all three contexts working.
"""

import os
import sys

_CLIENT_DIR = os.path.dirname(os.path.abspath(__file__))
if _CLIENT_DIR not in sys.path:
    sys.path.append(_CLIENT_DIR)

"""Make the numbered folders importable by their planned utility groups."""

import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
for _name in sorted(os.listdir(ROOT)):
    _p = os.path.join(ROOT, _name)
    if os.path.isdir(_p) and _name[:2].isdigit() and _p not in sys.path:
        sys.path.insert(0, _p)

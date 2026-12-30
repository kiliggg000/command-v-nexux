import os as _os, sys as _sys
_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _n in sorted(_os.listdir(_ROOT)):
    _p = _os.path.join(_ROOT, _n)
    if _os.path.isdir(_p) and _n[:2].isdigit() and _p not in _sys.path:
        _sys.path.insert(0, _p)

from 讀取授權銷量工作簿 import read_a, prepare
from 每週銷量預測 import rolling, future, scores

if __name__ == "__main__":
    d, m = prepare(*read_a())
    print(d.shape, d.sales.isna().sum(), len(future(d)), m.Case.count())
    print(scores(rolling(d)).to_string(index=False))

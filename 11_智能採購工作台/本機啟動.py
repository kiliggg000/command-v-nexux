"""Local-only full workflow with an explicitly authorised, validated workbook."""
from pathlib import Path
import sys, os
if os.getenv("VERCEL"):
    raise RuntimeError("僅限本機")
os.environ.pop("PNS_PUBLIC",None)
for name in ("PNS_WORKBOOK","PNS_EXPECTED_MD5","PNS_BASELINE"):
    if not os.environ.get(name):
        raise SystemExit("缺少本機核准設定 "+name)
sys.path.insert(0,str(Path(__file__).resolve().parent/"平台"/"17_歷史採購與風險"))
from 歷史服務 import application, Forecasts
application(Forecasts()).run("127.0.0.1",8549)

"""Public TEST ONLY sandbox. No client can configure a local workbook or persist decisions."""
import os, sys, tempfile
from pathlib import Path
from flask import request, jsonify, abort
from werkzeug.middleware.proxy_fix import ProxyFix

base=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(base/"平台"),str(base/"平台"/"17_歷史採購與風險")]
from 模擬資料 import create
sandbox=tempfile.TemporaryDirectory()
root=Path(sandbox.name)
file=root/"TEST_ONLY.xlsx"
create(file)
os.environ.update(PNS_PUBLIC="1",PNS_WORKBOOK=str(file))
from 歷史服務 import application as build_app, Forecasts, Jobs
f=Forecasts()
f.hash="test-2027-v1"
f.quality["hash"]=f.hash
app=build_app(f,root)
if os.getenv("VERCEL"):
    app.config["TRUSTED_HOSTS"]=["command-v-planning.vercel.app"]+[
        os.environ[k] for k in ("VERCEL_URL","VERCEL_BRANCH_URL","VERCEL_PROJECT_PRODUCTION_URL") if os.environ.get(k)
    ]
    app.wsgi_app=ProxyFix(app.wsgi_app,x_proto=1)
demo=Jobs(f,root).submit({"sku":"", "start":13, "end":52},sync=True)
if demo["state"]!="done":
    raise RuntimeError("TEST ONLY series missing")

# Stable ASCII asset URLs work with both WSGI and encoded edge rewrites.
assets = {
    "base.css": "/assets/工作台.css", "shell.css": "/portal/網站.css",
    "workspace.css": "/portal/工作空間.css", "shell.js": "/portal/網站.js",
    "planning.js": "/portal/採購.js", "forecast.js": "/portal/介面.js",
    "partners.js": "/portal/供應商.js", "freight.js": "/portal/物流連接.js",
    "cost.js": "/portal/績效.js"
}

@app.get("/ui/<name>")
def ui_alias(name):
    if name not in assets:
        abort(404)
    _, group, file = assets[name].split("/")
    handler = "portal_asset" if group=="portal" else "asset"
    return app.view_functions[handler](file)

@app.before_request
def limit():
    if request.method=="POST":
        if request.path not in ("/buyer","/study","/rules"): abort(403)
        body=request.get_json(silent=True)
        if not isinstance(body,dict): abort(400)
        op=body.get("op")
        denied=(request.path=="/buyer" and op in ("save","action","approve","policy")) or (
            request.path=="/rules" and op not in ("history","band")) or (
            request.path=="/study" and (op in ("saveProfile","run","cancel") or body.get("entry")))
        if denied:
            return jsonify(error="TEST ONLY · Read-only"),403
    if request.path.endswith("/xlsx"):
        if request.path != "/report/"+demo["id"]+"/xlsx": abort(404)
        from openpyxl import Workbook
        from io import BytesIO
        from flask import send_file
        import json
        data=json.loads((root/demo["id"]/"result.json").read_text())
        book=Workbook()
        book.active.title="TEST ONLY"
        book.active.append(["Strategy","HKD","Fill","Shortage","Loads"])
        for plan in data["plans"]:
            book.active.append([plan["arm"],plan["cost"]/100,plan["fill"],plan["gap"],plan["bins"]])
        for name in ["profile","weeks"]:
            if name=="profile":
                sheet=book.create_sheet("Parameters")
                for k,v in data[name].items():sheet.append([k,str(v)])
            else:
                for arm,rows in data[name].items():
                    sheet=book.create_sheet("TEST ONLY "+arm)
                    sheet.append(list(rows[0]))
                    for row in rows:sheet.append([str(x) if isinstance(x,(list,dict)) else x for x in row.values()])
        out=BytesIO()
        book.save(out)
        out.seek(0)
        return send_file(out,as_attachment=True,download_name="TEST_ONLY.xlsx")

@app.after_request
def label(r):
    if r.mimetype=="text/javascript" or r.mimetype=="application/javascript":
        r.direct_passthrough=False
        text=r.get_data(as_text=True)
        for a,b in [
            ("混合情境模擬","試算示範"),("混合情境模拟","试算示范"),("混合模擬","純模擬"),("混合模拟","纯模拟"),
            ("Mixed simulation","TEST ONLY"),("Mixed scenario","Test scenario"),("Hybrid simulation","Test simulation"),
            ("Hybrid Simulation","Test simulation"),("真實資料","示例資料"),("真实数据","示例数据"),("Real data","Sample data"),
            ("實際銷量","模擬銷量"),("实际销量","模拟销量"),("公司預測","示例預測"),("公司预测","示例预测"),
            ("Company forecast","Sample forecast"),("2025 銷量","2025 模擬銷量"),("2025 销量","2025 模拟销量")
        ]:
            text=text.replace(a,b)
        r.set_data(text)
        r.headers.pop("ETag",None)
    if r.mimetype=="text/html" and request.path=="/":
        r.direct_passthrough=False
        r.set_data(r.get_data(as_text=True).replace("<body>",'''<body>
<style>#save,#approve,#saveCase,#ruleSave,#record17,#go17,#stop17,#another,#rulefile,#readRules,#upload,#preview{display:none!important}
#testNote{background:#fff4cb;text-align:center;padding:5px 10px;font:13px/1.5 system-ui;color:#493511}#testNote span{display:none}html:lang(zh-HK) #testNote .hk,html:lang(zh-CN) #testNote .cn,html:lang(en) #testNote .en{display:inline}</style>
<div id="testNote">TEST ONLY · <span class="hk">公開試用版，所有資料及結果均為模擬。僅供試算，不可儲存、下單或匯入真實資料。</span><span class="cn">公开试用版，所有数据及结果均为模拟。仅供试算，不可保存、下单或导入真实数据。</span><span class="en">Synthetic data only. Read-only preview. No saving, ordering or real uploads.</span></div>'''))
        html=r.get_data(as_text=True)
        for name, path in assets.items():
            html=html.replace(path,"/ui/"+name)
        r.set_data(html)
    if request.path=="/ui/shell.css" and r.status_code==200:
        r.direct_passthrough=False
        r.set_data(r.get_data(as_text=True).replace("./工作空間.css","./workspace.css"))
        r.headers.pop("ETag",None)
    return r

if __name__=="__main__":
    app.run("127.0.0.1",8558)

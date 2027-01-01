"""Run from this folder with python 驗證公開版.py. No network access or company files."""
from api.index import app, demo

client = app.test_client()
assert "TEST ONLY" in client.get("/").text
catalog = client.get("/api/catalog").json
assert len(catalog) == 48 and all(item["sku"].startswith("TEST") for item in catalog)
assert client.get("/api/item/TEST001").status_code == 200
for op in ["list","ledger","directory"]:
    r=client.post("/buyer",json=dict(op=op,business=True))
    assert r.status_code==200
    if op=="list":
        assert 0 < r.json["stats"]["eligible"] < r.json["stats"]["count"]
for op in ["policy","approve","action","save"]:
    assert client.post("/buyer",json=dict(op=op,business=True)).status_code==403
assert client.post("/rules",json={"op":"save"}).status_code==403
assert client.post("/study",json={"op":"saveProfile"}).status_code==403
r=client.post("/study",json={"op":"result","id":demo["id"]})
assert [plan["arm"] for plan in r.json["plans"][:4]]==list("ABCD")
assert r.json["plans"][4]["arm"]=="E"
for arm in "ABCDE":
    assert [row["week"] for row in r.json["weeks"][arm]] == list(range(13,53))
for ext in ["xlsx","zip"]:
    assert client.get("/report/"+demo["id"]+"/"+ext).data.startswith(b"PK")
print("PASS · TEST ONLY")
import re
paths=re.findall(r'(?:src|href)="(/[^"]+)"',client.get("/").text)+["/ui/workspace.css"]
assert len(paths)==16
for path in paths:
    response=client.get(path)
    assert response.status_code==200 and response.mimetype in ("text/css","text/javascript","application/javascript"), path
print("Assets OK",len(paths))

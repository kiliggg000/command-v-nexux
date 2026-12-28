"""TEST ONLY · planning desk."""
from 啟動採購與追單工作台 import app

def test_receipts():
    client=app.test_client()
    rows=client.get('/check').json['links']
    assert len(rows)==16
    for r in rows:
        assert r['ordered']<=r['depart']<=r['receipts'][0]['date']
        assert r['Units']==sum(a['qty'] for a in r['receipts'])
    assert {r['PO'] for r in rows if r['Container']=='D0K1'}=={'D01','D02'}

def test_comparison():
    client=app.test_client()
    assert client.get('/').status_code==200
    assert client.post('/plan',json={}).json['plans'][0]['cost']==213
    assert len(client.get('/check').json['modes'][0]['orders'])==9

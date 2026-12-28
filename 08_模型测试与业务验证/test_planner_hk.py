"""TEST ONLY decision desk regression."""

from planner_hk import plans, app


def test_options():
    p = plans({})["plans"]
    assert [x["cost"] for x in p] == [213, 243, 233, 467]
    assert [x["late"] for x in p][:2] == [26, 0]
    for x in p:
        assert x["cost"] == sum(x["fees"])
        assert sum(l[3] for b in x["bins"] for l in b["slots"]) == sum(
            i["cases"] for i in x["items"]
        )


def test_input():
    assert len(plans({"mix": False})["plans"][0]["bins"]) == 3
    assert plans({"early": True})["plans"][0]["late"] == 0
    assert not plans({"items": {"A": {"stock": 0}}})["plans"][0]["safe"]
    assert not plans({"items": {k: {"stock": 200} for k in "ABC"}})["plans"][0]["bins"]


def test_hk():
    c = app.test_client()
    assert c.get("/").status_code == 200
    assert len(c.get("/check").json["links"]) == 16
    assert c.post("/plan", json={"weeks": 50}).status_code == 400

from pathlib import Path
from streamlit.testing.v1 import AppTest


import os
import pytest
from 讀取授權銷量工作簿 import SOURCE

@pytest.mark.skipif(not SOURCE.exists() or not os.getenv("DEMO_SKU"), reason="需要獲授權的工作簿及 DEMO_SKU")
def test_app():
    sku = os.environ["DEMO_SKU"]
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "07_互動決策工作台" / "初版海運補貨工作台.py"), default_timeout=45).run()
    assert not app.exception
    app.checkbox(key="mix").check().run()
    assert app.button[0].disabled
    app.checkbox(key=sku + "edit").check().run()
    qty = sku + "qty"
    app.number_input(key=qty).set_value(100).run()
    assert app.button[0].disabled
    app.text_input(key=sku + "why").set_value("模拟拆单").run()
    assert not app.button[0].disabled
    app.button[0].click().run()
    assert app.success
    app.number_input(key=qty).set_value(901).run()
    assert app.button[0].disabled and not app.exception and not app.success

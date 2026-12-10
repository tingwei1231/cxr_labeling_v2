from pathlib import Path

import pytest

from main import demo

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest


def test_operator_views(tmp_path, monkeypatch):
    monkeypatch.setenv("CLINICAL_WORK", str(tmp_path))
    job = demo(tmp_path)
    app_file = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(str(app_file)).run()
    assert not app.exception
    app.sidebar.radio[0].set_value("結果與匯出").run()
    assert not app.exception
    assert app.selectbox[0].value == job
    assert len(app.dataframe[0].value) == 6
    next(button for button in app.button if button.label == "建立匯出快照").click().run()
    assert not app.exception
    assert len(list((tmp_path / "exports").glob("*.csv"))) == 1

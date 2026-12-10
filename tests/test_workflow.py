from main import demo
from storage import Store


def test_demo(tmp_path):
    job = demo(tmp_path)
    store = Store(tmp_path)
    assert store.job(job)["status"] == "COMPLETED"
    rows = list(store.results(job))
    assert len(rows) == 6
    assert [row["label"] for row in rows if row["finding_id"] == "alpha"] == [
        "POSITIVE", "NEGATIVE", "UNCERTAIN", "NOT_MENTIONED", None, "POSITIVE"
    ]
    assert rows[0]["evidence"][0]["start"] == 10
    assert len({(r["report_id"], r["finding_id"]) for r in rows}) == len(rows)

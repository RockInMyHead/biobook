"""Consumption ledger through real forms against a temporary demo."""
import csv
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class ConsumableLedgerTests(unittest.TestCase):
    def test_isolated_movements(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, BASE_PATH="/demo", LABJOURNAL_DEMO="1",
                       NOTEBOOKS_PATH=str(Path(tmp, "notebooks")), EXPERIMENT_FILES_DIR=str(Path(tmp, "files")),
                       TG_BOT_TOKEN="", PYTHONPATH=os.pathsep.join([str(Path(__file__).resolve().parents[1]),
                                                                   os.environ.get("PYTHONPATH", "")]))
            run = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--check"],
                                 cwd=tmp, env=env, capture_output=True, timeout=60, text=True)
            self.assertEqual(0, run.returncode, run.stderr[-2500:])


def run_tests():
    from fastapi.testclient import TestClient
    from bs4 import BeautifulSoup
    import app
    from services import consumable_ledger

    owner, visitor = [TestClient(app.app, base_url="https://testserver") for _ in range(2)]
    users = [c.get("/demo/dashboard").url.params["user"] for c in (owner, visitor)]
    with app.SessionLocal() as db:
        item = db.query(app.ConsumableDB).filter_by(user_id=users[0]).first().id
        exp, foreign = [db.query(app.ExperimentDB).filter_by(user_id=user).first().id for user in users]
    api = "/demo/api/consumables/" + item
    card = "/demo/inventory/consumable/" + item
    url = card + "/movements"
    assert url in owner.get(card).text
    assert url in owner.get("/demo/reagents?tab=consumables").text
    assert visitor.get(url).status_code == visitor.get(url + ".csv").status_code == 404

    def form():
        page = BeautifulSoup(owner.get(url).content, "html.parser")
        return {t["name"]: t["value"] for t in page.select(".cl input[type=hidden]")}

    def balance():
        with app.SessionLocal() as db:
            return db.get(app.ConsumableDB, item).amount

    data = dict(form(), reason="Накладная", operation="receipt", quantity="2,50")
    assert visitor.post(url, data=data).status_code == 404
    assert owner.post(url, data=dict(data, token="wrong")).status_code == 403
    assert owner.post(url, data=data).status_code == 200 and balance() == "52.5"
    assert owner.post(url, data=data).status_code == 200 and balance() == "52.5"
    assert owner.post(url, data=dict(data, quantity="3")).status_code == 409
    data = dict(form(), reason="=formula", operation="writeoff", quantity="2.5", exp_id=exp)
    assert owner.post(url, data=dict(data, exp_id=foreign)).status_code == 404
    assert owner.post(url, data=dict(data, reason="  ")).status_code == 422
    for bad in ("-10", "0", "nan", "0,000000001"):
        assert owner.post(url, data=dict(data, quantity=bad)).status_code == 422
    fail = owner.post(url, data=dict(data, quantity="53"))
    assert fail.status_code == 409 and "52.5" in fail.text and balance() == "52.5"
    assert owner.post(url, data=data).status_code == 200 and balance() == "50"
    rows = list(csv.reader(io.StringIO(owner.get(url + ".csv").content.decode("utf-8-sig")), delimiter=";"))
    assert len(rows) == 3 and rows[1][7:10] == ["52.5", "50", "'=formula"]
    assert rows[1][-1] == exp and rows[1][2] == users[0]
    assert owner.put(api, json={"amount": "41"}).status_code == 409
    assert owner.put(api, json={"unit": "кг"}).status_code == 409
    assert owner.put(api, json={"amount": "50", "name": "Обновление"}).status_code == 200
    assert owner.post("/demo/api/consumables", json={"amount": "-1"}).status_code == 422
    assert owner.delete(api).status_code == 200
    with app.SessionLocal() as db:
        assert db.query(consumable_ledger.Movement).filter_by(item_id=item).count() == 0


if __name__ == "__main__" and "--check" in sys.argv:
    run_tests()

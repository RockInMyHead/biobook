"""Equipment reports and fault handling, isolated from the real demo database."""
import csv
from datetime import datetime, timedelta
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


class EquipmentTests(unittest.TestCase):
    def test_equipment_flow(self):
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
    import app
    owner, operator, visitor = [TestClient(app.app, base_url="https://testserver") for _ in range(3)]
    users = [c.get("/demo/dashboard").url.params["user"] for c in (owner, operator, visitor)]
    with app.SessionLocal() as db:
        db.add(app.FriendDB(user_id=users[0], friend_id=users[1], status="accepted"))
        db.commit()
    assert owner.get("/demo/equipment-reports").status_code == 200
    with app.SessionLocal() as db:
        centrifuge = db.query(app.EquipmentDB).filter_by(name="Центрифуга Ц-03", owner_id=users[0]).one()
        ticket = db.query(app.EquipmentRepairDB).filter_by(equipment_id=centrifuge.id, resolved_at=None).one()
        linked = db.query(app.ProjectTaskDB).filter_by(instrument_ref=centrifuge.id, category="Ремонт").one()
        seeded_path = f"/demo/api/projects/{linked.project_id}/tasks/{linked.id}"
        centrifuge_id, ticket_id = centrifuge.id, ticket.id
    assert owner.put(seeded_path, json={"status":"Выполнено"}).status_code == 200
    with app.SessionLocal() as db:
        assert db.get(app.EquipmentRepairDB, ticket_id).resolved_at
        assert db.get(app.EquipmentDB, centrifuge_id).status == "available"
    eq = "/demo/api/equipment"
    device = owner.post(eq + "/add", json={"name":"Test station"}).json()["id"]
    card = "/demo/inventory/equipment/" + device
    assert operator.post(card + "/edit", data={"name":"Bad"}).status_code == 404
    assert owner.post(card + "/edit", data={"name":"Test instrument"}).status_code == 200
    now = datetime.fromisoformat("2024-01-01T23:30:00+03:00")
    def at(minutes):
        return patch.object(app, "_operation_timestamp", return_value=now + timedelta(minutes=minutes))
    fields = {"analysis":"Analysis 7", "molecule":"ABC", "protocol":"S-401",
              "method":"Test method", "column_name":"K-2", "tags":"Test, Test, Sample A"}
    with at(0):
        assert operator.post(card+"/runs/start", data=dict(fields,tags="x"*61)).status_code == 422
        opened = operator.post(card+"/runs/start", data=fields)
        assert "S-401" in opened.text and "K-2" in opened.text and "data-equipment-alerts" in opened.text
        assert owner.post(card+"/runs/start", data=fields).status_code == 409
        with app.SessionLocal() as db:
            rid = app._active_equipment_run(db,device).id
    for client, a, b in ((operator, 1, 0), (owner, 0, 1)):
        blocked = client.post("/demo/api/friends/remove", json={"user_id":users[a],"friend_id":users[b]})
        assert blocked.status_code == 409 and "завершить сеанс" in blocked.json()["error"]
    with at(15):
        issue = {"description":"Fault", "log_entry":"Sensor error <slow>", "error_code":"E-40"}
        result = owner.post(card+"/repairs", data=issue)
        assert "E-40" in result.text and "Sensor error &lt;slow&gt;" in result.text
        assert owner.post(card+"/repairs", data=issue).status_code == 409
        assert not visitor.get(eq+"/alerts").json()["alerts"]
        warning, = operator.get(eq+"/alerts").json()["alerts"]
        assert "E-40" in warning["message"] and "Sensor error" in warning["message"]
        seen = eq+"/alerts/"+str(warning["id"])+"/ack"
        assert visitor.post(seen).status_code == 404
        assert operator.post(seen).status_code == 200
        assert not operator.get(eq+"/alerts").json()["alerts"]
        with app.SessionLocal() as db:
            task = db.query(app.ProjectTaskDB).filter_by(title="Ремонт · Test instrument").one()
            assert task.assignee == users[0] and task.status == "Открыто"
            task_id = task.id
            project = "/demo/api/projects/" + task.project_id
            task_url = project + "/tasks/" + task_id
            repair_id = db.query(app.EquipmentRepairDB).filter_by(equipment_id=device).one().id
        assert owner.delete(task_url).status_code == 409
        assert owner.delete(project).status_code == 409
    snapshot = dict(start="2024-01-01", end="2024-01-02", equipment=device,
                    as_of=(now + timedelta(minutes=45)).isoformat())
    with at(45):
        before = owner.get("/demo/equipment-reports.csv", params=snapshot).content
        audit = owner.get("/demo/equipment-events.csv", params=snapshot).content
    with at(60):
        assert operator.post(card + "/runs/" + rid + "/finish", data={"result":"=2+2"}).status_code == 200
        assert owner.post(card + "/runs/start").status_code == 409
        resolve = card + "/repairs/" + repair_id + "/resolve"
        assert operator.post(resolve).status_code == 404
        assert owner.post(resolve).status_code == 200
        with app.SessionLocal() as db:
            assert db.get(app.ProjectTaskDB, task_id).status == "Завершено"
        assert owner.put(task_url, json={"status":"В работе"}).status_code == 409
        assert owner.post(eq+"/delete", json={"id":device}).status_code == 409
    params = dict(start="2024-01-02", end="2024-01-02", equipment=device, tag="test", search="s-401")
    path = "/demo/equipment-reports"
    def rows(client=owner, **overrides):
        response = client.get(path + ".csv", params=dict(params,**overrides))
        assert response.status_code == 200
        return list(csv.DictReader(StringIO(response.content.decode("utf-8-sig")), delimiter=";"))
    assert visitor.get(path+".csv", params=params).status_code == 404
    assert visitor.get("/demo/equipment-events.csv", params=params).status_code == 404
    assert "K-2" in owner.get(path, params=params).text
    assert owner.get(path+".csv", params=snapshot).content == before
    assert owner.get("/demo/equipment-events.csv", params=snapshot).content == audit
    during, = rows(**snapshot)
    assert during["Секунды"] == "2700" and during["Результат"] == "" and during["Статус"] == "Идёт"
    assert not rows(as_of=(now - timedelta(minutes=1)).isoformat(), start="2024-01-01")
    snap_html = owner.get(path, params=snapshot).text
    assert "Ремонт 0,50 ч" in snap_html and "Ремонт завершён" not in snap_html
    first, = rows()
    assert first["Секунды"] == "1800" and first["Часы"] == "0,5000"
    assert first["Результат"] == "'=2+2" and first["Анализ"] == "Analysis 7"
    assert first["Метки"] == "Test, Sample A"
    assert first["Молекула"] == "ABC" and first["Метод"] == "Test method"
    assert rows(operator) == [first]
    assert not rows(tag="Sample") and not rows(search="missing")
    assert rows(start="2024-01-01")[0]["Секунды"] == "3600"
    events = owner.get("/demo/equipment-events.csv", params=dict(params,start="2024-01-01")).text
    assert "Ремонт завершён" in events and "E-40" in events
    assert owner.get(path, params=dict(params,start="2024-01-03")).status_code == 422
    with at(90):
        assert operator.post(card+"/repairs", data={"description":"New breakdown"}).status_code == 200
        with app.SessionLocal() as db:
            ticket = db.query(app.EquipmentRepairDB).filter_by(equipment_id=device, resolved_at=None).one()
            aid = ticket.id
            task = db.query(app.ProjectTaskDB).filter_by(instrument_ref=device, status="Открыто").one()
            assert project == "/demo/api/projects/" + task.project_id
            task_url = project + "/tasks/" + task.id
            db.add(app.ProjectMemberDB(project_id=task.project_id, username=users[1]))
            db.commit()
        assert operator.put(task_url, json={"status":"Выполнено"}).status_code == 403
        assert owner.put(task_url, json={"status":"Выполнено"}).status_code == 200
        with app.SessionLocal() as db:
            assert db.get(app.EquipmentRepairDB, aid).resolved_at
            assert db.get(app.EquipmentDB, device).status == "available"


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        run_tests()
    else:
        unittest.main()

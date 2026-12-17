"""Integration checks with a temporary demo database, including access isolation."""
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class LabScheduleTests(unittest.TestCase):
    def test_calendar_and_tempo(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, BASE_PATH='/demo', LABJOURNAL_DEMO='1',
                       NOTEBOOKS_PATH=str(Path(tmp, 'notebooks')), EXPERIMENT_FILES_DIR=str(Path(tmp, 'files')),
                       TG_BOT_TOKEN='', PYTHONPATH=os.pathsep.join([str(Path(__file__).resolve().parents[1]),
                                                                   os.environ.get('PYTHONPATH', '')]))
            result = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--check'],
                                    cwd=tmp, env=env, capture_output=True, timeout=60, text=True)
            self.assertEqual(0, result.returncode, result.stderr[-2500:])


def check():
    from fastapi.testclient import TestClient
    from bs4 import BeautifulSoup
    import app

    owner, stranger = [TestClient(app.app, base_url="https://testserver") for _ in range(2)]
    users = [c.get('/demo/dashboard').url.params['user'] for c in (owner, stranger)]
    url = '/demo/lab-schedule'
    shifts = url + '/shifts'
    with app.SessionLocal() as db:
        projects = [p.id for p in app._projects_for_user(db, users[0]).all()]
        for n, pid in enumerate(projects[:2]):
            task = db.query(app.ProjectTaskDB).filter_by(project_id=pid).first()
            db.add(app.ProjectWorklogDB(project_id=pid, task_id=task.id, author='Тест', seconds=1800*(n+1),
                                        worked_on='2024-01-08'))
        device = db.query(app.EquipmentDB).filter_by(owner_id=users[0]).first()
        db.add(app.EquipmentRunDB(equipment_id=device.id, operator=users[0],
                                  started_at='2023-12-31T23:45:00+03:00', finished_at='2024-01-01T00:15:00+03:00'))
        db.commit()

    form = dict(day='2024-01-08', person='Тест', start='08:30', end='17:00', project=projects[0])
    assert owner.post(shifts, data=dict(form, end='07:00')).status_code == 422
    response = owner.post(shifts, data=form)
    assert response.status_code == 200
    events = json.loads(BeautifulSoup(response.content, 'html.parser').select_one('#ls-data').string)
    shift = next(e for e in events if e['kind'] == 'shift')
    assert shift['hours'] == '08:30–17:00'
    assert next(e for e in events if e['kind'] == 'run')['seconds'] == 900
    form.update(shift=shift['shift'], start='09:15')
    assert stranger.post(shifts, data=form).status_code == 404
    assert stranger.get(url, params={'project': projects[0]}).status_code == 404
    assert '09:15' in owner.post(shifts, data=form).text
    assert shift['shift'] not in owner.post(shifts, data=dict(form, delete='1')).text
    assert owner.get(url, params={'month': '2024-13'}).status_code == 422

    # A contact sees equipment availability, never a third party's identity or work.
    operator = TestClient(app.app, base_url="https://testserver")
    actor = operator.get('/demo/dashboard').url.params['user']
    with app.SessionLocal() as db:
        db.add(app.FriendDB(user_id=users[0], friend_id=actor, status='accepted'))
        db.add(app.FriendDB(user_id=users[1], friend_id=users[0], status='accepted'))
        item = db.query(app.ProjectTaskDB).filter_by(project_id=projects[0]).first()
        item.start_date = item.end_date = '2024-01-11'
        task_id = item.id
        meter, offline = [e.id for e in db.query(app.EquipmentDB).filter_by(owner_id=users[0]).limit(2)]
        db.add(app.EquipmentRunDB(equipment_id=meter, operator=actor, analysis='Private assay',
                                  started_at='2024-01-11T09:30:00+03:00'))
        db.add(app.EquipmentRepairDB(equipment_id=offline, assignee=actor, reported_by=actor,
                                     created_at='2024-01-12T10:35:00+03:00', description='Private repair'))
        db.add(app.EquipmentBookingDB(equipment_id=meter, user_id=actor, status='approved',
                                      start_date='2024-01-11', end_date='2024-01-12'))
        db.commit()

    def schedule(client):
        html = client.get(url, params={'month': '2024-01'})
        assert html.status_code == 200
        return html.text, json.loads(BeautifulSoup(html.content, 'html.parser').select_one('#ls-data').string)

    html, events = schedule(stranger)
    assert 'Private assay' not in html and 'Private repair' not in html and actor not in html
    run = next(e for e in events if e['kind'] == 'run' and e['device'] == meter)
    repair = next(e for e in events if e['kind'] == 'repair' and e['device'] == offline)
    assert run['status'] == 'Занято' and '09:30' in run['hours'] and not run['person']
    assert repair['status'] == 'На ремонте' and '10:35' in repair['hours'] and not repair['person']
    for client in (owner, operator):
        html, events = schedule(client)
        assert any(e.get('status') == 'Private assay' and e['person'] == actor for e in events)
    _, events = schedule(owner)
    assert any(e.get('status') == 'Private repair' for e in events)
    assert any(e['kind'] == 'task' and e['url'] == f'/demo/projects?project={projects[0]}&task={task_id}'
               for e in events)

    params = dict(tab='tempo', author='Тест', group='author', start='2024-01-08', end='2024-01-08', norm=6)
    html = owner.get(url, params=params)
    assert '25%' in html.text and '1,5 ч' in html.text
    report = owner.get(url, params=dict(params, export='csv'))
    rows = list(csv.reader(io.StringIO(report.content.decode('utf-8-sig')), delimiter=';'))
    assert len(rows) == 4 and rows[-1][-4:] == ['5400', '1,5000', '6,0000', '25,0000']
    assert stranger.get(url, params=dict(params, export='csv', project=projects[0])).status_code == 404
    assert owner.get(url, params=dict(params, norm=0)).status_code == 422
    assert owner.get(url, params=dict(params, end='2024-01-07')).status_code == 422
    weekend = owner.get(url, params=dict(params, start='2024-01-06', end='2024-01-07'))
    assert 'нет будних дней' in weekend.text


if __name__ == '__main__':
    if sys.argv[1:] == ['--check']:
        check()
    else:
        unittest.main()

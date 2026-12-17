"""Public demo analytics, checked against the fictional seed and live board edits."""
import csv
from datetime import timedelta
from decimal import Decimal
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class LabReportTests(unittest.TestCase):
    def test_isolated_analytics_and_live_edits(self):
        # App setup binds SQLite and file storage to cwd when importing the module.
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, BASE_PATH='/demo', LABJOURNAL_DEMO='1',
                       NOTEBOOKS_PATH=str(Path(tmp, 'notebooks')), EXPERIMENT_FILES_DIR=str(Path(tmp, 'files')),
                       TG_BOT_TOKEN='', PYTHONPATH=os.pathsep.join([str(Path(__file__).resolve().parents[1]),
                                                                   os.environ.get('PYTHONPATH', '')]))
            result = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--check'],
                                    cwd=tmp, env=env, capture_output=True, timeout=90, text=True)
            self.assertEqual(0, result.returncode, result.stderr[-3500:])


def number(value):
    return Decimal(value.replace(',', '.')) if value else None


def check():
    from fastapi.testclient import TestClient
    from bs4 import BeautifulSoup
    import app

    owner, stranger = [TestClient(app.app, base_url="https://testserver") for _ in range(2)]
    url = '/demo/analytics'
    assert owner.get(url+'?project=private', follow_redirects=False).status_code == 302
    landing = owner.get(url+'?report=control')
    assert landing.status_code == 200 and landing.url.params['report'] == 'control'
    user = landing.url.params['user']
    assert stranger.get('/demo/dashboard').status_code == 200
    with app.SessionLocal() as db:
        project = db.query(app.ProjectDB).filter_by(name='Анализ образцов', user_id=user).one().id
        key = db.query(app.JiraTaskLinkDB).filter_by(project_id=project, issue_key='LAB-102').one().task_id

    today = app._operation_timestamp().date()
    def day(delta):
        return (today + timedelta(days=delta)).isoformat()

    def request(report, **filters):
        params = dict(project=project, report=report, start=day(-29), end=day(0))
        params.update(filters)
        return owner.get(url, params=params)

    def download(report, **filters):
        response = request(report, export='csv', **filters)
        assert response.status_code == 200, (report, response.text[:100])
        assert response.headers['content-type'].startswith('text/csv')
        assert 'no-store' in response.headers['cache-control']
        assert response.content.startswith(b'\xef\xbb\xbf')
        return list(csv.reader(io.StringIO(response.content.decode('utf-8-sig')), delimiter=';'))

    # All twelve views must render a chart, a drilldown and the exact tabular CSV content.
    reports = ('flow', 'control', 'groups', 'pie', 'resolution', 'since', 'recent',
               'age', 'balance', 'tracking', 'load', 'release')
    rows = {}
    for report in reports:
        response = request(report)
        assert response.status_code == 200, report
        assert 'no-store' in response.headers['cache-control']
        soup = BeautifulSoup(response.content, 'html.parser')
        assert not soup.select('.ar-foot, .ar-panel > p'), report
        chart = json.loads(soup.select_one('#ar-data').string)
        assert chart['labels'] and chart['series'], report
        assert all(len(s[1]) == len(chart['labels']) for s in chart['series']), report
        assert len(soup.select('#ar-choose option')) >= len(reports)
        assert soup.select_one('#ar-issues tbody a')['href'].startswith('/demo/projects?')
        csv_rows = download(report)
        visible = [[c.get_text(strip=True) for c in r.select('th,td')] for r in soup.select_one('.ar-table').select('tr')]
        assert len(csv_rows) == len(visible), (report, len(csv_rows), len(visible))
        for exported, shown in zip(csv_rows, visible):
            assert len(exported) == len(shown) == len(csv_rows[0])
            for raw, text in zip(exported, shown):
                if raw != text and not (raw == '' and text == '—'):
                    assert number(raw) == number(text), (report, raw, text)
        rows[report] = csv_rows[1:]
        for export in ('', 'csv'):
            foreign = stranger.get(url, params=dict(project=project, report=report, export=export))
            assert foreign.status_code == 404, (report, export)

    assert len(rows['flow']) == 30
    assert rows['flow'][0][1:] == ['1', '0', '0', '1', '0']
    assert rows['flow'][-1][1:] == ['2', '2', '2', '2', '7']
    assert rows['pie'] == rows['groups']
    assert {r[0]: int(r[1]) for r in rows['groups']} == {
        'Выполнено': 7, 'Список задач': 2, 'В работе': 2, 'На паузе': 2, 'Проверка': 2}
    assert sorted(int(r[1]) for r in download('pie', group='version')[1:]) == [7, 8]
    assert sum(int(r[1]) for r in rows['since']) == 13
    for field, expected in [('start', 13), ('due', 8), ('changed', 15), ('closed', 7)]:
        assert sum(int(r[1]) for r in download('since', field=field)[1:]) == expected, field
    for field in ('category', 'status', 'version', 'priority', 'project', 'assignee'):
        groups = download('groups', group=field)[1:]
        assert sum(int(row[1]) for row in groups) == 15
        assert abs(sum(number(row[2]) for row in groups) - 100) < Decimal('0.1')
    assert sum(int(r[1]) for r in download('groups', project='', group='project')[1:]) == 26
    assert len(download('groups', assignee='Нет такого сотрудника')) == 1
    assert sum(int(r[1]) for r in rows['recent']) == 7
    assert sum(int(r[2]) for r in rows['recent']) == 6
    # Open items existed before the reporting period. Their age is measured from observation.
    assert number(rows['age'][0][1]) == Decimal('5.125') and rows['age'][0][2] == '2'
    assert sum(int(r[1]) for r in rows['balance']) == 13
    assert sum(int(r[2]) for r in rows['balance']) == 9
    # Re-opening creates a second cycle. Pauses contribute no active time.
    assert [number(r[3]) for r in rows['control'] if r[1] == 'LAB-115'] == [27, 51]
    assert [number(r[3]) for r in rows['control'] if r[1] == 'LAB-110'] == [124]
    assert sum(int(r[2]) for r in rows['resolution']) == 7
    assert number(rows['resolution'][1][1]) == Decimal('6.167')
    assert sum(int(r[2]) for r in rows['load']) == len(rows['release']) == 8
    assert next(r for r in rows['load'] if r[0] == 'Не назначен')[3:] == ['1', '']
    assert {r[2] for r in download('release', version='Серия 02', assignee='Анна Орлова')[1:]} == {
        'LAB-102', 'LAB-114'}
    assert len(download('tracking', assignee='__none__')) == 2

    for filters in (dict(start=day(1)), dict(end=day(1)), dict(start=day(-366)), dict(start='oops'),
                    dict(export='pdf'), dict(field='no-date'), dict(group='no-group')):
        assert request('flow', **filters).status_code == 422, filters
    assert request('unknown').status_code == 422

    def tracking(**filters):
        row = next(r for r in download('tracking', **filters) if r[0] == 'LAB-102')
        return [number(v) for v in row[2:7]]

    # Actual hours during the selected period and cumulative hours have separate meanings.
    assert tracking(start=day(0)) == [5, 0, 1.5, 3.5, 5]
    api = '/demo/api/projects/' + project
    task = api + '/tasks/' + key
    log = dict(task_id=key, minutes=30, date=day(0))
    assert stranger.post(api + '/worklogs', json=log).status_code == 404
    assert stranger.put(task, json={'status': 'Выполнено'}).status_code == 404
    assert owner.post(api + '/worklogs', json=log).status_code == 201
    assert tracking(start=day(0)) == [5, 0.5, 2, 3, 5]
    assert owner.put(task, json={'remaining_minutes': 45}).status_code == 200
    assert tracking() == [5, 2, 2, 0.75, 2.75]
    assert owner.put(task, json={'status': 'Выполнено'}).status_code == 200
    assert tracking() == [5, 2, 2, 0, 2]
    assert download('flow')[-1][1:] == ['2', '1', '2', '2', '8']
    assert download('flow', end=day(-1))[-1][1:] == rows['flow'][-2][1:]
    assert download('balance')[-1][2] == '1'
    assert 'LAB-102' not in {r[2] for r in download('release')[1:]}
    assert 'LAB-102' in {r[2] for r in download('release', end=day(-1))[1:]}

    # File sync should keep Jira timestamps separate from first observed status.
    csv_file = ('Issue key,Summary,Assignee,Status,Created,Fix Version/s,Original Estimate,Remaining Estimate\n'
                f'EX-22,Sample,,In Progress,{day(-10)}T01:00:00+03:00,Import,7200,1800\n')
    def send(data):
        response = owner.post(api+'/jira/import',files={'file':('tasks.csv',data.encode(),'text/csv')})
        assert response.status_code == 200
        return response.json()
    assert send(csv_file)['created'] == 1
    assert send(csv_file)['unchanged'] == 1
    assert send(csv_file.replace('1800','3600'))['updated'] == 1
    filters = {'version':'Import'}
    actual = download('tracking',**filters)[1]
    assert list(map(number,actual[2:7])) == [2,0,0,1,1], actual
    assert [r[:2] for r in download('balance',**filters)[1:] if r[1] != '0'] == [[day(-10),'1']]
    assert download('flow',**filters)[-2][1:] == ['0']*5
    assert download('flow',**filters)[-1][1:] == ['0','1','0','0','0']
    assert number(download('age',**filters)[-1][1]) > 9
    with app.SessionLocal() as db:
        db.add(app.ProjectTaskDB(project_id=project, title='Legacy',release_name='No history'))
        db.commit()
    assert download('flow',version='No history')[-1][1:] == ['1','0','0','0','0']
    assert not any(int(r[1]) for r in download('balance',version='No history')[1:])


if __name__ == '__main__':
    if sys.argv[1:] == ['--check']:
        check()
    else:
        unittest.main()

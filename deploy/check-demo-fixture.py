"""One-off verification. Only aggregate counts of fictional data leave the host."""
import hashlib
import re
import sqlite3

import sys
import contextlib
import os
import subprocess
import tempfile
from pathlib import Path

PATH = '/var/lib/biobook-demo/data/db.sqlite'

def find(db, target):
    name = target.split(':')[0]
    row = db.execute("select username, demo_examples from users where username=?", (name,)).fetchone()
    if not row:
        return name, False
    if not row[1]:
        raise SystemExit('DEMO_NAME_IN_USE')
    return row

def counts(db, user):
    def n(sql):
        return db.execute(sql, (user,)).fetchone()[0]
    return dict(
        projects=n("select count(*) from projects where user_id=? and name in ('Анализ образцов','Контроль качества','Ремонт оборудования')"),
        tasks=n("select count(distinct t.task_id) from project_task_transitions t join projects p on t.project_id=p.id where p.user_id=? and t.source='demo'"),
        worklogs=n("select count(*) from project_worklogs w join projects p on p.id=w.project_id where p.user_id=? and exists(select 1 from project_task_transitions t where t.task_id=w.task_id and t.source='demo')"),
        series=n("select count(*) from experiments where user_id=? and name in ('Контроль · серия A','Образец · серия B','Образец · серия C')"),
        devices=n("select count(*) from equipment where owner_id=? and name in ('Спектрофотометр СФ-01','Хроматограф ВЭЖХ-02','Центрифуга Ц-03')"),
        repairs=n("select count(*) from equipment_activity a join equipment e on e.id=a.equipment_id where e.owner_id=? and e.name='Центрифуга Ц-03' and a.task_id is not null"),
        reagents=n("select count(*) from reagents where user_id=? and name='Стандартный раствор № 1' and supplier='ЛабСнаб · демо'"),
        consumables=n("select count(*) from consumables where user_id=? and name='Кюветы одноразовые'"),
    )

EXPECTED = dict(projects=3, tasks=25, worklogs=28, series=3, devices=3, repairs=1, reagents=1, consumables=1)


def verify(db, target):
    owner, ready = find(db, target)
    totals = counts(db, owner)
    if not ready or totals != EXPECTED:
        raise SystemExit('DEMO_INCOMPLETE')
    def one(sql):
        return db.execute(sql, (owner,)).fetchone()[0]
    scope = """ from projects p join project_tasks t on t.project_id=p.id
        where p.user_id=? and exists(select 1 from project_task_transitions h
        where h.task_id=t.id and h.source='demo')"""
    details = dict(
        keys=one("select count(distinct issue_key) from jira_task_links where task_id in (select t.id"+scope+")"),
        seconds=one("select sum(seconds) from project_worklogs where task_id in (select t.id"+scope+")"),
        transitions=one("select count(*) from project_task_transitions where task_id in (select t.id"+scope+")"),
        shifts=one("select count(*) from lab_shifts where project_id in (select distinct p.id"+scope+")"),
        sessions=one("""select count(*) from equipment_runs r join equipment e on r.equipment_id=e.id
            where e.owner_id=? and e.name in ('Спектрофотометр СФ-01','Хроматограф ВЭЖХ-02','Центрифуга Ц-03')"""),
        notes=one("""select count(*) from node_notes n join experiments e on e.id=n.exp_id where e.user_id=?
            and e.name in ('Контроль · серия A','Образец · серия B','Образец · серия C')
            and n.node_id='results' and instr(n.notes_html,'Концентрация, мг/л')>0
            and instr(n.notes_html,'ЛабСнаб')>0"""),
        repair_task=one("""select count(*) from equipment_activity a join equipment e on a.equipment_id=e.id
            join project_tasks t on t.id=a.task_id and t.project_id=a.project_id
            where e.owner_id=? and e.name='Центрифуга Ц-03'"""))
    if (details['keys'],details['seconds'],details['transitions'],details['sessions'],details['notes'],
            details['repair_task']) != (25,205200,85,9,3,1) or details['shifts'] < 15:
        raise SystemExit('DEMO_DETAILS_INVALID')
    return totals, details


def seed(web, target):
    # Load the exact deployed generator in a private directory. Application startup
    # migrations therefore never see the service database. Only the data session does.
    sys.path.insert(0,web)
    os.environ.update(BASE_PATH='/demo',LABJOURNAL_DEMO='1',SITE_ORIGIN='https://labjournal.tech',
                      DAILY_REPORT_ENABLED='0', NOTEBOOKS_PATH='data/notebooks', EXPERIMENT_FILES_DIR='data/files')
    with tempfile.TemporaryDirectory() as work:
        os.chdir(work)
        with open(os.devnull,'w') as quiet, contextlib.redirect_stdout(quiet):
            import app
        live = app.create_engine('sqlite:///file:'+PATH+'?mode=rw&uri=true', hide_parameters=True)
        with app.SessionLocal(bind=live) as db:
            conn = db.connection()
            conn.exec_driver_sql('BEGIN IMMEDIATE')
            raw = conn.connection
            owner, ready = find(raw,target)
            if not ready:
                if any(counts(raw,owner).values()):
                    raise SystemExit('DEMO_PARTIAL_DATA')
                password=target.split(':')[1]
                if app.new_password_error(password):
                    raise SystemExit('DEMO_PASSWORD_INVALID')
                profile=app.UserDB(username=owner, display_name='Демо лаборатория',
                                   auth_provider='demo', password=app.hash_password(password))
                db.add(profile)
                db.flush()
                app.demo_workspace.populate(app,db,owner)
                db.flush()
            verify(raw,target)
            db.commit()
        live.dispose()
        os.chdir('/tmp')


def apply(target):
    unit = 'biobook-demo'
    def prop(name):
        return subprocess.check_output(['systemctl','show','-p',name,'--value',unit],text=True).strip()
    if prop('WorkingDirectory') != '/var/lib/biobook-demo' or prop('ActiveState')!='active':
        raise SystemExit('DEMO_SERVICE_MISMATCH')
    command = prop('ExecStart')
    binary = re.search(r'path=(/[a-zA-Z0-9_./-]+/python[0-9.]*)[ ;]',command)
    web = re.search(r'--app-dir (/opt/biobook-demo-releases/[0-9a-f]{40}-[0-9]+-[0-9]+/web) ',command)
    if not binary or not web or not Path(web[1],'services/demo_workspace.py').is_file():
        raise SystemExit('DEMO_RELEASE_MISMATCH')
    pid = prop('MainPID')
    with sqlite3.connect("file:" + PATH + "?mode=ro", uri=True) as db:
        owner, ready = find(db, target)
        if ready:
            raise SystemExit('DEMO_NAME_IN_USE')
        if not ready:
            if any(counts(db,owner).values()):
                raise SystemExit('DEMO_PARTIAL_DATA')
            os.umask(0o077)
            folder=tempfile.mkdtemp(prefix='examples-',dir='/var/backups/biobook-demo')
            with sqlite3.connect(str(Path(folder)/'demo.sqlite')) as backup:
                db.backup(backup)
                if backup.execute('pragma quick_check').fetchall()!=[('ok',)]:
                    raise SystemExit('DEMO_BACKUP_INVALID')
            print('DEMO_BACKUP_OK',flush=True)
            subprocess.run(['systemd-run','--quiet','--pipe','--wait','--collect',
                '-p','User=biobook-demo','-p','DynamicUser=yes','-p','StateDirectory=biobook-demo',
                '-p','StateDirectoryMode=0700','-p','PrivateTmp=yes','-p','PrivateNetwork=yes',
                '-p','ProtectHome=yes','-p','ProtectSystem=strict','-p','UMask=0077','-p','RuntimeMaxSec=60',
                '-p','BindReadOnlyPaths='+str(Path(__file__).resolve())+':/run/lj-fixture.py',
                binary[1],'-I','-B','/run/lj-fixture.py','seed',web[1]],input=target+'\n',text=True,check=True)
    with sqlite3.connect("file:" + PATH + "?mode=ro", uri=True) as db:
        db.execute('BEGIN')
        print('DEMO_ALREADY_PRESENT' if ready else 'DEMO_EXAMPLES_SAVED',*verify(db,target))
    if prop('MainPID') != pid or prop('ActiveState') != 'active':
        raise SystemExit('DEMO_HEALTH_CHECK')
    print('DEMO_VERIFIED_NO_RESTART')


if __name__ == '__main__':
    target=sys.stdin.readline().strip()
    if not re.fullmatch('lab-[a-f0-9]{8}:[a-zA-Z0-9]{20}',target):
        raise SystemExit('DEMO_MISSING_SELECTION')
    if len(sys.argv)==3 and sys.argv[1]=='seed' and os.geteuid()!=0:
        seed(sys.argv[2],target)
    elif len(sys.argv)==1 and os.geteuid()==0:
        apply(target)
    else:
        raise SystemExit('DEMO_ROLE_MISMATCH')

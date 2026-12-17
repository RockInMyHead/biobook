"""One-off verification. Only aggregate counts of fictional data leave the host."""
import hashlib
import re
import sqlite3

import sys

PATH = '/var/lib/biobook-demo/data/db.sqlite'

def find(db, target):
    users = [row for row in db.execute(
        "select username, demo_examples from users where auth_provider='demo' and username glob 'demo-*'")
        if re.fullmatch('demo-[0-9a-f]{24}', row[0]) and hashlib.sha256(row[0].encode()).hexdigest() == target]
    if len(users) != 1:
        raise SystemExit('DEMO_TARGET_NOT_FOUND')
    return users[0]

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

if __name__ == '__main__':
    with sqlite3.connect("file:" + PATH + "?mode=ro", uri=True) as db:
        db.execute('BEGIN')
        user, ready = find(db, sys.stdin.readline().strip())
        print('DEMO_TARGET_MATCHED', 'seeded=' + str(bool(ready)), counts(db,user))

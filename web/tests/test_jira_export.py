import json
import unittest
from pathlib import Path

from services.jira import JiraError
from services.jira_export import MAX_BYTES, MAX_ISSUES, read_issues


class JiraFileTests(unittest.TestCase):
    def test_example_covers_all_board_columns(self):
        sample = Path(__file__).resolve().parents[1] / "static" / "jira-example.csv"
        rows = read_issues(sample.name, sample.read_bytes())
        self.assertFalse(any(row.error for row in rows))
        self.assertEqual(["Открыто", "В работе", "На паузе", "На проверке", "Завершено"],
                         [row.status for row in rows])

    def test_localized_export_with_repeated_comment_columns_and_quotes(self):
        data = ('\ufeffТема;Комментарий;Статус;Ключ задачи;Комментарий;Исполнитель\r\n'
                '"Сверить ""А; Б""";"Две\nстроки";Проверка; lab-53 ;;Мария Фёдорова\r\n'
                'Проверить;;Пауза 2;LAB-54;;\r\n'
                'Неверное количество полей;;В работе;LAB-55;;Евгения;!\r\n')
        valid, unknown, extra = read_issues("Задачи.CSV", data.encode())
        self.assertEqual(('Сверить "А; Б"', 'LAB-53', 'Мария Фёдорова', 'На проверке', ''),
                         (valid.title, valid.key, valid.assignee, valid.status, valid.error))
        self.assertEqual(4, unknown.row)
        self.assertIn('Пауза 2', unknown.error)
        self.assertTrue(extra.error)

    def test_jira_cloud_assignee_and_null_vs_missing(self):
        data = {"issues": [
            {"key": "FIX-1", "fields": {"summary": "First", "status": {"name": "In Review"},
                                        "assignee": {"displayName": "Анна", "accountId": "123"}}},
            {"key": "FIX-2", "fields": {"summary": "Second", "status": {"name": "To Do"}, "assignee": None}},
            {"key": "FIX-3", "fields": {"summary": "Third", "status": {"name": "Done"}}},
            {"key": "FIX-4", "fields": {"summary": "Fourth", "status": {"name": "Done"}, "assignee": {}}},
        ]}
        named, empty, missing, invalid = read_issues("jira.json", json.dumps(data).encode())
        self.assertEqual(("Анна", "На проверке", ""), (named.assignee, named.status, named.error))
        self.assertEqual(("", ""), (empty.assignee, empty.error))
        self.assertIn("assignee", missing.error)
        self.assertTrue(invalid.error)

    def test_specific_json_status_takes_precedence_over_category(self):
        category = {"key": "indeterminate"}
        data = [{"key": f"LAB-{i}", "summary": "Test", "assignee": None,
                 "status": {"name": name, "statusCategory": category}}
                for i, name in enumerate(("In Review", "On Hold", "Awaiting QA"), 1)]
        rows = read_issues("tasks.json", json.dumps(data).encode())
        self.assertEqual(["На проверке", "На паузе", "В работе"], [row.status for row in rows])

    def test_reject_empty_malformed_ambiguous_and_oversized_files(self):
        for name, data in [
            ("list.json", b'{"issues":'),
            ("list.csv", b"Key,Summary,Summary,Status,Assignee\nAA-1,test,test,New,"),
            ("list.csv", b"Key,Summary,Status,Assignee\n"),
            ("list.csv", b"Key,Summary,Status,Assignee\n" + b"AA-1,Title,Done,\n" * (MAX_ISSUES + 1)),
            ("list.json", b" " * (MAX_BYTES + 1)),
        ]:
            with self.subTest(name=name, length=len(data)), self.assertRaises(JiraError):
                read_issues(name, data)

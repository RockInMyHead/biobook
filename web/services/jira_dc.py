"""Scoped Jira Data Center transport for Lab-Journal projects."""
import datetime
import json
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx


class JiraError(Exception):
    """A Jira request failed or returned an unusable payload."""


_PROJECT_KEY = re.compile(r"[A-Z][A-Z0-9_]{1,30}")
_ISSUE_KEY = re.compile(r"[A-Z][A-Z0-9_]{1,30}-[1-9][0-9]*")


@dataclass(frozen=True)
class JiraIntegration:
    origin: str
    token: str = field(repr=False)
    project: str

    @classmethod
    def configured(cls, project_id):
        origin = os.getenv("LABJOURNAL_JIRA_URL", "").strip().rstrip("/")
        token = os.getenv("LABJOURNAL_JIRA_TOKEN", "").strip()
        try:
            mapping = json.loads(os.getenv("LABJOURNAL_JIRA_PROJECTS", "{}"))
            parsed = urlsplit(origin)
        except ValueError:
            return None
        project = mapping.get(project_id, "") if isinstance(mapping, dict) else ""
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.query or parsed.fragment or not token or not isinstance(project, str)
                or not _PROJECT_KEY.fullmatch(project)):
            return None
        return cls(origin, token, project)


class JiraClient:
    def __init__(self, integration, client):
        self.config = integration
        self.client = client

    def request(self, method, path, **kwargs):
        try:
            response = self.client.request(method, self.config.origin + path, follow_redirects=False,
                headers={"Authorization": f"Bearer {self.config.token}", "Accept": "application/json"}, **kwargs)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise JiraError("Jira недоступна или вернула ошибку. Проверьте подключение и права.") from error
        if not isinstance(payload, dict):
            raise JiraError("Jira вернула неожиданные данные.")
        return payload

    def page(self, path, rows, params=None):
        offset = 0
        for _ in range(25):
            data = self.request("GET", path, params={**(params or {}), "startAt": offset, "maxResults": 100})
            items, total = data.get(rows), data.get("total")
            if not isinstance(items, list) or not isinstance(total, int) or total < 0:
                raise JiraError("Jira вернула неполную выгрузку.")
            yield from items
            offset += len(items)
            if offset >= total:
                return
            if not items:
                break
        raise JiraError("Слишком много данных для обмена за один запрос. Сократите период.")

    def scoped_key(self, value):
        return (isinstance(value, str) and _ISSUE_KEY.fullmatch(value)
                and value.split("-", 1)[0] == self.config.project)

    def issues(self, start, end):
        after = (datetime.date.fromisoformat(end) + datetime.timedelta(days=1)).isoformat()
        jql = (f'project = "{self.config.project}" AND ('
               f'(duedate >= "{start}" AND duedate <= "{end}") OR '
               f'(updated >= "{start}" AND updated < "{after}") OR '
               f'(worklogDate >= "{start}" AND worklogDate <= "{end}")) ORDER BY key')
        return self.page("/rest/api/2/search", "issues",
                         {"jql": jql, "fields": "summary,description,assignee,status,duedate"})

    def worklogs(self, issue_key):
        if not self.scoped_key(issue_key):
            raise JiraError("Задача не относится к проекту Jira.")
        return self.page(f"/rest/api/2/issue/{issue_key}/worklog", "worklogs")

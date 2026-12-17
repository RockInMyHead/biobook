"""Scoped Jira transport for Lab-Journal projects."""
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
_CLOUD_ID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", re.IGNORECASE)
_CLOUD_HOST = re.compile(r"[a-z0-9][a-z0-9-]*\.atlassian\.net", re.IGNORECASE)


def valid_issue_key(value):
    return isinstance(value, str) and len(value) <= 64 and bool(_ISSUE_KEY.fullmatch(value))


@dataclass(frozen=True)
class JiraIntegration:
    origin: str
    token: str = field(repr=False)
    project: str
    cloud_id: str = ""
    email: str = field(default="", repr=False)

    @classmethod
    def configured(cls, project_id):
        origin = os.getenv("LABJOURNAL_JIRA_URL", "").strip().rstrip("/")
        token = os.getenv("LABJOURNAL_JIRA_TOKEN", "").strip()
        cloud_id = os.getenv("LABJOURNAL_JIRA_CLOUD_ID", "").strip()
        email = os.getenv("LABJOURNAL_JIRA_EMAIL", "").strip()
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
        if cloud_id or email or _CLOUD_HOST.fullmatch(parsed.netloc):
            if not (_CLOUD_ID.fullmatch(cloud_id) and _CLOUD_HOST.fullmatch(parsed.netloc)
                    and not parsed.path):
                return None
        return cls(origin, token, project, cloud_id, email)


class JiraClient:
    def __init__(self, integration, client):
        self.config = integration
        self.client = client

    def request(self, method, path, **kwargs):
        config = self.config
        origin = f"https://api.atlassian.com/ex/jira/{config.cloud_id}" if config.cloud_id else config.origin
        headers = {"Accept": "application/json"}
        auth = None
        if config.email:
            auth = httpx.BasicAuth(config.email, config.token)
        else:
            headers["Authorization"] = f"Bearer {config.token}"
        try:
            response = self.client.request(method, origin + path, follow_redirects=False,
                                           auth=auth, headers=headers, **kwargs)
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
        return valid_issue_key(value) and value.split("-", 1)[0] == self.config.project

    def issues(self, start, end):
        after = (datetime.date.fromisoformat(end) + datetime.timedelta(days=1)).isoformat()
        updated = f'updated >= "{start}"'
        if not self.config.cloud_id:
            updated += f' AND updated < "{after}"'
        jql = (f'project = "{self.config.project}" AND ('
               f'(duedate >= "{start}" AND duedate <= "{end}") OR '
               f'({updated}) OR '
               f'(worklogDate >= "{start}" AND worklogDate <= "{end}")) ORDER BY key')
        fields = "summary,description,assignee,status,created,duedate,fixVersions,components,timeoriginalestimate,timeestimate,priority"
        if self.config.cloud_id:
            return self.cloud_issues(jql, fields)
        return self.page("/rest/api/2/search", "issues",
                         {"jql": jql, "fields": fields})

    def cloud_issues(self, jql, fields):
        params = {"jql": jql, "fields": fields, "maxResults": 100}
        seen_tokens = set()
        for _ in range(25):
            page = self.request("GET", "/rest/api/3/search/jql", params=params)
            issues = page.get("issues")
            token = page.get("nextPageToken")
            if not isinstance(issues, list):
                break
            yield from issues
            if page.get("isLast") is True or (page.get("isLast") is not False and not token):
                return
            if not isinstance(token, str) or not token or token in seen_tokens:
                break
            seen_tokens.add(token)
            params["nextPageToken"] = token
        raise JiraError("Jira вернула неполную выгрузку задач. Сократите период.")

    def worklogs(self, issue_key):
        if not self.scoped_key(issue_key):
            raise JiraError("Задача не относится к проекту Jira.")
        version = 3 if self.config.cloud_id else 2
        return self.page(f"/rest/api/{version}/issue/{issue_key}/worklog", "worklogs")


def jira_text(value):
    """Convert Jira Cloud rich text and Data Center plain text to plain text."""
    if isinstance(value, str):
        return value
    if not isinstance(value, dict):
        return ""
    parts = []
    stack = [value]
    while stack:
        node = stack.pop()
        if isinstance(node, str):
            parts.append(node)
        elif isinstance(node, dict):
            if node.get("type") == "text" and isinstance(node.get("text"), str):
                parts.append(node["text"])
            elif node.get("type") == "hardBreak":
                parts.append("\n")
            else:
                content = node.get("content")
                if isinstance(content, list):
                    if node.get("type") in ("paragraph", "heading", "listItem", "codeBlock"):
                        stack.append("\n")
                    stack.extend(reversed(content))
    return "".join(parts).strip()

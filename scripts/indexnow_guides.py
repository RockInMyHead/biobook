"""Submit only changed, live, canonical guides. Read the site key from stdin."""
import json
import re
import sys
import xml.etree.ElementTree as ET
from contextlib import closing
from html.parser import HTMLParser
from http.client import HTTPException, HTTPSConnection
from pathlib import Path

HOST = "labjournal.tech"
ORIGIN = "https://" + HOST
HUB = ORIGIN + "/guides/"
GUIDE = re.compile(r"web/content/guides/([a-z0-9]+(?:-[a-z0-9]+)*)-body\.html")
ERRORS = (OSError, HTTPException, ValueError, ET.ParseError)


class Page(HTMLParser):
    canonical = None
    noindex = False

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if tag == "link" and data.get("rel") == "canonical":
            self.canonical = data.get("href")
        if tag == "meta" and data.get("name") == "robots":
            self.noindex |= "noindex" in data.get("content", "").lower()


def get(path):
    # No redirects, cookies or login credentials, including for the key check.
    with closing(HTTPSConnection(HOST, timeout=10)) as conn:
        conn.request("GET", path, headers={"User-Agent": "LabJournal-IndexNowBot/1.0"})
        with conn.getresponse() as response:
            if response.status != 200:
                raise ValueError("URL unavailable")
            if path.startswith("/guides/") and "noindex" in response.getheader("X-Robots-Tag", "").lower():
                raise ValueError("URL unavailable for indexing")
            return response.read()


def verified(url):
    try:
        page = Page()
        page.feed(get(url[len(ORIGIN):]).decode("utf-8"))
        if page.canonical == url and not page.noindex:
            print(f"Verified {url}")
            return True
    except ERRORS:
        pass
    print(f"::warning::Skipping unavailable or noncanonical page {url}")
    return False


def notify(paths, key):
    changed = {HUB + m[1] + "/" for path in paths if (m := GUIDE.fullmatch(path))}
    if not changed:
        return
    sitemap = ET.fromstring(get("/sitemap.xml"))
    listed = {node.text for node in sitemap.findall("{*}url/{*}loc")}
    urls = [url for url in sorted(changed & listed) if verified(url)]
    if not urls:
        print("IndexNow skipped, no public guide changes verified")
        return
    if HUB in listed and verified(HUB):
        urls.append(HUB)
    if not re.fullmatch(r"[0-9a-f]{32}", key) or get(f"/{key}.txt").strip() != key.encode():
        print("::warning::IndexNow site key could not be verified")
        return
    payload = json.dumps({"host": HOST, "key": key, "urlList": urls}).encode()
    with closing(HTTPSConnection("api.indexnow.org", timeout=15)) as conn:
        conn.request("POST", "/indexnow", payload, {"Content-Type": "application/json; charset=utf-8"})
        with conn.getresponse() as response:
            status = response.status
    if status in (200, 202):
        print(f"IndexNow HTTP {status}, submitted {len(urls)} URLs. Indexing is not confirmed.")
    else:
        print(f"::warning::IndexNow returned HTTP {status}")


if __name__ == "__main__":
    try:
        notify(Path(sys.argv[1]).read_text(encoding="utf-8").splitlines(), sys.stdin.read().strip())
    except ERRORS as exc:
        # Do not print request URLs or server responses that could contain the key.
        print(f"::warning::IndexNow notification failed ({type(exc).__name__})")

"""Local RSS cache and static server for the NAMFREL Batanes election incident monitor."""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import io
import json
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urljoin, urlparse
from xml.sax.saxutils import escape


ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "sources.json"
PUBLIC_PATH = ROOT / "public"
REFRESH_SECONDS = 300
NEWS_RETENTION_DAYS = 30
NEWS_CACHE_PATH = Path(os.environ.get("NEWS_CACHE_PATH", ROOT / ".news-cache.json"))
USER_AGENT = "NAMFREL-News-Monitor/1.0 (local RSS reader)"
TAG = re.compile(r"\{[^}]*\}")
MANILA_TIME = timezone(timedelta(hours=8))


def local_name(element: ET.Element) -> str:
    return TAG.sub("", element.tag).lower()


def child_text(element: ET.Element, *names: str) -> str:
    for child in element.iter():
        if child is element or local_name(child) not in names:
            continue
        text = "".join(child.itertext()).strip()
        if text:
            return text
    return ""


def parse_date(value: str) -> str:
    if not value:
        return ""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=MANILA_TIME)
    return parsed.astimezone(timezone.utc).isoformat()


def parse_feed(content: bytes, source: str, base_url: str = "") -> list[dict]:
    root = ET.fromstring(content)
    if local_name(root) not in ("rss", "feed", "rdf"):
        raise ValueError("URL did not contain an RSS or Atom document")
    entries = [node for node in root.iter() if local_name(node) in ("item", "entry")]
    results = []
    for entry in entries:
        headline = child_text(entry, "title")
        if not headline:
            continue
        link = ""
        for node in entry.iter():
            if local_name(node) != "link":
                continue
            link = node.attrib.get("href", "").strip() or (node.text or "").strip()
            if link:
                break
        if not link:
            link = child_text(entry, "guid", "id")
        if base_url and link:
            link = urljoin(base_url, link)
        if urlparse(link).scheme not in ("http", "https"):
            link = ""
        snippet = child_text(entry, "description", "summary", "encoded", "content")
        snippet = re.sub(r"<[^>]+>", " ", snippet)
        snippet = re.sub(r"\s+", " ", snippet).strip()
        results.append({
            "headline": re.sub(r"\s+", " ", headline).strip(),
            "source": source,
            "published": parse_date(child_text(entry, "pubdate", "published", "updated", "date")),
            "snippet": snippet[:400],
            "link": link,
        })
    return results


def fetch_source(source: dict) -> tuple[list[dict], dict]:
    name = source["name"]
    url = source["url"]
    try:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=15) as response:
            content_type = response.headers.get("Content-Type", "").lower()
            body = response.read(4_000_000)
        if "html" in content_type and not body.lstrip().startswith(b"<?xml"):
            raise ValueError("URL returned HTML, not an RSS/Atom feed")
        entries = parse_feed(body, name, url)
        return entries, {"name": name, "status": "ok", "count": len(entries)}
    except (OSError, ValueError, ET.ParseError, urllib.error.URLError) as exc:
        return [], {"name": name, "status": "error", "error": str(exc)[:180]}


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def group_stories(entries: list[dict]) -> list[dict]:
    groups: dict[str, dict] = {}
    for entry in entries:
        key = normalize_title(entry["headline"])
        if not key:
            continue
        story = groups.get(key)
        if story is None:
            story_id = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
            story = {
                "id": story_id,
                "headline": entry["headline"],
                "published": entry["published"],
                "snippet": entry["snippet"],
                "sources": [],
            }
            groups[key] = story
        elif entry["published"] and (
            not story["published"] or entry["published"] > story["published"]
        ):
            story["published"] = entry["published"]
        if not story["snippet"] and entry["snippet"]:
            story["snippet"] = entry["snippet"]
        if not any(item["source"] == entry["source"] and item["link"] == entry["link"]
                   for item in story["sources"]):
            story["sources"].append({
                "source": entry["source"],
                "published": entry["published"],
                "link": entry["link"],
            })
    stories = list(groups.values())
    stories.sort(key=lambda story: story["published"], reverse=True)
    return stories


def apply_supplemental_metadata(stories: list[dict], supplemental_items: list[dict]) -> list[dict]:
    for supplement in supplemental_items:
        link = supplement.get("link", "")
        expected_title = normalize_title(supplement["headline"])
        story = next(
            (item for item in stories
             if (link and any(source.get("link") == link for source in item["sources"]))
             or normalize_title(item["headline"]) == expected_title),
            None,
        )
        if story is None:
            continue
        story["headline"] = supplement["headline"]
        story["published"] = parse_date(supplement["published"])
        if supplement.get("snippet"):
            story["snippet"] = supplement["snippet"]
    return stories


def merge_stories(existing: list[dict], incoming: list[dict],
                  now: datetime | None = None) -> list[dict]:
    merged: dict[str, dict] = {}
    incoming_ids = {story["id"] for story in incoming}
    for story in existing + incoming:
        key = story["id"]
        current = merged.get(key)
        if current is None:
            current = {
                "id": key,
                "headline": story["headline"],
                "published": story["published"],
                "snippet": story["snippet"],
                "sources": [],
            }
            merged[key] = current
        elif story["published"] and (
            not current["published"] or story["published"] > current["published"]
        ):
            current["published"] = story["published"]
        if not current["snippet"] and story["snippet"]:
            current["snippet"] = story["snippet"]
        for source in story["sources"]:
            existing_source = next(
                (entry for entry in current["sources"]
                 if entry["source"] == source["source"] and entry["link"] == source["link"]),
                None,
            )
            if existing_source is None:
                current["sources"].append(source)
            elif source["published"] and (
                not existing_source["published"] or source["published"] > existing_source["published"]
            ):
                existing_source["published"] = source["published"]

    # Corrected incoming metadata, such as a published date or snippet, replaces
    # stale values already retained in the local cache.
    for incoming_story in incoming:
        current = merged.get(incoming_story["id"])
        if current is None:
            continue
        current["headline"] = incoming_story["headline"]
        current["published"] = incoming_story["published"]
        if incoming_story["snippet"]:
            current["snippet"] = incoming_story["snippet"]

    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=NEWS_RETENTION_DAYS)
    stories = []
    for story in merged.values():
        published = parse_date(story["published"])
        if not published:
            if story["id"] in incoming_ids:
                stories.append(story)
            continue
        if story["id"] in incoming_ids or datetime.fromisoformat(published) >= cutoff:
            stories.append(story)
    stories.sort(key=lambda story: story["published"], reverse=True)
    return stories


def load_news_cache() -> dict:
    if not NEWS_CACHE_PATH.exists():
        return {"items": [], "sources": [], "lastUpdated": None}
    try:
        data = json.loads(NEWS_CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Could not read news cache {NEWS_CACHE_PATH}: {exc}") from exc
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("items"), list)
        or not isinstance(data.get("sources"), list)
        or "lastUpdated" not in data
    ):
        raise RuntimeError(f"News cache {NEWS_CACHE_PATH} has an invalid format")
    return data


def save_news_cache(data: dict) -> None:
    file_descriptor, temporary_path = tempfile.mkstemp(
        prefix=".news-cache-", suffix=".tmp", dir=ROOT
    )
    try:
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as cache_file:
            json.dump(data, cache_file, ensure_ascii=False)
        os.replace(temporary_path, NEWS_CACHE_PATH)
    except Exception:
        try:
            os.unlink(temporary_path)
        except FileNotFoundError:
            pass
        raise


class NewsCache:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.refresh_lock = threading.Lock()
        self.data = load_news_cache()
        self.last_refresh = 0.0

    def refresh(self, force: bool = False) -> dict:
        if not self.refresh_lock.acquire(blocking=force):
            if self.snapshot()["lastUpdated"] is None:
                self.refresh_lock.acquire()
                self.refresh_lock.release()
            return self.snapshot()
        try:
            if not force and time.time() - self.last_refresh < REFRESH_SECONDS:
                return self.snapshot()
            config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(fetch_source, config["sources"]))
            entries = [entry for rows, _ in results for entry in rows]
            entries.extend({
                "headline": item["headline"],
                "source": item["source"],
                "published": parse_date(item["published"]),
                "snippet": item.get("snippet", ""),
                "link": item["link"],
            } for item in config.get("supplemental_items", []))
            incoming_stories = apply_supplemental_metadata(
                group_stories(entries),
                config.get("supplemental_items", []),
            )
            snapshot = {
                "items": merge_stories(
                    self.snapshot()["items"],
                    incoming_stories,
                ),
                "sources": [status for _, status in results],
                "lastUpdated": datetime.now(timezone.utc).isoformat(),
            }
            save_news_cache(snapshot)
            with self.lock:
                self.data = snapshot
                self.last_refresh = time.time()
            return snapshot
        finally:
            self.refresh_lock.release()

    def snapshot(self) -> dict:
        with self.lock:
            return self.data


CACHE = NewsCache()


def make_xlsx(rows: list[list[str]]) -> bytes:
    """Create a small Excel workbook using inline strings and Python's stdlib."""
    def column_name(number: int) -> str:
        letters = ""
        while number:
            number, remainder = divmod(number - 1, 26)
            letters = chr(65 + remainder) + letters
        return letters

    def cell(value: object, reference: str) -> str:
        text = str(value or "")
        text = "".join(char for char in text if ord(char) >= 32 or char in "\t\n\r")
        return (
            f'<c r="{reference}" t="inlineStr"><is><t xml:space="preserve">'
            f'{escape(text)}</t></is></c>'
        )

    sheet_rows = []
    for row_number, row in enumerate(rows, start=1):
        cells = "".join(
            cell(value, f"{column_name(index)}{row_number}")
            for index, value in enumerate(row, start=1)
        )
        sheet_rows.append(f'<row r="{row_number}">{cells}</row>')
    worksheet = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(sheet_rows)}</sheetData></worksheet>'
    )
    workbook_parts = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '</Types>'
        ),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>'
        ),
        "xl/workbook.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Verified Articles" sheetId="1" r:id="rId1"/></sheets></workbook>'
        ),
        "xl/_rels/workbook.xml.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '</Relationships>'
        ),
        "xl/worksheets/sheet1.xml": worksheet,
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as workbook:
        for filename, contents in workbook_parts.items():
            workbook.writestr(filename, contents)
    return output.getvalue()


def refresh_loop() -> None:
    deadline = time.monotonic()
    while True:
        result = CACHE.refresh(force=True)
        skipped = [source for source in result["sources"] if source["status"] != "ok"]
        if skipped:
            print("Skipped feeds: " + "; ".join(
                f'{source["name"]} ({source["error"]})' for source in skipped
            ))
        deadline += REFRESH_SECONDS
        time.sleep(max(0, deadline - time.monotonic()))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/health":
            self.send_json({
                "status": "ok",
                "service": "NAMFREL Batanes Election Incident Monitor",
                "lastUpdated": CACHE.snapshot()["lastUpdated"],
            })
        elif path == "/api/news":
            payload = CACHE.refresh()
            self.send_json(payload)
        elif path == "/":
            self.send_file(PUBLIC_PATH / "index.html", "text/html; charset=utf-8")
        elif path in ("/app.js", "/styles.css"):
            content_type = "text/javascript; charset=utf-8" if path.endswith(".js") else "text/css; charset=utf-8"
            self.send_file(PUBLIC_PATH / path.lstrip("/"), content_type)
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/export/verified.xlsx":
            self.export_verified()
            return
        if path != "/api/refresh":
            self.send_error(404)
            return
        self.send_json(CACHE.refresh(force=True))

    def export_verified(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 3_000_000:
                raise ValueError("Invalid export size")
            data = json.loads(self.rfile.read(length))
            rows = data["rows"]
            if not isinstance(rows, list) or not all(
                isinstance(row, list) and all(isinstance(value, str) for value in row)
                for row in rows
            ):
                raise ValueError("Invalid spreadsheet rows")
            body = make_xlsx(rows)
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            self.send_error(400, str(exc))
            return
        self.send_response(200)
        self.send_header(
            "Content-Type",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.send_header(
            "Content-Disposition",
            'attachment; filename="namfrel-verified-articles.xlsx"',
        )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path: Path, content_type: str) -> None:
        try:
            body = path.read_bytes()
        except OSError:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: object) -> None:
        print("%s - %s" % (self.address_string(), fmt % args))


def check_feeds() -> int:
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(fetch_source, config["sources"]))
    failed = 0
    for _, status in results:
        if status["status"] == "ok":
            print(f"OK      {status['name']}: {status['count']} stories")
        else:
            failed += 1
            print(f"SKIPPED {status['name']}: {status['error']}")
    print(f"{len(results) - failed}/{len(results)} feeds available")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    parser.add_argument("--check-feeds", action="store_true", help="check configured RSS feeds and exit")
    args = parser.parse_args()
    if args.check_feeds:
        raise SystemExit(check_feeds())
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    threading.Thread(target=refresh_loop, daemon=True).start()
    print(f"NAMFREL Batanes Election Incident Monitor running at http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

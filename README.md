# NAMFREL Batanes Election Incident Monitor

A local monitoring dashboard for NAMFREL's Batanes election work before, during (November 28, 2026), and after election day. It collects RSS headlines and short snippets, removes duplicate headlines, classifies potential incidents, highlights cyber and misinformation risks, and links every report to its publisher.

## Run locally

Requires Python 3.9 or newer; there are no third-party packages.

1. Open a terminal in this folder.
2. Run `python server.py`
3. Visit <http://127.0.0.1:8000>.

The server fetches feeds on startup and refreshes automatically every five minutes, even if the browser is closed. Use **Refresh** to fetch immediately. Stop the server with Ctrl+C.

## RSS sources

Edit `sources.json` to add or remove sources. The server checks each URL and parses RSS/Atom independently; unavailable URLs and non-feed pages are reported as skipped, without affecting other sources. Test current availability with:

```sh
python server.py --check-feeds
```

Some publishers restrict automated feed access or change their feed URLs. A source may therefore be skipped; update its URL in `sources.json` if the publisher changes it.

The monitor keeps stories seen in RSS feeds for 30 days in `.news-cache.json`, so headlines remain available after they roll off a publisher's latest-items feed. Add a `supplemental_items` entry in `sources.json` for a known story that had already rolled off before the monitor captured it.

The source set includes targeted Google News searches for Batanes election coverage, Comelec reports, NAMFREL/Batanes, and election incidents. These searches supplement but do not replace publisher sites or official advisories. Google News links should be checked against the original publisher before validation.

## Monitoring views

Open **Batanes** for province-matched coverage or **Incidents** for reports matching the incident classification rules. Filter by monitoring phase (before, during, or after November 28) and municipality. The municipality map provides a compact geospatial view; it reflects reports in the current feed, not a confirmed incident inventory.

Mark a story as verified to save it in this browser. **Verified** shows those saved stories, which remain available after reopening the browser on this device. Download the incident database as an Excel workbook from that page. Verification is local to this browser and is not shared with other team members or devices. Public reports must be validated against authoritative sources before operational use.

Use **Flag false alarm** to dismiss a report after it is found to be inaccurate or not an election incident. Dismissals appear in the **False alarms** tab and are mutually exclusive with team verification. Both assessments are stored locally in this browser and can be downloaded as Excel records.

Feed dates without an explicit timezone are interpreted as Philippine time. Displayed times are labeled **PH time**.

Run the focused backend tests with:

```sh
python -m unittest
```

## Free deployment

Render is the simplest free option for this app. Push the project to GitHub, select **New > Blueprint** in Render, and point it to the repository. The included `render.yaml` starts the Python server and enables the `/api/health` check.

```sh
git add .
git commit -m "Prepare NAMFREL Batanes monitor for deployment"
git push
```

On Render:

1. Create a free Web Service from the repository or use the included Blueprint.
2. Render supplies `PORT`; the server binds to `0.0.0.0`.
3. Set `NEWS_CACHE_PATH=/tmp/.news-cache.json` if it is not inherited from `render.yaml`.

The free-tier process may sleep and `/tmp` data is ephemeral. A paid persistent disk and paid 24/7 service are recommended for uninterrupted election-day monitoring. The Dockerfile is also ready for any container host.

Verified reports and false-alarm flags remain browser-local until server-side accounts or shared storage are added. Do not treat the public site as a secure incident intake or evidence repository.

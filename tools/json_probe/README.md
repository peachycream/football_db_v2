# JSON Probe

Standalone helper (not part of the football_db_v2 pipeline). Loads a page you supply in Chromium with network capture and reports whether a rating (or its components) arrives in JSON responses or embedded page JSON.

You are responsible for having permission to analyze any site you load.

## Setup (cmd.exe)
```
"C:\Users\k-ble\AppData\Local\Programs\Python\Python313\python.exe" -m pip install -r requirements.txt
"C:\Users\k-ble\AppData\Local\Programs\Python\Python313\python.exe" -m playwright install chromium
```

## Run
```
run.bat
```
Then open http://127.0.0.1:5057. Enter a URL (and optionally a hint like `ovr`), or upload a HAR file.
- Headed + "pause for manual login": a browser window opens; log in, then click **Continue after login** in the UI.
- Reports and raw captures are saved to `captures/` (gitignored). Auth headers, cookies, token-like query params and token-like JSON keys are redacted.

## Verdicts
- **rating present in JSON**: a numeric field whose key matches the hint or a built-in name (rating, ovr, overall, grade, score, rank, tier, value, projection) with a plausible range (0-1, 0-10, 0-100), or matches your hint. Heuristic; confirm it is the rating.
- **components only**: numeric fields (esp. in player-like arrays) but no rating-named field.
- **not found in JSON**: check the JS bundle; the page may be server-rendered. Embedded JSON (`__NEXT_DATA__`, `window.__X__ = {...}`, `application/ld+json`) is scanned too.

Players are never matched by name; names are shown for display only.

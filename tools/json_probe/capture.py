"""Live capture (Playwright) and HAR import. Produces entries + html docs for analyze.analyze_capture."""
import base64
import json
import time

from analyze import redact_headers, redact_url, redact_body, parse_json_text

MAX_BODY = 8_000_000


def _is_json_ct(ct):
    ct = (ct or "").lower()
    return "json" in ct


def live_capture(url, headless=True, extra_delay=3.0, scroll=False, manual_wait=None, log=lambda m: None):
    """manual_wait: callable that blocks until the user clicks Continue (headed only)."""
    from playwright.sync_api import sync_playwright
    entries, htmls = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless)
        ctx = browser.new_context()
        page = ctx.new_page()

        def on_response(resp):
            try:
                req = resp.request
                ct = resp.headers.get("content-type", "")
                rt = req.resource_type
                if rt == "document" and "html" in ct.lower():
                    try:
                        htmls.append(resp.text()[:MAX_BODY])
                    except Exception:
                        pass
                    return
                if not (rt in ("xhr", "fetch") or _is_json_ct(ct)):
                    return
                text = resp.text()
                if len(text) > MAX_BODY:
                    return
                body = parse_json_text(text)
                if body is None:
                    return
                entries.append({
                    "url": redact_url(req.url), "method": req.method, "status": resp.status, "content_type": ct,
                    "resource_type": rt, "request_headers": redact_headers(req.headers),
                    "response_headers": redact_headers(resp.headers), "body": redact_body(body)})
            except Exception:
                pass

        page.on("response", on_response)
        log("navigating")
        try:
            page.goto(url, wait_until="load", timeout=45000)
        except Exception as e:
            log(f"goto warning: {e}")
        if manual_wait:
            log("waiting for you: log in / navigate in the browser window, then click Continue in the UI")
            manual_wait()
        try:
            page.wait_for_load_state("networkidle", timeout=20000)
        except Exception:
            log("networkidle timeout (continuing)")
        if scroll:
            log("scrolling")
            for _ in range(8):
                try:
                    page.mouse.wheel(0, 2500)
                except Exception:
                    break
                time.sleep(0.5)
        time.sleep(max(0.0, extra_delay))
        try:
            html = page.content()
            htmls.append(html[:MAX_BODY])  # rendered DOM also (captures hydrated state scripts)
        except Exception:
            pass
        browser.close()
    return entries, htmls


def parse_har(raw_bytes):
    har = json.loads(raw_bytes.decode("utf-8-sig"))
    entries, htmls = [], []
    for e in har.get("log", {}).get("entries", []):
        req, resp = e.get("request", {}), e.get("response", {})
        content = resp.get("content", {}) or {}
        mime = content.get("mimeType", "") or ""
        text = content.get("text")
        if text is None:
            continue
        if content.get("encoding") == "base64":
            try:
                text = base64.b64decode(text).decode("utf-8", "replace")
            except Exception:
                continue
        rt = (e.get("_resourceType") or "").lower()
        if "html" in mime.lower():
            htmls.append(text[:MAX_BODY])
            continue
        if not (_is_json_ct(mime) or rt in ("xhr", "fetch")):
            continue
        body = parse_json_text(text)
        if body is None:
            continue
        hdrs = {h.get("name", ""): h.get("value", "") for h in req.get("headers", [])}
        entries.append({"url": redact_url(req.get("url", "")), "method": req.get("method"), "status": resp.get("status"),
                        "content_type": mime, "resource_type": rt or "har", "request_headers": redact_headers(hdrs),
                        "response_headers": {}, "body": redact_body(body)})
    return entries, htmls

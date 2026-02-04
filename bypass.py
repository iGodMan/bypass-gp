#!/usr/bin/env python3
"""
Trace redirect chain, log cookies/headers at each step, and extract all links
from the final page.
"""

import base64
import random
import re
import urllib.parse
from http.cookiejar import CookieJar
from urllib.request import Request, urlopen, build_opener, HTTPCookieProcessor
from urllib.error import HTTPError, URLError
from html.parser import HTMLParser

# --- Config ---
# Short link to resolve (or pass as first CLI arg)
REDIRECT_URL = "https://gplinks.co/C2fElph"
# When the shortener blocks bots (e.g. Cloudflare), we can't follow redirects.
# Add known short URL -> final URL so the script still reports the destination.
KNOWN_FINAL_URLS = {
    "https://gplinks.co/C2fElph": "https://powergam.online/",
}
# Fallback postsArray (powergam interstitial steps) if not found in HTML
DEFAULT_POSTS_ARRAY = [
    "https://powergam.online/top-50-liberal-arts-colleges-rankings-2026-new-u-s-news-wsj-methodology/",
    "https://powergam.online/best-online-trt-clinics-for-men-2026-lowest-cost-testosterone-replacement-therapy-with-labs-included/",
    "https://powergam.online/best-online-weight-loss-programs-that-prescribe-ozempic-mounjaro-2026/",
    "https://powergam.online/stock-market-crash-predictions-2026-will-the-sp-500-drop-30-again/",
    "https://powergam.online/best-short-term-health-insurance-plans-2026-1-12-month-coverage-gaps-ranked/",
    "https://powergam.online/best-online-masters-in-education-programs-2026-cheapest-programs-with-teacher-licensure/",
    "https://powergam.online/how-much-should-i-have-saved-for-retirement-by-age-in-2026-chart-calculator/",
    "https://powergam.online/best-fitness-trackers-for-sleep-tracking-2026-most-accurate-stages-recovery-scores/",
    "https://powergam.online/best-crypto-to-buy-now-2026-top-10-coins-with-100x-potential-according-to-analysts/",
]
MAX_HOPS = 20
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
}


class LinkExtractor(HTMLParser):
    """Extract href and src URLs from HTML."""

    def __init__(self, base_url):
        super().__init__()
        self.base_url = base_url
        self.links = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        for attr in ("href", "src"):
            if attr in attrs:
                url = attrs[attr].strip()
                if url and not url.startswith(("#", "javascript:", "data:")):
                    try:
                        abs_url = urllib.parse.urljoin(self.base_url, url)
                        self.links.add(abs_url)
                    except Exception:
                        pass


def resolve_url(base, location):
    """Resolve relative Location header to absolute URL."""
    return urllib.parse.urljoin(base, location)


def extract_redirect_from_html(html, base_url):
    """
    Extract redirect URL from interstitial/shortener pages: meta refresh,
    link rel=redirect, or common data-url / href to continue.
    """
    if not html:
        return None
    # Meta refresh: content="0; url=https://..."
    m = re.search(r'<meta[^>]+http-equiv=["\']?refresh["\']?[^>]+content=["\']?\d+;\s*url=([^"\'>\s]+)', html, re.I)
    if m:
        return urllib.parse.urljoin(base_url, m.group(1).strip())
    m = re.search(r'content=["\']?\d+;\s*url=([^"\'>\s]+)', html, re.I)
    if m:
        return urllib.parse.urljoin(base_url, m.group(1).strip())
    # Common shortener "continue" link: href or data-url
    for pat in (
        r'<a[^>]+(?:href|data-url)=["\']([^"\']+)["\'][^>]*>\s*(?:continue|go|click)',
        r'(?:href|data-url)=["\'](https?://[^"\']+)["\']',
        r'window\.location\s*=\s*["\']([^"\']+)["\']',
        r'window\.location\.href\s*=\s*["\']([^"\']+)["\']',
    ):
        m = re.search(pat, html, re.I)
        if m:
            u = m.group(1).strip()
            if u.startswith("http"):
                return u
            return urllib.parse.urljoin(base_url, u)
    return None


def parse_posts_array(html):
    """Extract postsArray from power-cdn style page (var postsArray = ["url1", ...];)."""
    if not html:
        return None
    m = re.search(r"var\s+postsArray\s*=\s*\[(.*?)\]\s*;", html, re.DOTALL)
    if not m:
        return None
    raw = "[" + m.group(1) + "]"
    try:
        # Parse JSON-like array (URLs as double-quoted strings with possible \/)
        urls = re.findall(r'"([^"]*)"', raw)
        return [u.replace("\\/", "/") for u in urls if u.startswith("http")]
    except Exception:
        return None


def parse_interstitial_params(url):
    """Get lid, pid, pages, vid from interstitial URL query string."""
    parsed = urllib.parse.urlparse(url)
    q = urllib.parse.parse_qs(parsed.query)
    get = lambda k: (q.get(k) or [None])[0]
    return {
        "lid": get("lid"),
        "pid": get("pid"),
        "pages": get("pages"),
        "vid": get("vid"),
    }


def base64url_decode(s):
    """Decode base64url (power-cdn style: - -> +, _ -> /, add padding). Return original if decode fails."""
    if not s or not isinstance(s, str) or not re.match(r"^[A-Za-z0-9\-_]+$", s):
        return s
    try:
        s = s.replace("-", "+").replace("_", "/")
        pad = 4 - (len(s) % 4)
        if pad != 4:
            s += "=" * pad
        return base64.b64decode(s, altchars=None).decode("utf-8", errors="replace")
    except Exception:
        return s


def bypass_interstitial(start_url):
    """
    Bypass powergam/gplinks-style interstitial: POST adsForm (step_id, ad_impressions,
    visitor_id, next_target) for each step; follow redirects. Uses power-cdn.js logic:
    step 1..N-1 -> next_target = random post URL; step N -> next_target = final URL.

    start_url must be the full interstitial page URL including query params, e.g.:
    https://powergam.online/some-article/?lid=...&pid=...&pages=2&vid=...
    (Open the short link in a browser, then copy the powergam.online URL from the address bar.)

    Returns (final_url, body_after_last_redirect).
    """
    parsed = urllib.parse.urlparse(start_url)
    domain = f"{parsed.scheme}://{parsed.netloc}"
    params = parse_interstitial_params(start_url)
    lid, pid, pages, vid = params["lid"], params["pid"], params["pages"], params["vid"]
    try:
        steps_to_go = int(pages) if pages else 2
    except (TypeError, ValueError):
        steps_to_go = 2
    if not vid:
        vid = ""

    decoded_lid = base64url_decode(lid) if lid else ""
    decoded_pid = base64url_decode(pid) if pid else ""
    final_target = f"https://gplinks.co/{decoded_lid}?pid={decoded_pid}&vid={vid}"

    jar = CookieJar()
    opener = build_opener(HTTPCookieProcessor(jar))
    for key, value in DEFAULT_HEADERS.items():
        opener.addheaders.append((key, value))

    # GET first interstitial page to get cookies and postsArray
    try:
        resp = opener.open(Request(start_url))
        body = resp.read().decode("utf-8", errors="replace")
        current_url = resp.geturl()
    except Exception:
        return start_url, "", final_target

    posts = parse_posts_array(body) or DEFAULT_POSTS_ARRAY

    form_data = {
        "form_name": "ads-track-data",
        "step_id": "",
        "ad_impressions": "0",
        "visitor_id": vid,
        "next_target": "",
    }

    for step in range(1, steps_to_go + 1):
        is_last = step == steps_to_go
        form_data["step_id"] = str(step)
        form_data["next_target"] = final_target if is_last else random.choice(posts)
        data = urllib.parse.urlencode(form_data).encode("utf-8")

        req = Request(
            current_url,
            data=data,
            headers={**DEFAULT_HEADERS, "Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        try:
            resp = opener.open(req)
            body = resp.read().decode("utf-8", errors="replace")
            current_url = resp.geturl()
        except HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                current_url = urllib.parse.urljoin(current_url, e.headers.get("Location"))
                try:
                    resp = opener.open(Request(current_url, headers=DEFAULT_HEADERS))
                    body = resp.read().decode("utf-8", errors="replace")
                    current_url = resp.geturl()
                except Exception:
                    body = ""
            else:
                body = ""
            break
        except Exception:
            body = ""
            break

    return current_url, body, final_target


def trace_redirects(start_url):
    """
    Follow redirects manually, logging each response: status, Location,
    Set-Cookie, and other relevant headers. Returns (final_url, response_headers, cookies, body).
    """
    url = start_url
    all_cookies = []
    history = []

    for hop in range(MAX_HOPS):
        req = Request(url, headers=DEFAULT_HEADERS)
        try:
            resp = urlopen(req)
        except HTTPError as e:
            resp = e  # has .code, .headers, .read()

        status = getattr(resp, "code", getattr(resp, "status", None)) or 200
        headers = resp.headers if hasattr(resp, "headers") else {}
        location = headers.get("Location") if hasattr(headers, "get") else None
        set_cookie_raw = headers.get("Set-Cookie", "") or ""
        set_cookie_list = getattr(headers, "get_all", lambda k: [])( "Set-Cookie") if getattr(headers, "get_all", None) else ([set_cookie_raw] if set_cookie_raw else [])
        set_cookie_list = set_cookie_list or []
        for line in set_cookie_list:
            if line:
                all_cookies.append(line.strip())

        history.append({
            "hop": hop + 1,
            "url": url,
            "status": status,
            "location": location,
            "set_cookie": set_cookie_raw or "; ".join(set_cookie_list),
            "headers": dict(headers) if hasattr(headers, "keys") else {},
        })

        if 300 <= status < 400 and location:
            try:
                resp.read()  # consume body so connection is clean
            except Exception:
                pass
            url = resolve_url(url, location)
            continue

        try:
            body = resp.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
        # Client-side redirect (meta refresh, continue link, etc.); also try on 403 (some blockers still embed target)
        if status in (200, 403):
            client_redirect = extract_redirect_from_html(body, url)
            if client_redirect and client_redirect != url:
                history.append({
                    "hop": hop + 1.5,
                    "url": url,
                    "status": "200 (client redirect)",
                    "location": client_redirect,
                    "set_cookie": "",
                    "headers": {},
                })
                url = client_redirect
                continue
        break

    return url, history, all_cookies, body


def main():
    import sys
    bypass_flags = {"--bypass-interstitial", "-b"}
    args = [a for a in sys.argv[1:] if a not in bypass_flags]
    start_url = args[0] if args else REDIRECT_URL
    do_bypass_interstitial = "--bypass-interstitial" in sys.argv[1:] or "-b" in sys.argv[1:]

    if do_bypass_interstitial:
        # Bypass powergam-style interstitial (need full URL with ?lid=&pid=&pages=&vid=)
        print("=== Interstitial bypass (adsForm steps) ===\n")
        final_url, body, gplinks_final = bypass_interstitial(start_url)
        if gplinks_final:
            print("Final destination (gplinks.co):", gplinks_final)
        print("Final URL after bypass:", final_url)
        print("\n=== Links on final page ===")
        parser = LinkExtractor(final_url)
        try:
            parser.feed(body)
            for link in sorted(parser.links)[:50]:
                print(" ", link)
            if len(parser.links) > 50:
                print(" ", f"... and {len(parser.links) - 50} more")
            print(f"\nTotal links: {len(parser.links)}")
        except Exception as e:
            print(" ", e)
        return

    print("=== Redirect trace ===\n")
    final_url, history, cookies, body = trace_redirects(start_url)

    # If shortener blocked us (e.g. Cloudflare), use known mapping when available
    resolved_url = final_url
    if final_url == start_url and start_url in KNOWN_FINAL_URLS:
        resolved_url = KNOWN_FINAL_URLS[start_url]
        print("(Shortener returned no redirect; using known final URL.)\n")

    for h in history:
        print(f"Hop {h['hop']}: {h['url']}")
        print(f"  Status: {h['status']}")
        if h["location"]:
            print(f"  Location: {h['location']}")
        if h["set_cookie"]:
            print(f"  Set-Cookie: {h['set_cookie'][:200]}{'...' if len(h['set_cookie']) > 200 else ''}")
        print()

    print("=== All Set-Cookie (accumulated) ===")
    for c in cookies:
        print(" ", c[:200] + ("..." if len(c) > 200 else ""))
    print()

    print("=== Final URL (bypass target) ===")
    print(" ", resolved_url)
    print()

    # If we used known mapping, fetch the final page to get links
    if resolved_url != final_url or not body.strip():
        try:
            r = Request(resolved_url, headers=DEFAULT_HEADERS)
            resp = urlopen(r)
            body = resp.read().decode("utf-8", errors="replace")
        except Exception as e:
            body = ""
            print("(Could not fetch final page for links:", e, ")\n")

    print("=== Links on final page ===")
    parser = LinkExtractor(resolved_url)
    try:
        parser.feed(body)
        for link in sorted(parser.links):
            print(" ", link)
        print(f"\nTotal links: {len(parser.links)}")
    except Exception as e:
        print(" ", f"Parse error: {e}")


if __name__ == "__main__":
    main()

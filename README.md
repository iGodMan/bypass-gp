# bypass-gp

Trace redirect chains, log cookies and headers, and get final destination URLs for gplinks.co–style short links and powergam-style interstitials. Uses Python 3 standard library only (no pip install).

## Features

- **Redirect trace** – Follow HTTP redirects step-by-step, log status, `Location`, and `Set-Cookie` at each hop, then extract all links from the final page.
- **Known final URL** – When the shortener blocks bots (e.g. Cloudflare), use a built-in or custom mapping so the script still reports the final destination and fetches its links.
- **Interstitial bypass** – For powergam.online–style “Step 1 of 2” / “CONTINUE” flows: given the interstitial URL (with `lid`, `pid`, `pages`, `vid`), compute and print the final **gplinks.co** destination URL (base64url-decoded `lid`/`pid`). Optionally POST through the ads form for each step.

## Requirements

- Python 3.6+
- No extra packages (uses only `urllib`, `http.cookiejar`, `base64`, `re`, `html.parser`).

## Usage

### 1. Redirect trace (default)

Trace a short link, see each redirect and cookies, then get the final URL and all links on the final page.

```bash
# Use default URL from bypass.py (REDIRECT_URL)
python3 bypass.py

# Trace a specific URL
python3 bypass.py "https://gplinks.co/C2fElph"
```

If the shortener returns 403 (e.g. Cloudflare) and the URL is in `KNOWN_FINAL_URLS`, the script uses that mapping and still fetches the final page to extract links.

### 2. Interstitial bypass (get gplinks.co final URL)

Get the final **gplinks.co** URL from a powergam interstitial URL (the one you see after opening a short link in the browser, with `?lid=...&pid=...&pages=...&vid=...`).

```bash
python3 bypass.py -b "https://powergam.online/?lid=Z1B4elhteUQ&pid=MTk0NTcw&vid=OTkzODYyNjc3&pages=Mg"

# or
python3 bypass.py --bypass-interstitial "https://powergam.online/?lid=...&pid=...&vid=...&pages=Mg"
```

**How to get the interstitial URL:** Open the short link (e.g. `https://gplinks.co/C2fElph`) in a browser; when you land on powergam.online (or similar) with “Please wait… / CONTINUE”, copy the full URL from the address bar, including the query string (`lid`, `pid`, `vid`, `pages`).

**Output:** The script prints the **Final destination (gplinks.co)** URL, e.g.:

```text
Final destination (gplinks.co): https://gplinks.co/gPxzXmyD?pid=194570&vid=OTkzODYyNjc3
```

That is the URL you want; `lid`/`pid` are base64url-decoded.

## Options

| Option | Description |
|--------|-------------|
| (none) | Redirect trace mode: follow redirects, log cookies, extract links. |
| `-b` or `--bypass-interstitial` | Interstitial bypass mode: compute and print the gplinks.co final URL from the given powergam-style URL. |
| First non-flag argument | URL to process (short link or full interstitial URL). If omitted, `REDIRECT_URL` in the script is used. |

Examples:

```bash
python3 bypass.py "https://gplinks.co/SomeId"
python3 bypass.py -b "https://powergam.online/?lid=...&pid=...&vid=...&pages=Mg"
```

## Configuration (in `bypass.py`)

- **`REDIRECT_URL`** – Default URL when none is passed on the command line.
- **`KNOWN_FINAL_URLS`** – Dict of short URL → final URL. Used when the shortener returns 403 so the script still knows the destination and can fetch its links.
- **`DEFAULT_POSTS_ARRAY`** – Fallback list of interstitial post URLs if `postsArray` is not found in the HTML (used in interstitial bypass when POSTing through steps).

Example:

```python
KNOWN_FINAL_URLS = {
    "https://gplinks.co/C2fElph": "https://powergam.online/",
    "https://gplinks.co/AnotherId": "https://example.com/",
}
```

## Flow overview

1. **Short link (e.g. gplinks.co)**  
   - Often behind Cloudflare → script gets 403.  
   - With `KNOWN_FINAL_URLS`, script still reports and fetches the final page.

2. **Interstitial (e.g. powergam.online)**  
   - URL has `lid`, `pid`, `pages`, `vid` (base64url for `lid`/`pid`).  
   - “Step 1 of N” … “Step N of N” with CONTINUE; final step redirects to **gplinks.co**.  
   - Script decodes `lid`/`pid` and prints:  
     `https://gplinks.co/{decoded_lid}?pid={decoded_pid}&vid={vid}`  
   - Optionally POSTs the ads form for each step (server may still require browser/cookies).

## License

Use and modify as needed.

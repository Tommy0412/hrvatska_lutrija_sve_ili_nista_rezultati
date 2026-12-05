#!/usr/bin/env python3
"""
Scraper za https://www.lutrija.hr/hl/rezultati/sve-ili-nista  ->  CSV

Stranica je React SPA: u HTML-u je samo prvih 10 kola, ostala se ucitavaju
klikom na "PRIKAZI VISE" (API poziv). Skripta radi na 3 nacina:

  live (default)   Playwright otvori stranicu, klika "PRIKAZI VISE" dok ima gumba,
                   hvata JSON odgovore API-ja (kolo, datum, brojevi, redoslijed
                   izvlacenja, uplata, dobitnici) + DOM kao fallback
  --latest         samo zadnjih 10 kola iz pocetnog HTML-a (za dnevni run uz --seed)
  --html FILE      parsira spremljenu stranicu (Ctrl+S) i/ili raw page source

Instalacija:
  pip install beautifulsoup4 lxml playwright && playwright install chromium

Primjeri:
  python3 lutrija_scraper.py -o sve_ili_nista.csv
  python3 lutrija_scraper.py --headed                 # vidi browser (debug)
  python3 lutrija_scraper.py --od 17.05.2022 --do 05.12.2026
  python3 lutrija_scraper.py --html index1.html
"""
import argparse, csv, json, os, re, sys, time
from datetime import datetime
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

URL = "https://www.lutrija.hr/hl/rezultati/sve-ili-nista"
NUM_COUNT = 11
TZ = ZoneInfo("Europe/Zagreb")


# --------------------------------------------------------------------------- #
# JSON (API odgovori + `settings` u raw HTML-u)
# --------------------------------------------------------------------------- #
def walk_draws(obj, out):
    """Rekurzivno nade sve 'draw' objekte (imaju drawNumber, drawTime, results)."""
    if isinstance(obj, dict):
        if {"drawNumber", "drawTime", "results"} <= obj.keys():
            out.append(obj)
        for v in obj.values():
            walk_draws(v, out)
    elif isinstance(obj, list):
        for v in obj:
            walk_draws(v, out)


def draw_to_row(d):
    res = d.get("results") or []
    drawn = res[0] if res and isinstance(res[0], list) else res
    if not drawn:
        return None
    dt = datetime.fromtimestamp(d["drawTime"], TZ)
    ws = d.get("wagerStatistics") or {}
    row = {
        "draw_id": d.get("drawId"),
        "kolo": int(d["drawNumber"]),
        "datum": dt.strftime("%d.%m.%Y"),
        "vrijeme": dt.strftime("%H:%M"),
        "brojevi": sorted(int(x) for x in drawn),
        "redom": [int(x) for x in drawn],
        "uplata": ws.get("totalSales"),
        "valuta": d.get("currency"),
        "fond_dobitaka": ws.get("funds"),
        "listica": ws.get("wagers"),
    }
    for p in d.get("prizes") or []:           # 11/0, 10/1, 9/2, 8/3
        row[f"dobitnika_kat{p.get('id')}"] = p.get("winners")
        row[f"iznos_kat{p.get('id')}"] = p.get("divident")
    return row


def rows_from_settings(html):
    m = re.search(r"const settings\s*=\s*(\{.*?\});\s*</script>", html, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
    except Exception:
        return []
    found = []
    walk_draws(data, found)
    return [r for r in map(draw_to_row, found) if r]


# --------------------------------------------------------------------------- #
# DOM fallback (spremljena stranica / live DOM)
# --------------------------------------------------------------------------- #
def eur(txt):
    return float(txt.replace(".", "").replace(",", "."))


def rows_from_dom(html):
    soup = BeautifulSoup(html, "lxml")
    rows = []
    for rr in soup.select("div.result-row.ALL_OR_NOTHING"):
        rn = rr.select_one("div.result-numbers")
        if not rn:
            continue
        k = rn.select_one(".drawDateTime > div")
        t = rn.select_one(".date-time")
        if not k or not t:
            continue
        mk = re.search(r"\d+", k.get_text())
        md = re.search(r"(\d{2}\.\d{2}\.\d{4})\D+(\d{1,2}:\d{2})", t.get_text(" ", strip=True))
        nums = [int(x.get_text(strip=True)) for x in rn.select(".winning-numbers span.boards__item")
                if x.get_text(strip=True).isdigit()]
        if not (mk and md and nums):
            continue
        row = {"kolo": int(mk.group()), "datum": md.group(1),
               "vrijeme": md.group(2), "brojevi": nums}
        txt = rr.get_text(" | ", strip=True)
        # | 2 | 10 ili 1 | 15 | 260,00 € |
        for m in re.finditer(r"\|\s*(\d)\s*\|\s*\d+ ili \d+\s*\|\s*(\d+)\s*\|\s*([\d.,]+)\s*(€|kn)", txt):
            row[f"dobitnika_kat{m.group(1)}"] = int(m.group(2))
            row[f"iznos_kat{m.group(1)}"] = eur(m.group(3))
            row["valuta"] = "EUR" if m.group(4) == "€" else "HRK"
        m = re.search(r"UPLATA:\s*\|\s*([\d.,]+)\s*(€|kn)", txt)
        if m:
            row["uplata"] = eur(m.group(1))
            row["valuta"] = "EUR" if m.group(2) == "€" else "HRK"
        m = re.search(r"Fond dobitaka:\s*\|\s*([\d.,]+)\s*(€|kn)", txt)
        if m:
            row["fond_dobitaka"] = eur(m.group(1))
        rows.append(row)
    return rows


NUMERIC = ("uplata", "fond_dobitaka", "listica") + tuple(f"dobitnika_kat{i}" for i in range(1, 5)) \
          + tuple(f"iznos_kat{i}" for i in range(1, 5))


def rows_from_csv(path):
    """Ucitaj ranije spremljeni CSV (seed/povijest) natrag u redove."""
    rows = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            nums = [int(r[f"broj_{i}"]) for i in range(1, NUM_COUNT + 1) if r.get(f"broj_{i}")]
            if not nums:
                continue
            row = {"kolo": int(r["kolo"]), "datum": r["datum"], "vrijeme": r["vrijeme"], "brojevi": nums}
            if r.get("izvuceno_redom"):
                row["redom"] = [int(x) for x in r["izvuceno_redom"].split()]
            if r.get("valuta"):
                row["valuta"] = r["valuta"]
            for k in NUMERIC:
                if r.get(k):
                    v = float(r[k])
                    row[k] = int(v) if v.is_integer() and not k.startswith(("uplata", "fond", "iznos")) else v
            rows.append(row)
    return rows


def merge(*row_lists):
    """Spoji po (datum, kolo); raniji izvori imaju prednost, kasniji popunjavaju praznine."""
    out = {}
    for rows in row_lists:
        for r in rows:
            cur = out.setdefault((r["datum"], r["kolo"]), {})
            for k, v in r.items():
                if v not in (None, "", []):
                    cur.setdefault(k, v)
    return list(out.values())


UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
LAUNCH_ARGS = ["--disable-blink-features=AutomationControlled", "--no-sandbox"]


def blocked_hint(text):
    t = text or ""
    if "const settings" in t:
        return None
    if any(x in t for x in ("Incapsula", "_Incapsula_Resource", "Request unsuccessful", "Access Denied")):
        return "ODGOVOR JE INCAPSULA/ACCESS DENIED STRANICA (IP runnera je vjerojatno blokiran)"
    return "nema `const settings` u odgovoru (stranica nije ucitana ili je izazov/blokada)"


def dump_debug(debug_dir, name, html, status=None, page=None):
    os.makedirs(debug_dir, exist_ok=True)
    with open(os.path.join(debug_dir, f"{name}.html"), "w", encoding="utf-8") as f:
        f.write(html or "")
    if page is not None:
        try:
            page.screenshot(path=os.path.join(debug_dir, f"{name}.png"), full_page=True)
        except Exception:
            pass
    print(f"[debug] {name}: status={status}, {len(html or '')} B, "
          f"hint={blocked_hint(html)} -> {debug_dir}/", file=sys.stderr)


def new_context(p, headed):
    browser = p.chromium.launch(headless=not headed, args=LAUNCH_ARGS)
    ctx = browser.new_context(locale="hr-HR", timezone_id="Europe/Zagreb", user_agent=UA,
                              viewport={"width": 1400, "height": 900},
                              extra_http_headers={"Accept-Language": "hr-HR,hr;q=0.9,en;q=0.8"})
    ctx.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>undefined})")
    return browser, ctx


# --------------------------------------------------------------------------- #
# Live (Playwright)
# --------------------------------------------------------------------------- #
def fetch_live(headed, od, do, debug_dir="debug", timeout_s=900):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.exit("pip install playwright && playwright install chromium")

    captured = []
    with sync_playwright() as p:
        browser, ctx = new_context(p, headed)
        page = ctx.new_page()

        def on_response(resp):
            try:
                if "json" in (resp.headers.get("content-type") or "") and resp.request.method in ("GET", "POST"):
                    found = []
                    walk_draws(resp.json(), found)
                    captured.extend(found)
            except Exception:
                pass
        page.on("response", on_response)

        resp = page.goto(URL, wait_until="domcontentloaded", timeout=60000)
        try:
            page.click("#onetrust-accept-btn-handler", timeout=8000)
        except Exception:
            pass
        try:
            page.wait_for_selector("div.result-row.ALL_OR_NOTHING", timeout=60000)
        except Exception:
            dump_debug(debug_dir, "fail_full", page.content(), resp.status if resp else None, page)
            browser.close()
            raise

        # opcionalno: raspon datuma (dva react-datepicker inputa)
        if od or do:
            inputs = page.locator(".react-datepicker__input-container input")
            for i, val in ((0, od), (1, do)):
                if val and inputs.count() > i:
                    inputs.nth(i).click()
                    inputs.nth(i).fill(val)
                    inputs.nth(i).press("Enter")
                    page.wait_for_timeout(500)
            for sel in ("button:has-text('PRIKAŽI')", "button:has-text('Traži')"):
                try:
                    page.click(sel, timeout=1000); break
                except Exception:
                    pass
            page.wait_for_timeout(2000)

        # klikaj PRIKAZI VISE dok gumb postoji
        btn = page.locator("button:has-text('PRIKAŽI VIŠE'), a:has-text('PRIKAŽI VIŠE')")
        t0, last, stalled = time.time(), -1, 0
        while time.time() - t0 < timeout_s:
            n = page.locator("div.result-row.ALL_OR_NOTHING").count()
            print(f"\r  kola na stranici: {n}", end="", file=sys.stderr, flush=True)
            if btn.count() == 0 or not btn.first.is_visible():
                break
            stalled = stalled + 1 if n == last else 0
            if stalled >= 5:
                break
            last = n
            btn.first.scroll_into_view_if_needed()
            btn.first.click()
            try:
                page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                page.wait_for_timeout(1000)
        print(file=sys.stderr)
        html = page.content()
        browser.close()

    json_rows = [r for r in map(draw_to_row, captured) if r]
    return merge(json_rows, rows_from_settings(html), rows_from_dom(html))


# --------------------------------------------------------------------------- #
# CSV
# --------------------------------------------------------------------------- #
EXTRA_ORDER = (["valuta", "uplata", "fond_dobitaka", "listica"]
               + [f"dobitnika_kat{i}" for i in range(1, 5)]
               + [f"iznos_kat{i}" for i in range(1, 5)])


def fmt(v):
    return int(v) if isinstance(v, float) and v.is_integer() else v


def write_csv(rows, path):
    rows.sort(key=lambda r: datetime.strptime(f"{r['datum']} {r['vrijeme']}", "%d.%m.%Y %H:%M"))
    extra = [k for k in EXTRA_ORDER if any(k in r for r in rows)]
    head = ["godina", "kolo", "datum", "vrijeme"] + [f"broj_{i}" for i in range(1, NUM_COUNT + 1)] \
           + ["izvuceno_redom"] + extra
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(head)
        for r in rows:
            nums = (r["brojevi"] + [""] * NUM_COUNT)[:NUM_COUNT]
            w.writerow([r["datum"][-4:], r["kolo"], r["datum"], r["vrijeme"], *nums,
                        " ".join(map(str, r.get("redom") or [])), *[fmt(r.get(k, "")) for k in extra]])


def fetch_latest(headed, debug_dir="debug"):
    """Dnevni nacin: zadnjih 10 kola iz pocetnog HTML-a (`const settings`), bez klikanja."""
    import requests
    try:
        r = requests.get(URL, timeout=30, headers={
            "User-Agent": UA, "Accept-Language": "hr-HR,hr;q=0.9,en;q=0.8",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"})
        print(f"requests: HTTP {r.status_code}, {len(r.text)} B", file=sys.stderr)
        rows = rows_from_settings(r.text)
        if rows:
            return rows
        dump_debug(debug_dir, "fail_requests", r.text, r.status_code)
    except Exception as e:
        print(f"requests greska: {e}", file=sys.stderr)

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.exit("pip install playwright && playwright install chromium")
    with sync_playwright() as p:
        browser, ctx = new_context(p, headed)
        page = ctx.new_page()
        resp = page.goto(URL, wait_until="domcontentloaded", timeout=60000)
        html, t0 = "", time.time()
        while time.time() - t0 < 60:               # cekaj izazov/iscrtavanje
            html = page.content()
            if "const settings" in html or page.locator("div.result-row.ALL_OR_NOTHING").count():
                break
            page.wait_for_timeout(2000)
        status = resp.status if resp else None
        rows = merge(rows_from_settings(html), rows_from_dom(html))
        if not rows:
            dump_debug(debug_dir, "fail_browser", html, status, page)
        browser.close()
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--html", help="parsiraj spremljenu stranicu / page source")
    ap.add_argument("-o", "--output", default="sve_ili_nista.csv")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--od", help="datum od, npr. 17.05.2022")
    ap.add_argument("--do", help="datum do, npr. 05.12.2026")
    ap.add_argument("--latest", action="store_true",
                    help="samo zadnjih 10 kola iz pocetnog HTML-a (brzo; za dnevni run uz --seed)")
    ap.add_argument("--debug-dir", default="debug", help="gdje spremiti dijagnostiku kad dohvat ne uspije")
    ap.add_argument("--seed", help="postojeci CSV (povijest) koji se spaja s novim dohvatom")
    a = ap.parse_args()

    if a.html:
        html = open(a.html, encoding="utf-8", errors="ignore").read()
        rows = merge(rows_from_settings(html), rows_from_dom(html))
    elif a.latest:
        rows = fetch_latest(a.headed, a.debug_dir)
    else:
        rows = fetch_live(a.headed, a.od, a.do, a.debug_dir)

    if a.seed and os.path.exists(a.seed):
        old = rows_from_csv(a.seed)
        print(f"seed: {len(old)} kola, novi dohvat: {len(rows)} kola", file=sys.stderr)
        rows = merge(rows, old)          # novi dohvat ima prednost, seed popunjava praznine
    if not rows:
        sys.exit("Nema kola (stranica se nije ucitala / Incapsula blok). Probaj --headed.")
    write_csv(rows, a.output)
    print(f"Spremljeno {len(rows)} kola -> {a.output}")


if __name__ == "__main__":
    main()

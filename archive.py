#!/usr/bin/env python3
"""Permanent web archive of the Thoracic Oncology Update.

  python archive.py sync     save newly sent Resend broadcasts to issues/
  python archive.py images   save every image not yet saved to images/
  python archive.py build    build site/ from the saved files only

issues/ and images/ are committed to the repository. Once an issue or an image
is saved it is never fetched, overwritten or deleted by this script, so the
site does not change if a post is deleted from X or a broadcast from Resend.
"""
import html
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime
from pathlib import Path

from bs4 import BeautifulSoup, Comment

ROOT = Path(__file__).resolve().parent
ISSUES, IMAGES, OUT = ROOT / "issues", ROOT / "images", ROOT / "site"
IMAGE_INDEX = IMAGES / "index.json"
CFG = json.loads((ROOT / "config.json").read_text())

BLOCKS = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "ul", "ol", "blockquote", "pre"}
KEEP_ATTRS = {"href", "src", "alt", "start"}


def write(path, text):
    path.write_text(text, encoding="utf-8")


def dump(path, obj):
    write(path, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def fetch(url, headers=None, tries=4):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (newsletter archive)", **(headers or {})})
    for n in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or n == tries - 1:
                raise
        except (urllib.error.URLError, TimeoutError):
            if n == tries - 1:
                raise
        time.sleep(2 * (n + 1))


# ---------- 1. issues ----------

def load_issues():
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(ISSUES.glob("*.json"))]


def wanted(b):
    label = f"{b.get('name') or ''} {b.get('subject') or ''}"
    return (b.get("status") == "sent"
            and (b.get("name") or "").startswith(CFG["broadcast_name_prefix"])
            and not re.search(r"\bTEST\b", label))


def strip_subscribe(raw):
    """Remove subscribe and unsubscribe links, which are for email readers only.
    Done before saving, so the address is not in this public repository either."""
    soup = BeautifulSoup(raw, "html.parser")
    for a in soup.select('a[href^="mailto:"], a[href*="UNSUBSCRIBE"]'):
        if a.decomposed or not ("subscribe" in a["href"].lower() or "subscribe" in a.get_text().lower()):
            continue
        p = a.find_parent("p")
        text = p.get_text(" ", strip=True) if p else ""
        if a["href"].startswith("mailto:") and "subscribe" in text.lower() and "compiled from" not in text:
            p.decompose()  # "Was this forwarded to you? To subscribe, email ..."
            continue
        for side in (a.next_sibling, a.previous_sibling):
            if isinstance(side, str) and side.strip() == "·":
                side.extract()
        a.decompose()
    return str(soup)


def save_issue(b):
    m = re.search(r"\d{4}-\d{2}-\d{2}", b["name"])
    day = m.group(0) if m else b["sent_at"][:10]
    slug, n = day, 2
    while (ISSUES / f"{slug}.json").exists():
        slug, n = f"{day}-{n}", n + 1
    write(ISSUES / f"{slug}.html", strip_subscribe(b["html"]))
    dump(ISSUES / f"{slug}.json", {
        "slug": slug, "date": day, "id": b["id"], "name": b["name"],
        "subject": (b.get("subject") or b["name"]).strip(),
        "preview": (b.get("preview_text") or "").strip(), "sent_at": b["sent_at"]})
    print(f"saved issue {slug}")


def sync():
    key = os.environ.get("RESEND_API_KEY")
    if not key:
        print("::warning::RESEND_API_KEY is not set, so new issues were not checked.")
        return
    auth = {"Authorization": f"Bearer {key}"}

    def api(path):
        time.sleep(0.6)  # stay under the Resend rate limit
        return json.loads(fetch("https://api.resend.com" + path, auth))

    known = {i["id"] for i in load_issues()}
    found, after = [], ""
    while True:
        page = api("/broadcasts?limit=100" + after)
        found += page["data"]
        if not page.get("has_more") or not page["data"]:
            break
        after = "&after=" + page["data"][-1]["id"]
    for b in sorted(found, key=lambda b: b["created_at"]):
        if b["id"] in known or b.get("status") != "sent":
            continue
        full = api("/broadcasts/" + b["id"])
        if not wanted(full):
            continue
        if not full.get("html"):
            sys.exit(f"Resend returned no HTML for {full['name']}")
        save_issue(full)


# ---------- 2. images ----------

def load_index():
    return json.loads(IMAGE_INDEX.read_text()) if IMAGE_INDEX.exists() else {}


def image_type(data):
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"GIF8":
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"


def candidates(src):
    """X serves a reduced picture by default, so ask for the original first."""
    if src.startswith("https://pbs.twimg.com/media/") and "?" not in src:
        yield src + "?name=orig"
    yield src


def images():
    index, failed = load_index(), []
    for issue in load_issues():
        soup = BeautifulSoup((ISSUES / f"{issue['slug']}.html").read_text(encoding="utf-8"), "html.parser")
        for n, img in enumerate(soup.find_all("img"), 1):
            src = img.get("src", "")
            if not src.startswith("http") or src in index:
                continue
            problem, gone = "not an image", True
            for url in candidates(src):
                try:
                    data = fetch(url)
                except Exception as e:
                    problem = str(e)
                    gone = gone and getattr(e, "code", 0) in (404, 410)
                    continue
                gone = False
                ext = image_type(data)
                if ext:
                    name = f"{issue['slug']}-{n:02d}.{ext}"
                    (IMAGES / name).write_bytes(data)
                    index[src] = name
                    dump(IMAGE_INDEX, index)
                    print(f"saved image {name} ({len(data) // 1024} KB)")
                    break
            else:
                failed.append(src)
                if gone:  # deleted at the source: report once, then stop asking
                    index[src] = ""
                    dump(IMAGE_INDEX, index)
                print(f"::error::{issue['slug']}: image not saved, {src} ({problem})")
    write(ROOT / ".images-missing", "\n".join(failed)) if failed else (ROOT / ".images-missing").unlink(missing_ok=True)
    print(f"{sum(map(bool, index.values()))} images saved in total, {len(failed)} newly missing")


# ---------- 3. site ----------

def clean(raw, issue, index):
    """Reduce the email layout to plain semantic HTML, keeping text, links and images."""
    soup = BeautifulSoup(raw, "html.parser")
    body = soup.body or soup
    for c in body.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    for el in body.select("[data-skip-in-text], script, style, hr"):
        el.decompose()

    parts = []
    for el in body.find_all(True):
        if any(p.name in BLOCKS for p in el.parents):
            continue
        if el.name in BLOCKS:
            parts.append(el)
        elif el.name == "img":
            parts.append(el.parent if el.parent.name == "a" else el)

    out, title_dropped = [], False
    for el in parts:
        text = el.get_text(" ", strip=True)
        if not text and not el.find("img") and el.name != "img":
            continue
        if el.name == "h1" and not title_dropped and text.lower() == CFG["site_title"].lower():
            title_dropped = True
            continue
        if text == long_date(issue["date"]):
            continue  # already in the page header
        for t in [el] + el.find_all(True):
            t.attrs = {k: v for k, v in t.attrs.items() if k in KEEP_ATTRS}
            if t.name == "a" and not re.match(r"(https?:|mailto:)", t.get("href", "")):
                t.attrs.pop("href", None)
            if t.name == "h1":
                t.name = "h2"
        for img in ([el] if el.name == "img" else el.find_all("img")):
            src = img.get("src", "")
            if index.get(src):
                img["src"] = "../images/" + index[src]
            elif src.startswith("http"):  # never link to somebody else's copy
                box = soup.new_tag("span")
                box["class"] = "missing"
                box.string = "Image not archived: " + (img.get("alt") or "no description")
                img.replace_with(box)
                if img is el:
                    el = box
        for u in el.find_all("u"):
            u.unwrap()
        out.append(f"<figure>{el}</figure>" if el.name in ("a", "img", "span") else str(el))
    return "\n".join(out)


def long_date(day):
    d = date.fromisoformat(day)
    return f"{d:%B} {d.day}, {d.year}"


def page(title, body, up="", desc=""):
    e = html.escape
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<link rel="icon" href="{up}favicon.ico" sizes="32x32">
<link rel="icon" href="{up}favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="{up}apple-touch-icon.png">
<link rel="stylesheet" href="{up}style.css">
<link rel="alternate" type="application/rss+xml" title="{e(CFG['site_title'])}" href="{up}feed.xml">
</head>
<body>
<main>
{body}
</main>
<footer>
<p>{e(CFG['author'])}</p>
<p>{e(CFG['disclaimer'])}</p>
</footer>
</body>
</html>
"""


def build():
    e = html.escape
    shutil.rmtree(OUT, ignore_errors=True)
    (OUT / "issues").mkdir(parents=True)
    shutil.copy(ROOT / "style.css", OUT)
    for icon in (ROOT / "icons").iterdir():
        shutil.copy(icon, OUT)
    shutil.copytree(IMAGES, OUT / "images", ignore=shutil.ignore_patterns("*.json", ".*"))
    index = load_index()
    issues = sorted(load_issues(), key=lambda i: (i["date"], i["sent_at"]), reverse=True)

    for k, i in enumerate(issues):
        nav = ['<a href="../index.html">All issues</a>']
        if k + 1 < len(issues):
            nav.append(f'<a href="{issues[k + 1]["slug"]}.html">Previous issue</a>')
        if k:
            nav.append(f'<a href="{issues[k - 1]["slug"]}.html">Next issue</a>')
        nav = f'<nav>{" ".join(nav)}</nav>'
        content = clean((ISSUES / f"{i['slug']}.html").read_text(encoding="utf-8"), i, index)
        write(OUT / "issues" / f"{i['slug']}.html", page(
            f"{i['subject']} | {CFG['site_title']}",
            f'{nav}\n<article>\n<p class="date">{CFG["site_title"]}, {long_date(i["date"])}</p>\n'
            f'<h1>{e(i["subject"])}</h1>\n{content}\n</article>\n{nav}', "../", i["preview"]))

    rows = "\n".join(
        f'<li><span class="date">{long_date(i["date"])}</span>'
        f'<a href="issues/{i["slug"]}.html">{e(i["subject"])}</a>'
        + (f'<span class="preview">{e(i["preview"])}</span>' if i["preview"] else "") + "</li>"
        for i in issues)
    how = "\n".join(f"<p>{e(p)}</p>" for p in CFG["how_made"])
    write(OUT / "index.html", page(CFG["site_title"], f"""<h1>{e(CFG['site_title'])}</h1>
<p class="date">{e(CFG['author'])}</p>
<p>{e(CFG['intro'])}</p>
<h2>Issues</h2>
<ul class="issues">
{rows}
</ul>
<h2>How each issue is made</h2>
{how}""", desc=CFG["intro"]))

    base = CFG["base_url"].rstrip("/")
    items = "\n".join(
        f"<item><title>{e(i['subject'])}</title><link>{base}/issues/{i['slug']}.html</link>"
        f"<guid>{base}/issues/{i['slug']}.html</guid>"
        f"<pubDate>{datetime.fromisoformat(i['sent_at'][:19].replace(' ', 'T')):%a, %d %b %Y %H:%M:%S +0000}</pubDate>"
        f"<description>{e(i['preview'])}</description></item>" for i in issues)
    write(OUT / "feed.xml", f'<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
          f"<title>{e(CFG['site_title'])}</title><link>{base}/</link>"
          f"<description>{e(CFG['intro'])}</description>\n{items}\n</channel></rss>\n")
    print(f"built {len(issues)} issues")


if __name__ == "__main__":
    for step in sys.argv[1:] or ["sync", "images", "build"]:
        {"sync": sync, "images": images, "build": build}[step]()

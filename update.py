#!/usr/bin/env python3
"""Maintains the addon. Edit accounts.json by hand; everything else goes through here.

  update.py status                       accounts, seen post IDs, unmatched posts
  update.py add --imdb tt123 --title T --year 2026 --post URL [--director D] [--language L]
                [--runtime "98 min"] [--letterboxd URL] [--description TEXT]
  update.py backfill --imdb tt123 --title T --year 2026 --date 2026-09-01
                                         older film whose post link is unknown (approximate date)
  update.py skip --post URL              post is not a film release
  update.py unmatched --post URL --text "..."   film not found yet; retry next run
  update.py build                        regenerate manifest + catalog
"""
import argparse, datetime, json, pathlib, re, sys
ROOT = pathlib.Path(__file__).resolve().parent
CATALOG_ID, MAX_CATALOG, PAGE = "new-digital-releases", 400, 100
WINDOW_DAYS = 183  # the catalog shows only films released digitally in about the last 6 months

def load(n, d):
    p = ROOT / n
    return json.loads(p.read_text("utf-8")) if p.exists() else d
def save(n, v):
    p = ROOT / n
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(v, ensure_ascii=False, indent=2) + "\n", "utf-8")
def post(url):
    m = re.fullmatch(r"https://x\.com/(\w{1,15})/status/(\d+)", url)
    if not m: sys.exit(f"bad post URL: {url}")
    return m[1], m[2]

def ms(day):
    return int(datetime.datetime.fromisoformat(day).replace(tzinfo=datetime.timezone.utc).timestamp() * 1000)

def when(f):
    """Milliseconds: from the first post's ID, else from the approximate date of a backfilled film."""
    if f["posts"]: return (int(post(f["posts"][0])[1]) >> 22) + 1288834974657
    return ms(f["date"])

def build(films):
    films = sorted(films, key=when, reverse=True)
    cutoff = (datetime.datetime.now(datetime.timezone.utc).timestamp() - WINDOW_DAYS * 86400) * 1000
    recent = [f for f in films if when(f) >= cutoff]
    # Films from TMDB (library.json, made by tmdb.py); a film that is also tweeted appears once, dated by the tweet.
    merged = {e["meta"]["id"]: (ms(e["date"]), e["meta"]) for e in load("library.json", []) if ms(e["date"]) >= cutoff}
    for f in recent:
        i = f["imdb"]
        m = {"id": i, "type": "movie", "name": f["title"], "releaseInfo": str(f["year"]),
             "poster": f"https://images.metahub.space/poster/medium/{i}/img",
             "background": f"https://images.metahub.space/background/medium/{i}/img",
             "posterShape": "poster"}
        if f.get("description"): m["description"] = f["description"]
        if f.get("director"): m["director"] = [f["director"]]
        if f.get("runtime"): m["runtime"] = f["runtime"]
        merged[i] = (when(f), {**m, **merged[i][1]} if i in merged else m)
    metas = [m for _, m in sorted(merged.values(), key=lambda t: t[0], reverse=True)][:MAX_CATALOG]
    save("films.json", films)
    save("manifest.json", {
        "id": "io.github.ambient-coder.new-digital-releases", "version": "1.2.0",
        "name": "New Digital Releases",
        "description": "Arthouse and international films newly available digitally, updated daily. "
                       "Uses the TMDB API but is not endorsed or certified by TMDB.",
        "resources": ["catalog"], "types": ["movie"], "idPrefixes": ["tt"],
        "catalogs": [{"type": "movie", "id": CATALOG_ID, "name": "New Digital Releases", "extra": [{"name": "skip"}]}]})
    save(f"catalog/movie/{CATALOG_ID}.json", {"metas": metas[:PAGE]})
    for old in (ROOT / "catalog/movie" / CATALOG_ID).glob("skip=*.json"): old.unlink()
    for n in range(PAGE, len(metas) + PAGE, PAGE):          # further pages; the last one is empty or partial
        save(f"catalog/movie/{CATALOG_ID}/skip={n}.json", {"metas": metas[n:n + PAGE]})
    print(f"{len(films)} tweeted films, {len(metas)} in catalog")

def main():
    ap = argparse.ArgumentParser(); s = ap.add_subparsers(dest="c", required=True)
    s.add_parser("status"); s.add_parser("build")
    a = s.add_parser("add")
    for r in ("imdb", "title", "year", "post"): a.add_argument("--" + r, required=True)
    for o in ("director", "language", "runtime", "letterboxd", "description"): a.add_argument("--" + o)
    b = s.add_parser("backfill")
    for r in ("imdb", "title", "year", "date"): b.add_argument("--" + r, required=True)
    s.add_parser("skip").add_argument("--post", required=True)
    u = s.add_parser("unmatched"); u.add_argument("--post", required=True); u.add_argument("--text", required=True)
    x = ap.parse_args()
    films, state = load("films.json", []), load("state.json", {"seen": {}, "unmatched": []})
    if x.c == "status":
        print(json.dumps({"accounts": load("accounts.json", []), **state}, ensure_ascii=False, indent=2)); return
    if x.c == "backfill":
        if not re.fullmatch(r"tt\d{7,9}", x.imdb): sys.exit("bad IMDb id")
        datetime.date.fromisoformat(x.date)
        if any(f["imdb"] == x.imdb for f in films): print("already listed:", x.title)
        else:
            films.append({"imdb": x.imdb, "title": x.title, "year": int(x.year), "posts": [], "date": x.date,
                          "added": datetime.date.today().isoformat()}); print("added:", x.title)
    elif x.c != "build":
        handle, pid = post(x.post); handle = handle.lower()
        if x.c == "add":
            if not re.fullmatch(r"tt\d{7,9}", x.imdb): sys.exit("bad IMDb id")
            if not re.fullmatch(r"\d{4}", x.year): sys.exit("bad year")
            old = next((f for f in films if f["imdb"] == x.imdb), None)
            if old:
                if x.post not in old["posts"]: old["posts"].append(x.post)
                print("already listed:", old["title"])
            else:
                f = {"imdb": x.imdb, "title": x.title, "year": int(x.year), "posts": [x.post],
                     "added": datetime.date.today().isoformat()}
                f.update({k: getattr(x, k) for k in ("director", "language", "runtime", "letterboxd", "description") if getattr(x, k)})
                films.append(f); print("added:", x.title)
        state["unmatched"] = [p for p in state["unmatched"] if p["post"] != x.post]
        if x.c == "unmatched":
            state["unmatched"].append({"post": x.post, "text": x.text})
        seen = set(state["seen"].get(handle, [])) | {pid}
        state["seen"][handle] = sorted(seen, key=int, reverse=True)[:200]
        save("state.json", state)
    build(films)
main()

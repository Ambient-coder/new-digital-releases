#!/usr/bin/env python3
"""Builds the arthouse & international library from TMDB. Needs TMDB_API_KEY (API key or read token).

A film gets in when its FIRST digital release anywhere was in the last WINDOW_DAYS days, it is a
feature with an IMDb ID, no big studio made it, and either
  - it premiered at a film festival (TMDB notes this on premiere dates), or
  - it is not in English and is well rated by enough people.
"""
import concurrent.futures as cf, datetime as dt, json, os, pathlib, re, sys, time
import urllib.error, urllib.parse, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent
WINDOW_DAYS, MAX_FILMS, PAGE = 183, 300, 100
CATALOG_ID = "arthouse-library"
MIN_RUNTIME = 60
RATED_VOTES, RATED_AVERAGE = 40, 6.8        # the "well rated" route, non-English only
MAX_BUDGET = 40_000_000
TV_MOVIE = 10770
FESTIVAL = re.compile(r"festival|\bfest\b|festspiele|berlinale|cannes|venice|venezia|locarno|sundance|sxsw|tribeca|"
                      r"rotterdam|iffr|\btiff\b|toronto|busan|\bbiff\b|karlovy|san sebasti|telluride|"
                      r"quinzaine|un certain regard|semaine de la critique|visions du r|cph:?dox|idfa|"
                      r"hot docs|fidmarseille|mostra|fespaco|marrakech|el gouna|tallinn|pöff", re.I)
STUDIOS = {"Walt Disney Pictures", "Marvel Studios", "Lucasfilm Ltd.", "Pixar", "20th Century Studios",
           "Warner Bros. Pictures", "New Line Cinema", "DC Studios", "Universal Pictures", "Paramount Pictures",
           "Columbia Pictures", "Sony Pictures Animation", "TriStar Pictures", "Screen Gems", "Illumination",
           "DreamWorks Animation", "Amazon MGM Studios", "Metro-Goldwyn-Mayer", "Lionsgate", "Blumhouse Productions"}

def stop(message):
    print(f"::error title=Library::{message}"); sys.exit(1)

def get(path, **params):
    key = os.environ["TMDB_API_KEY"].strip()
    headers = {"Accept": "application/json"}
    if len(key) > 40: headers["Authorization"] = "Bearer " + key
    else: params["api_key"] = key
    url = f"https://api.themoviedb.org/3/{path}?{urllib.parse.urlencode(params)}"
    for attempt in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:   # never print the URL: it may hold the key
            if e.code == 401: stop("TMDB refused the key (401). Check the TMDB_API_KEY secret.")
            if e.code == 404: return None
            if e.code != 429 and e.code < 500: stop(f"TMDB error {e.code} on {path}")
        except (urllib.error.URLError, TimeoutError): pass
        time.sleep(2 ** attempt)
    stop(f"TMDB did not answer on {path}")

def candidates(today):
    base = {"with_release_type": 4, "release_date.gte": today - dt.timedelta(days=WINDOW_DAYS),
            "release_date.lte": today, "primary_release_date.gte": f"{today.year - 2}-01-01",
            "with_runtime.gte": MIN_RUNTIME, "vote_count.gte": 3, "include_adult": "false",
            "sort_by": "popularity.desc"}
    ids = set()
    # A region is needed for the digital date to be the one that is filtered on; details are re-checked below.
    for region in ("", "US", "GB", "FR", "DE", "IT", "ES", "JP", "KR", "BR", "NL", "SE", "CA", "AU"):
        page = pages = 1
        while page <= min(pages, 25):
            d = get("discover/movie", page=page, **base, **({"region": region} if region else {}))
            ids.update(m["id"] for m in d["results"]); pages = d["total_pages"]; page += 1
    return ids

def judge(m, today):
    """Return the first digital date if the film belongs in the library, else None."""
    dates = [r for c in m["release_dates"]["results"] for r in c["release_dates"]]
    digital = sorted(r["release_date"][:10] for r in dates if r["type"] == 4)
    if not digital or not (m.get("external_ids") or {}).get("imdb_id"): return None
    first = digital[0]
    if not (today - dt.timedelta(days=WINDOW_DAYS)).isoformat() <= first <= today.isoformat(): return None
    if (m.get("runtime") or 0) < MIN_RUNTIME or any(g["id"] == TV_MOVIE for g in m["genres"]): return None
    if (m.get("budget") or 0) > MAX_BUDGET: return None
    if STUDIOS & {c["name"] for c in m["production_companies"]}: return None
    festival = any(r["type"] == 1 and FESTIVAL.search(r.get("note") or "") for r in dates)
    rated = (m["original_language"] != "en" and m["vote_count"] >= RATED_VOTES and m["vote_average"] >= RATED_AVERAGE)
    return first if festival or rated else None

def meta(m, first):
    i = m["external_ids"]["imdb_id"]
    x = {"id": i, "type": "movie", "name": m["title"], "releaseInfo": (m.get("release_date") or first)[:4],
         "posterShape": "poster", "description": m.get("overview") or "",
         "genres": [g["name"] for g in m["genres"]], "runtime": f'{m["runtime"]} min',
         "poster": f'https://image.tmdb.org/t/p/w500{m["poster_path"]}' if m.get("poster_path")
                   else f"https://images.metahub.space/poster/medium/{i}/img",
         "director": [c["name"] for c in m["credits"]["crew"] if c["job"] == "Director"]}
    if m.get("backdrop_path"): x["background"] = f'https://image.tmdb.org/t/p/w1280{m["backdrop_path"]}'
    return x

def write(metas):
    folder = ROOT / "catalog/movie"; (folder / CATALOG_ID).mkdir(parents=True, exist_ok=True)
    for old in (folder / CATALOG_ID).glob("skip=*.json"): old.unlink()
    for n in range(0, max(len(metas), 1) + PAGE, PAGE):
        p = folder / (f"{CATALOG_ID}/skip={n}.json" if n else f"{CATALOG_ID}.json")
        p.write_text(json.dumps({"metas": metas[n:n + PAGE]}, ensure_ascii=False, indent=1) + "\n", "utf-8")

def main():
    if not os.environ.get("TMDB_API_KEY", "").strip():
        print("::notice title=Library::No TMDB_API_KEY secret yet, so nothing was built."); return
    today = dt.datetime.now(dt.timezone.utc).date()
    ids = candidates(today)
    detail = lambda i: get(f"movie/{i}", append_to_response="release_dates,external_ids,credits")
    with cf.ThreadPoolExecutor(8) as ex: films = [m for m in ex.map(detail, ids) if m]
    kept = {}
    for m in films:
        first = judge(m, today)
        if first: kept[m["external_ids"]["imdb_id"]] = (first, m["popularity"], m)
    chosen = sorted(kept.values(), key=lambda t: t[:2], reverse=True)[:MAX_FILMS]
    print(f"::notice title=Library::{len(ids)} candidates, {len(kept)} kept, {len(chosen)} listed")
    if len(chosen) < 10: stop("Suspiciously few films; keeping the previous library.")
    write([meta(m, first) for first, _, m in chosen])
    for first, _, m in chosen[:40]: print(first, m["original_language"], m["title"])

if __name__ == "__main__": main()

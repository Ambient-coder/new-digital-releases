#!/usr/bin/env python3
"""Builds the arthouse & international library from TMDB. Needs TMDB_API_KEY (API key or read token).

A film gets in when its FIRST digital release anywhere was in the last WINDOW_DAYS days, it is a
feature with an IMDb ID, no big studio made it, and either
  - it premiered at a major film festival (TMDB notes this on premiere dates), or
  - it is not in English and is well liked, with a lower bar if a smaller festival showed it.
Films that belong to a franchise are left out.
"""
import concurrent.futures as cf, datetime as dt, json, os, pathlib, re, sys, time
import urllib.error, urllib.parse, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent
WINDOW_DAYS, MAX_FILMS = 183, 300
MIN_RUNTIME = 60
RATED_VOTES, RATED_AVERAGE = 40, 6.8        # the "well rated" route, non-English only
MAX_BUDGET = 40_000_000
TV_MOVIE = 10770
# Major festivals are enough by themselves; smaller ones only count for well-liked films not in English.
MAJOR = re.compile(r"berlin|cannes|venice|venezia|biennale|locarno|sundance|sxsw|south by southwest|tribeca|"
                   r"rotterdam|iffr|\btiff\b|toronto|busan|\bbiff\b|karlovy|san sebasti|donostia|telluride|"
                   r"new york film|\bnyff\b|london film|\bbfi\b|quinzaine|directors.? fortnight|un certain regard|"
                   r"semaine de la critique|critics.? week|visions du r|cph:?dox|idfa|hot docs|true/false|"
                   r"fidmarseille|s[ãa]o paulo|fespaco|marrake|gouna|cairo|carthage|red sea|tallinn|p[öo]ff|"
                   r"tokyo international|rome film|torino|annecy|g[öo]teborg|sarajevo|thessaloniki|mar del plata", re.I)
FESTIVAL = re.compile(r"festival|\bfest\b|festspiele|mostra", re.I)
SMALL_VOTES, SMALL_AVERAGE = 10, 6.3
ACTION = 28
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
    if m.get("belongs_to_collection"): return None       # franchises and sequels
    notes = [r.get("note") or "" for r in dates if r["type"] == 1]
    if any(MAJOR.search(n) for n in notes): return first
    if m["original_language"] == "en": return None
    votes, average = m["vote_count"], m["vote_average"]
    if any(FESTIVAL.search(n) for n in notes) and votes >= SMALL_VOTES and average >= SMALL_AVERAGE: return first
    if votes >= RATED_VOTES and average >= RATED_AVERAGE and ACTION not in {g["id"] for g in m["genres"]}: return first
    return None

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

def write(entries):
    """library.json holds TMDB's films; update.py mixes them with the tweeted ones into the catalog."""
    (ROOT / "library.json").write_text(json.dumps(entries, ensure_ascii=False, indent=1) + "\n", "utf-8")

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
    write([{"date": first, "meta": meta(m, first)} for first, _, m in chosen])
    for first, _, m in chosen[:40]: print(first, m["original_language"], m["title"])

if __name__ == "__main__": main()

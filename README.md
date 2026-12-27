# New Digital Releases

A film catalog addon for Nuvio and Stremio, updated daily from release posts on X.

**Install link:** https://ambient-coder.github.io/new-digital-releases/manifest.json

In Nuvio: Settings → Addons → Add Addon, then paste the link.

It lists films only and provides no streams. To follow more X accounts, add their
handles to `accounts.json`. `films.json` holds every film; `update.py` rebuilds the addon.

## Arthouse & international library

Mixed into the same catalog as the films from X. `tmdb.py` runs daily on GitHub Actions and lists films first released digitally in the last
6 months that premiered at a festival or are well-rated and not in English. The filters are at
the top of the file. It needs a repository secret named `TMDB_API_KEY`.

This product uses the TMDB API but is not endorsed or certified by TMDB.

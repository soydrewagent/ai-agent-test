import re
import difflib
from urllib.parse import urlparse, urlunparse


def _normalize_url(url):
    try:
        p = urlparse(url)
        return urlunparse((p.scheme, p.netloc.lower(), p.path.rstrip("/"), "", "", ""))
    except Exception:
        return url.lower().strip()


def _normalize_title(title):
    title = title.lower()
    title = re.sub(r"[^\w\s]", "", title)
    return re.sub(r"\s+", " ", title).strip()


def deduplicate(articles):
    # Stage 1: exact URL dedup
    seen_urls = set()
    stage1 = []
    for a in articles:
        norm = _normalize_url(a["url"])
        if norm not in seen_urls:
            seen_urls.add(norm)
            stage1.append(a)

    # Stage 2: fuzzy title dedup
    kept = []
    for candidate in stage1:
        c_title = _normalize_title(candidate["title"])
        duplicate = False
        for i, existing in enumerate(kept):
            e_title = _normalize_title(existing["title"])
            ratio = difflib.SequenceMatcher(None, c_title, e_title).ratio()
            if ratio >= 0.85:
                # keep whichever has a longer description
                if len(candidate["description"]) > len(existing["description"]):
                    kept[i] = candidate
                duplicate = True
                break
        if not duplicate:
            kept.append(candidate)

    return kept

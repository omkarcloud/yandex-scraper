"""Raw Yandex answers -> clean dicts for every /yandex/* endpoint. Pure
functions, no I/O. Fixtures (yandex/fixtures/) were captured 2026-12-01.

    parse_report          the search report (GET /search/report_alice)
    parse_jsonproxy       the plain result rows (GET /search/jsonproxy)
    parse_images_page     the images page of the Yandex app
    parse_reverse_page    the same page for a search by picture
    parse_videos          the video page's JSON call
    parse_suggestions     the search box's call

The search report is the engine's own working document: beside what a
result page shows it carries ranking scores, model markers and the names
of Yandex's servers. None of that is read here; a row holds what the
result page shows of it.
"""
import html as _html
import json
import re
from urllib.parse import parse_qsl, parse_qs, urlencode, urlsplit, urlunsplit

from scraper_utils import dates
from scraper_utils.text import clean, plain
from scraper_utils.values import as_dict, as_list, g
from scraper_utils.values import number, scaled_number
from scraper_utils.values import to_int_round as to_int

WEB_PAGE_SIZE = 10
MAPS_ORG = "https://yandex.com/maps/org/"

_MARKS = re.compile("\x07[\\[\\]()]")
_STATE = re.compile(r'data-state="([^"]{200,})"')
_SIZE = re.compile(r"(\d+)\s*[×x]\s*(\d+)")
_EXT = re.compile(r"\.(jpe?g|png|gif|webp|bmp|svg|avif)(?:$|[?#&/])", re.I)
_WORD_SCALE = re.compile(r"\s*([mb])ln\b", re.I)


# ---- small helpers -------------------------------------------------------------------

def text_of(value):
    """Plain text of a title or snippet: Yandex's highlight marks (the
    control character 0x07 with a bracket), <b> tags and HTML entities
    taken out. None when nothing is left."""
    if isinstance(value, (list, tuple)):
        value = " ".join(str(v) for v in value if v)
    if not isinstance(value, str):
        return None
    return plain(_MARKS.sub("", value))


def absolute(link, host="yandex.com"):
    """'//host/x' and '/x' -> a full https link; None for an empty value."""
    if not isinstance(link, str) or not link.strip():
        return None
    link = link.strip()
    if link.startswith("//"):
        return "https:" + link
    if link.startswith("/"):
        return f"https://{host}{link}"
    return link


def day_first(value):
    """'28/8/2026' (day first, as the report writes a result's date) -> '2026-08-28'."""
    m = re.fullmatch(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*", str(value or ""))
    if not m:
        return None
    day, month, year = (int(x) for x in m.groups())
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return None
    return f"{year:04d}-{month:02d}-{day:02d}"


def epoch_day(seconds):
    """Epoch seconds -> 'YYYY-MM-DD' (UTC); None for 0 and junk."""
    stamp = dates.epoch_utc(to_int(seconds))
    return stamp[:10] if stamp else None


def domain_of(link, grouped=None):
    """The site a result is on: the report's own grouping name
    ('cambridge.org' for dictionary.cambridge.org) when the link's host is
    that domain or sits under it, else the link's host without 'www.'. The
    report files a site's own official result under a label such as
    'UngroupVital61.com', which names no site (seen 2026-12-01 on
    "Starbucks" and "iPhone 17 Pro")."""
    host = (urlsplit(link).hostname or "").lower() if isinstance(link, str) else ""
    grouped = (clean(grouped) or "").lower()
    if grouped and host and (host == grouped or host.endswith("." + grouped)):
        return grouped
    if host:
        return host[4:] if host.startswith("www.") else host
    return grouped or None


_YANDEX_TRACKING = {("utm_source", "yandexsmartcamera"), ("utm_medium", "organic")}


def untracked(link):
    """A page link as the search by picture hands it out, without the two
    params Yandex adds to every one of them (utm_source=yandexsmartcamera,
    utm_medium=organic). A link without Yandex's mark is left as it is."""
    if not isinstance(link, str) or "utm_source=yandexsmartcamera" not in link:
        return link
    parts = urlsplit(link)
    kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if (k, v) not in _YANDEX_TRACKING]
    return urlunsplit(parts._replace(query=urlencode(kept, doseq=True)))


def _loads(value):
    if not isinstance(value, str):
        return None
    try:
        return json.loads(value)
    except ValueError:
        return None


def _file_type(link):
    m = _EXT.search(link or "")
    if not m:
        return None
    ext = m.group(1).lower()
    return "jpg" if ext == "jpeg" else ext


# ---- the search report ---------------------------------------------------------------

def _attrs(doc):
    """A document's attributes as {key: [values]} (a key repeats)."""
    out = {}
    for item in as_list(g(doc, "ArchiveInfo", "GtaRelatedAttribute")):
        if isinstance(item, dict) and item.get("Key"):
            out.setdefault(item["Key"], []).append(item.get("Value"))
    return out


def _documents(raw, *names):
    """(group, document, attributes) of every document in the groupings named."""
    for grouping in as_list(g(raw, "report", "Grouping")):
        if not isinstance(grouping, dict) or grouping.get("Attr") not in names:
            continue
        for group in as_list(grouping.get("Group")):
            for doc in as_list(as_dict(group).get("Document")):
                if isinstance(doc, dict):
                    yield group, doc, _attrs(doc)


def _serp_data(attrs):
    """The JSON objects of a document's _SerpData attributes."""
    return [d for d in (_loads(v) for v in attrs.get("_SerpData", [])) if isinstance(d, dict)]


def _snippets(attrs):
    """{kind: value} over every Snippet attribute of a document."""
    out = {}
    for value in attrs.get("Snippet", []):
        data = _loads(value)
        if isinstance(data, dict):
            for kind, item in data.items():
                out.setdefault(kind, item)
    return out


def _breadcrumbs(attrs):
    menu = _loads((attrs.get("_UrlMenu") or [None])[0])
    out = []
    for item in as_list(menu):
        if isinstance(item, (list, tuple)) and len(item) >= 2 and item[0]:
            out.append({"name": text_of(item[1]), "link": item[0]})
    return out


def _sub_links(snippets, serp_data):
    """The links under a result: [{title, link, description}]. The `bno`
    snippet carries a line of text per link, `sitelinks` the bare pairs."""
    rows = as_list(g(snippets, "bno", "features", "data")) or as_list(snippets.get("sitelinks"))
    if not rows:
        rows = next((as_list(d.get("data")) for d in serp_data if "columns" in d and "data" in d), [])
    out, seen = [], set()
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 2 or not row[0] or row[0] in seen:
            continue
        seen.add(row[0])
        out.append({"title": text_of(row[1]), "link": row[0], "description": text_of(row[2]) if len(row) > 2 else None})
    return out


def _page_rating(snippets):
    """The star rating a page declares about itself (its own markup)."""
    features = as_dict(g(snippets, "snip_rating", "features"))
    value = number(features.get("ratingValue"))
    if value is None:
        return None
    return {"value": value, "best": number(features.get("bestRating")), "count": to_int(features.get("ratingCount"))}


def _site_rating(snippets):
    """The rating Yandex's own users gave the site (shop or service)."""
    for kind in ("ecom_offers_rating", "ugc_services_unisearch_rating"):
        features = as_dict(g(snippets, kind, "features"))
        if number(features.get("rating")) is not None:
            return {"value": number(features.get("rating")), "count": to_int(features.get("overall_rate_cnt")),
                    "is_marketplace": bool(features.get("is_marketplace"))}
    return None


def _description(doc, snippets):
    info = as_dict(doc.get("ArchiveInfo"))
    passages = [text_of(p) for p in as_list(info.get("Passage"))]
    found = " ".join(p for p in passages if p) or text_of(info.get("Headline"))
    if found:
        return found
    for item in snippets.values():      # a meta-description snippet of a page with no passage
        hl = g(item, "snippet", "__hl") if isinstance(item, dict) else None
        if text_of(hl):
            return text_of(hl)
    return None


def _result(group, doc, attrs, rank):
    info = as_dict(doc.get("ArchiveInfo"))
    link = info.get("Url")
    snippets = _snippets(attrs)
    serp_data = _serp_data(attrs)
    missing = next((as_list(d.get("words")) for d in serp_data if d.get("src") == "missing_words"), [])
    return {
        "rank": rank,
        "title": text_of(info.get("Title")),
        "link": link,
        "display_link": text_of((attrs.get("_HilitedUrl") or [None])[0]),
        "domain": domain_of(link, as_dict(group).get("CategoryName")),
        "description": _description(doc, snippets),
        "date": day_first(g(snippets, "robot_date", "features", "RobotDate")),
        "language": clean((attrs.get("lang") or [None])[0]),
        "breadcrumbs": _breadcrumbs(attrs),
        "sub_links": _sub_links(snippets, serp_data),
        "rating": _page_rating(snippets),
        "site_rating": _site_rating(snippets),
        "missing_words": [w.get("word") for w in missing if isinstance(w, dict) and w.get("word")],
    }


def _results(raw, page):
    """The result rows. They sit in the grouping `d`; with a `site` filter
    the report names that grouping with an empty string."""
    out = []
    for group, doc, attrs in _documents(raw, "d", ""):
        link = g(doc, "ArchiveInfo", "Url")
        if not isinstance(link, str) or not link.startswith(("http://", "https://")):
            continue        # placeholders of the page's own blocks (the AI answer's slot)
        out.append(_result(group, doc, attrs, (page - 1) * WEB_PAGE_SIZE + len(out) + 1))
    return out


def _corrected_query(raw):
    for _group, _doc, attrs in _documents(raw, "wizplace"):
        for data in _serp_data(attrs):
            items = as_list(g(data, "wizplace_data", "misspell", "items"))
            if items and isinstance(items[0], dict) and items[0].get("clear_text"):
                return clean(items[0]["clear_text"])
    return None


def _related_searches(raw):
    out = []
    for _group, _doc, attrs in _documents(raw, "request_extensions", "wizplace"):
        for data in _serp_data(attrs):
            for item in as_list(g(data, "data", "wizplace_data", "bottom")):
                text = clean(as_dict(item).get("text"))
                if text and text not in out:
                    out.append(text)
    return out


def _panel_image(item):
    item = as_dict(item)
    return {
        "image": item.get("original") or absolute(item.get("thmb_href")),
        "width": to_int(g(item, "original_size", "width")),
        "height": to_int(g(item, "original_size", "height")),
        "source_link": item.get("src_page_url"),
    }


def _knowledge_panel(raw):
    for _group, _doc, attrs in _documents(raw, "entity_search"):
        for data in _serp_data(attrs):
            base = as_dict(data.get("base_info"))
            if not (base.get("title") or base.get("name")):
                continue
            source = as_dict(base.get("description_source") or base.get("source"))
            images = [_panel_image(i) for i in as_list(data.get("image_gallery"))]
            related = []
            for block in as_list(data.get("related_object")):
                for obj in as_list(as_dict(block).get("object")):
                    obj = as_dict(obj)
                    if obj.get("title") or obj.get("name"):
                        related.append({"name": clean(obj.get("title") or obj.get("name")), "type": clean(obj.get("type")),
                                        "list": clean(as_dict(block).get("list_name")),
                                        "image": absolute(g(obj, "image", "avatar"))})
            return {
                "id": clean(base.get("id")),
                "name": clean(base.get("title") or base.get("name")),
                "type": clean(base.get("type")),
                "description": clean(base.get("description")),
                "source": {"name": clean(source.get("name")), "link": source.get("url")} if source else None,
                "wikipedia_links": as_list(g(base, "ids", "wikipedia")),
                "image": images[0]["image"] if images else None,
                "images": images,
                "related": related,
            }
    return None


def _report_image(item):
    item = as_dict(item)
    return {
        "title": text_of(item.get("raw_pass") or g(item, "passages", 0, "title")),
        "description": text_of(item.get("raw_text")),
        "image": item.get("img_href") or item.get("url"),
        "width": to_int(item.get("img_w")),
        "height": to_int(item.get("img_h")),
        "file_type": clean(item.get("img_type")),
        "size_bytes": to_int(item.get("img_size_bytes")),
        "thumbnail": absolute(item.get("thmb_href")),
        "source": {"domain": clean(item.get("html_host")), "link": item.get("html_href")},
    }


def _images_block(raw):
    for _group, _doc, attrs in _documents(raw, "iwiz"):
        for data in _serp_data(attrs):
            if isinstance(data.get("images"), list):
                return [_report_image(i) for i in data["images"] if isinstance(i, dict)]
    return []


def _report_video(item):
    item = as_dict(item)
    channel = as_dict(item.get("clip_channel_data"))
    title = item.get("raw_title_long") or (as_list(item.get("raw_title")) or [None])[0]
    return {
        "title": text_of(title),
        "link": item.get("clip_href") or item.get("VisibleURL"),
        "host": clean(item.get("green_host")) or clean(item.get("VisibleHost")),
        "channel": {"name": clean(channel.get("name") or item.get("clip_channel")),
                    "link": channel.get("orig_url")} if (channel or item.get("clip_channel")) else None,
        "description": text_of(item.get("raw_pass") or item.get("pass")),
        "duration_seconds": to_int(item.get("MediaDuration") or item.get("dur")),
        "likes": to_int(item.get("likes")),
        "date": epoch_day(item.get("mtime_ts")),
        "thumbnail": absolute(item.get("thmb_href")),
        "preview_link": g(item, "previews_map", "default", "url"),
        "width": to_int(item.get("cwidth")),
        "height": to_int(item.get("cheight")),
    }


def _videos_block(raw):
    for _group, _doc, attrs in _documents(raw, "vwiz"):
        for data in _serp_data(attrs):
            if isinstance(data.get("clips"), list):
                return [_report_video(c) for c in data["clips"] if isinstance(c, dict)]
    return []


def _place(group, doc, attrs):
    info = as_dict(doc.get("ArchiveInfo"))
    first = lambda key: (attrs.get(key) or [None])[0]       # noqa: E731
    rubrics = [clean(as_dict(r).get("name")) for r in as_list(_loads(first("rubrics")))]
    lon, lat = None, None
    parts = str(first("ll") or "").split(",")
    if len(parts) == 2:
        lon, lat = number(parts[0]), number(parts[1])
    logo = None
    for value in attrs.get("snippets_json", []):
        template = g(_loads(value), "BusinessImages", "Logo", "urlTemplate")
        if isinstance(template, str):
            logo = template.replace("%s", "orig")
            break
    place_id = clean(as_dict(group).get("CategoryName"))
    return {
        "id": place_id,
        "name": text_of(info.get("Title")),
        "link": MAPS_ORG + place_id if place_id and place_id.isdigit() else None,
        "category": rubrics[0] if rubrics else None,
        "categories": [r for r in rubrics if r],
        "address": clean(first("description")),
        "latitude": lat,
        "longitude": lon,
        "website": info.get("Url") or None,
        "logo": logo,
    }


def _places(raw):
    return [_place(group, doc, attrs) for group, doc, attrs in _documents(raw, "geoobject")]


def parse_report(raw, page=1):
    """The search report -> the result page: rows and blocks."""
    return {
        "corrected_query": _corrected_query(raw),
        "results": _results(raw, page),
        "knowledge_panel": _knowledge_panel(raw),
        "images": _images_block(raw),
        "videos": _videos_block(raw),
        "places": _places(raw),
        "related_searches": _related_searches(raw),
    }


# ---- the plain result rows (the fallback) --------------------------------------------

def parse_jsonproxy(raw, page=1):
    """The jsonproxy answer -> the same shape as parse_report, rows only.
    The app's own promo card (type "wizards") is not a result."""
    results, last_page = [], None
    for block in as_list(as_dict(raw).get("docs")):
        block = as_dict(block)
        last_page = to_int(g(block, "info", "last_page")) if last_page is None else last_page
        for item in as_list(block.get("list")):
            item = as_dict(item)
            link = g(item, "url", "url")
            if item.get("type") or not isinstance(link, str):
                continue
            passages = [text_of(t) for s in as_list(item.get("snippets")) for t in as_list(as_dict(s).get("text"))]
            menu = [{"name": text_of(m.get("visible_url")), "link": m.get("url")}
                    for m in as_list(g(item, "url", "url_menu")) if isinstance(m, dict) and m.get("url")]
            results.append({
                "rank": (page - 1) * WEB_PAGE_SIZE + len(results) + 1,
                "title": text_of(g(item, "info", "title")),
                "link": link,
                "display_link": text_of(g(item, "url", "visible_url")),
                "domain": clean(g(item, "url", "visible_domain")) or urlsplit(link).hostname,
                "description": " ".join(p for p in passages if p) or None,
                "date": None,
                "language": clean((as_list(g(item, "info", "lang")) or [None])[0]),
                "breadcrumbs": menu,
                "sub_links": [],
                "rating": None,
                "site_rating": None,
                "missing_words": [],
            })
    return {
        "corrected_query": None,
        "results": results,
        "knowledge_panel": None,
        "images": [],
        "videos": [],
        "places": [],
        "related_searches": [],
        "last_page": last_page + 1 if last_page is not None else None,
    }


# ---- the images page -----------------------------------------------------------------

def page_state(text):
    """The `initialState` object of an images page (the JSON its
    data-state attribute carries); None when the page has none."""
    for match in _STATE.finditer(text or ""):
        try:
            state = json.loads(_html.unescape(match.group(1)))
        except ValueError:
            continue
        if isinstance(state, dict) and isinstance(state.get("initialState"), dict):
            return state["initialState"]
    return None


def _sized(item):
    item = as_dict(item)
    return {"image": item.get("url"), "width": to_int(item.get("w")), "height": to_int(item.get("h")),
            "size_bytes": to_int(item.get("fileSizeInBytes"))}


def _image(entity):
    entity = as_dict(entity)
    snippet = as_dict(entity.get("snippet"))
    viewer = as_dict(entity.get("viewerData"))
    link = entity.get("origUrl")
    preview = as_dict((as_list(viewer.get("preview")) or [None])[0])
    other, seen = [], {link}
    for item in as_list(viewer.get("dups")):
        sized = _sized(item)
        if sized["image"] and sized["image"] not in seen:
            seen.add(sized["image"])
            other.append(sized)
    return {
        "id": clean(entity.get("id")),
        "title": text_of(snippet.get("title")) or text_of(entity.get("alt")),
        "description": text_of(g(viewer, "snippet", "text")) or text_of(snippet.get("text")),
        "image": link,
        "width": to_int(entity.get("origWidth")),
        "height": to_int(entity.get("origHeight")),
        "file_type": _file_type(link),
        "size_bytes": to_int(preview.get("fileSizeInBytes")),
        "thumbnail": absolute(entity.get("image")),
        "is_animated": bool(entity.get("gifLabel")),
        "source": {"domain": clean(snippet.get("domain")), "link": untracked(snippet.get("url"))},
        "other_sizes": other,
    }


def _entities(state):
    items = as_dict(g(state, "serpList", "items"))
    entities = as_dict(items.get("entities"))
    keys = [k for k in as_list(items.get("keys")) if k in entities] or list(entities)
    return [entities[k] for k in keys if isinstance(entities[k], dict)]


def _has_next(state, rows):
    return bool(rows) and bool(g(state, "serpList", "navi", "next")) and not g(state, "serpList", "isEmptyPage")


def parse_images_page(text):
    """The images page -> {corrected_query, images, has_next}. (The app's
    page carries no related-search tags; the desktop page's first page does.)"""
    state = page_state(text)
    if state is None:
        raise ValueError("the images page carries no initialState")
    images = [_image(e) for e in _entities(state)]
    return {
        "corrected_query": clean(g(state, "internalState", "fixedQuery")),
        "images": images,
        "has_next": _has_next(state, images),
    }


# ---- search by picture ---------------------------------------------------------------

def _site(item):
    item = as_dict(item)
    original = as_dict(item.get("originalImage"))
    return {
        "title": text_of(item.get("title")),
        "link": untracked(item.get("url")),
        "domain": clean(item.get("domain")),
        "description": text_of(item.get("description")),
        "thumbnail": absolute(g(item, "thumb", "url")),
        "image": {"link": original.get("url"), "width": to_int(original.get("width")),
                  "height": to_int(original.get("height"))} if original.get("url") else None,
    }


def _thumb(item):
    """A similar picture as the first page's strip carries it (no source page)."""
    item = as_dict(item)
    query = parse_qs(urlsplit(item.get("linkUrl") or "").query)
    link = (query.get("img_url") or [None])[0]
    return {"id": None, "title": text_of(item.get("title")), "description": None, "image": link,
            "width": None, "height": None, "file_type": _file_type(link), "size_bytes": None,
            "thumbnail": absolute(item.get("imageUrl")), "is_animated": False,
            "source": {"domain": None, "link": None}, "other_sizes": []}


def _other_sizes(state):
    out = []
    for group in ("large_dups", "medium_dups", "small_dups"):
        for item in as_list(g(state, "cbirOtherSizes", "items", group)):
            item = as_dict(item)
            size = _SIZE.search(str(item.get("text") or ""))
            if item.get("url"):
                out.append({"image": item["url"], "width": int(size.group(1)) if size else None,
                            "height": int(size.group(2)) if size else None})
    return out


def parse_reverse_page(text):
    """The search-by-picture page -> the pages holding the picture, the
    similar pictures, Yandex's tags for it and the other sizes found.
    `is_unreadable` is true when Yandex could not download the picture."""
    state = page_state(text)
    if state is None:
        raise ValueError("the search-by-picture page carries no initialState")
    preview = as_dict(state.get("cbirPreview"))
    similar = [_image(e) for e in _entities(state)]
    if not similar:
        similar = [_thumb(t) for t in as_list(g(state, "cbirSimilar", "thumbs"))]
    ocr = as_dict(state.get("cbirOcr"))
    return {
        "is_unreadable": bool(preview.get("isCbirEmpty")),
        "yandex_link": preview.get("shareUrl") if preview.get("cbirId") else None,
        "tags": [clean(t.get("text")) for t in as_list(g(state, "cbirTags", "tags")) if isinstance(t, dict) and t.get("text")],
        "text": clean(ocr.get("plainText")) if ocr.get("hasText") else None,
        "pages": [_site(s) for s in as_list(g(state, "cbirSites", "sites"))],
        "similar_images": similar,
        "other_sizes": _other_sizes(state),
        "has_next": _has_next(state, [e for e in _entities(state)]),
    }


# ---- videos --------------------------------------------------------------------------

def _views(text):
    """'301K' -> 301000, '10.7 mln' -> 10700000: the video page writes
    thousands with a K and millions as "mln" (billions as "bln")."""
    if not text:
        return None
    return to_int(scaled_number(_WORD_SCALE.sub(lambda m: m.group(1).upper(), text)))


def _video(item, dup):
    item, dup = as_dict(item), as_dict(dup)
    host = as_dict(dup.get("host"))
    channel = as_dict(host.get("secondPart"))
    player = as_dict(dup.get("player"))
    modified = to_int(dup.get("modifyTime"))
    views_text = clean(g(dup, "views", "text"))
    return {
        "id": clean(item.get("videoId") or dup.get("videoId")),
        "title": clean(dup.get("cleanTitle")) or text_of(dup.get("title")),
        "link": player.get("videoUrl") or host.get("href") or item.get("url") or None,
        "description": text_of(item.get("description")),
        "host": {"name": clean(host.get("title")), "domain": clean(host.get("sourceHost") or host.get("name"))},
        "channel": {"name": clean(channel.get("name")), "link": channel.get("origUrl"),
                    "is_verified": bool(channel.get("isVerified"))} if channel.get("name") else None,
        "duration_seconds": to_int(g(dup, "duration", "value")),
        "views": _views(views_text),
        "date": epoch_day(modified / 1000) if modified else dates.iso_date(dup.get("date")),
        "thumbnail": absolute(g(item, "preview", "posterSrc")),
        "embed_link": player.get("embedUrl") or None,
        "width": to_int(item.get("cwidth")),
        "height": to_int(item.get("cheight")),
        "is_adult": bool(item.get("isAdultDoc")),
    }


def parse_videos(raw):
    """The video call's answer -> {corrected_query, videos, has_next}, the
    rows in the page's own order."""
    results = as_dict(as_dict(raw).get("results"))
    search = as_dict(results.get("search"))
    items = as_dict(g(results, "clips", "items"))
    dups = as_dict(g(results, "clips", "dups"))
    videos, seen = [], set()
    order = [g(i, "props", "videoId") for i in as_list(search.get("serpItems")) if as_dict(i).get("type") == "videoSnippet"]
    for video_id in order or list(items):
        if video_id in seen or video_id not in items:
            continue
        seen.add(video_id)
        videos.append(_video(items[video_id], dups.get(video_id)))
    query, original = clean(search.get("query")), clean(search.get("originalQuery"))
    return {
        "corrected_query": query if query and original and query != original else None,
        "videos": videos,
        "has_next": bool(videos) and bool(search.get("hasNextPage")),
    }


# ---- suggestions ---------------------------------------------------------------------

def parse_suggestions(raw):
    """[typed text, [[kind, text, {...}], ...], {...}] -> the suggested texts, in order."""
    out = []
    for item in as_list(g(raw, 1)):
        text = item[1] if isinstance(item, (list, tuple)) and len(item) >= 2 else item
        text = clean(text) if isinstance(text, str) else None
        if text and text not in out:
            out.append(text)
    return out

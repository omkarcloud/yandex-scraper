"""Offline tests for the Yandex parsers, against the answers captured from
the site on 2026-12-01 (yandex/fixtures/).

    python -m pytest yandex/test_parsers.py -q
"""
import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from yandex import fetch, parsers  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def load(name):
    path = os.path.join(FIXTURES, name)
    if os.path.exists(path):
        text = open(path, encoding="utf-8").read()
    else:
        with gzip.open(path + ".gz", "rt", encoding="utf-8") as handle:
            text = handle.read()
    return json.loads(text) if name.endswith(".json") else text


RESULT_KEYS = ["rank", "title", "link", "display_link", "domain", "description", "date", "language", "breadcrumbs",
               "sub_links", "rating", "site_rating", "missing_words"]
IMAGE_KEYS = ["id", "title", "description", "image", "width", "height", "file_type", "size_bytes", "thumbnail",
              "is_animated", "source", "other_sizes"]


# ---- helpers -------------------------------------------------------------------------

@pytest.mark.parametrize("value, expected", [
    ("\x07[Coffee\x07] - Wikipedia", "Coffee - Wikipedia"),
    ("co\x07(ff\x07)ee mak\x07(e\x07)r", "coffee maker"),
    ("<b>Coffee</b> &amp; Tea", "Coffee & Tea"),
    (["first part", "second"], "first part second"),
    ("", None),
    (None, None),
])
def test_text_of(value, expected):
    assert parsers.text_of(value) == expected


@pytest.mark.parametrize("value, expected", [
    ("28/8/2026", "2026-08-28"),
    ("3/4/2026", "2026-04-03"),         # day first
    ("31/13/2026", None),
    ("2026-08-28", None),
    (None, None),
])
def test_day_first(value, expected):
    assert parsers.day_first(value) == expected


def test_absolute():
    assert parsers.absolute("//avatars.mds.yandex.net/i?id=1") == "https://avatars.mds.yandex.net/i?id=1"
    assert parsers.absolute("/images/search?text=a") == "https://yandex.com/images/search?text=a"
    assert parsers.absolute("https://a.example/x") == "https://a.example/x"
    assert parsers.absolute("") is None


@pytest.mark.parametrize("link, grouped, expected", [
    ("https://en.wikipedia.org/wiki/Coffee", "en.wikipedia.org", "en.wikipedia.org"),
    ("https://www.pexels.com/search/coffee/", "pexels.com", "pexels.com"),
    ("https://dictionary.cambridge.org/dictionary/english/coffee", "cambridge.org", "cambridge.org"),
    ("https://www.starbucks.com/", "UngroupVital61.com", "starbucks.com"),     # a label that names no site
    ("https://www.apple.com/iphone-17-pro/", None, "apple.com"),
    (None, "pexels.com", "pexels.com"),
    (None, None, None),
])
def test_domain_of(link, grouped, expected):
    assert parsers.domain_of(link, grouped) == expected


def test_report_row_of_a_sites_own_result_names_its_site():
    """The report files a site's official result under 'UngroupVital61.com'."""
    report = {"report": {"Grouping": [{"Attr": "d", "Group": [{"CategoryName": "UngroupVital61.com", "Document": [
        {"ArchiveInfo": {"Url": "https://www.starbucks.com/", "Title": "Starbucks Coffee Company",
                         "GtaRelatedAttribute": [{"Key": "_HilitedUrl", "Value": "starbucks.com"}]}}]}]}]}}
    row = parsers.parse_report(report)["results"][0]
    assert (row["link"], row["domain"], row["display_link"]) == ("https://www.starbucks.com/", "starbucks.com", "starbucks.com")


def test_epoch_day():
    assert parsers.epoch_day(1554249600) == "2019-04-03"
    assert parsers.epoch_day(0) is None
    assert parsers.epoch_day("junk") is None


# ---- the search report ---------------------------------------------------------------

def test_report_results():
    parsed = parsers.parse_report(load("report_coffee.json"))
    results = parsed["results"]
    assert len(results) == 10
    assert [r["rank"] for r in results] == list(range(1, 11))
    first = results[0]
    assert list(first) == RESULT_KEYS
    assert first["title"] == "Coffee - Wikipedia"
    assert first["link"] == "https://en.wikipedia.org/wiki/Coffee"
    assert first["display_link"] == "en.wikipedia.org/wiki/Coffee"
    assert first["domain"] == "en.wikipedia.org"
    assert first["description"].startswith("Coffee is a beverage brewed from roasted")
    assert first["date"] == "2026-08-28"
    assert first["language"] == "en"
    assert first["breadcrumbs"] == [{"name": "en.wikipedia.org", "link": "https://en.wikipedia.org/"},
                                    {"name": "Coffee", "link": "https://en.wikipedia.org/wiki/Coffee"}]
    for row in results:
        assert row["link"].startswith("http")
        assert "\x07" not in json.dumps(row)
        assert row["title"] and row["description"]
    assert parsed["corrected_query"] is None


def test_report_rank_follows_the_page():
    parsed = parsers.parse_report(load("report_coffee.json"), page=3)
    assert [r["rank"] for r in parsed["results"]] == list(range(21, 31))


def test_report_knowledge_panel():
    panel = parsers.parse_report(load("report_coffee.json"))["knowledge_panel"]
    assert panel["name"] == "Coffee"
    assert panel["type"] == "Food"
    assert panel["description"].startswith("Beverage brewed from roasted")
    assert panel["source"] == {"name": "en.wikipedia.org", "link": "http://en.wikipedia.org/wiki/Coffee"}
    assert panel["image"].startswith("http")
    assert len(panel["images"]) == 26
    assert panel["images"][0]["width"] == 1200 and panel["images"][0]["height"] == 900
    assert panel["related"][0] == {"name": "Kopi Luwak", "type": "Food", "list": "See also",
                                   "image": "https://avatars.mds.yandex.net/get-entity_search/10812459/1301218329/S60x60"}


def test_report_blocks():
    parsed = parsers.parse_report(load("report_coffee.json"))
    image = parsed["images"][0]
    assert len(parsed["images"]) == 20
    assert image["image"].startswith("https://cosori.com/")
    assert (image["width"], image["height"], image["file_type"], image["size_bytes"]) == (1772, 1036, "png", 3330346)
    assert image["thumbnail"].startswith("https://avatars.mds.yandex.net/")
    assert image["source"]["domain"] == "cosori.com"
    video = parsed["videos"][0]
    assert len(parsed["videos"]) == 10
    assert video["link"] == "http://www.youtube.com/watch?v=7UAoT21eqXI"
    assert video["host"] == "YouTube"
    assert video["channel"] == {"name": "Cowboy Kent Rollins", "link": "http://www.youtube.com/@CowboyKentRollins"}
    assert video["duration_seconds"] == 874 and video["likes"] == 235000 and video["date"] == "2019-04-03"
    place = parsed["places"][0]
    assert len(parsed["places"]) == 10
    assert place["id"] == "104786337324"
    assert place["name"] == "Sweetwaters Coffee & Tea"
    assert place["link"] == "https://yandex.com/maps/org/104786337324"
    assert place["category"] == "Coffee shop"
    assert place["address"] == "United States, Murphy, 102 North Murphy Road, Suite 1021"
    assert (place["latitude"], place["longitude"]) == (33.012733, -96.611917)
    assert place["website"] == "https://www.sweetwaterscafe.com/tx-murphy"
    assert place["logo"].endswith("/orig")


def test_report_spelling_fix_and_missing_words():
    parsed = parsers.parse_report(load("report_misspelled.json"))
    assert parsed["corrected_query"] == "coffee maker reviews"
    assert any(r["missing_words"] == ["reviews"] for r in parsed["results"])
    assert len(parsed["results"]) == 14     # a page may hold more than 10 rows


def test_report_with_a_site_filter():
    """With `site` the rows sit in a grouping the report names ''."""
    parsed = parsers.parse_report(load("report_site_wikipedia.json"))
    assert len(parsed["results"]) == 10
    assert all("wikipedia.org" in r["domain"] for r in parsed["results"])


def test_report_sitelinks_ratings_and_related_searches():
    parsed = parsers.parse_report(load("report_ru_flats.json"))
    with_links = [r for r in parsed["results"] if r["sub_links"]]
    assert len(with_links) == 6
    link = with_links[0]["sub_links"][0]
    assert list(link) == ["title", "link", "description"]
    assert link["link"].startswith("https://") and link["title"]
    assert [r["site_rating"] for r in parsed["results"] if r["site_rating"]][0] == {
        "value": 4.1, "count": 374947, "is_marketplace": True}
    assert [r["rating"] for r in parsed["results"] if r["rating"]][0] == {"value": 4.76, "best": 5, "count": None}
    assert len(parsed["related_searches"]) == 10
    assert parsed["related_searches"][0] == "купить квартиру в москве вторичка"
    assert all(r["language"] == "ru" for r in parsed["results"][:3])


def test_report_without_results():
    parsed = parsers.parse_report(load("report_no_result.json"))
    assert parsed == {"corrected_query": None, "results": [], "knowledge_panel": None, "images": [], "videos": [],
                      "places": [], "related_searches": []}


def test_report_of_junk():
    assert parsers.parse_report({})["results"] == []
    assert parsers.parse_report({"report": {"Grouping": [None, {"Attr": "d", "Group": [{"Document": [{}]}]}]}})["results"] == []


# ---- the plain rows ------------------------------------------------------------------

def test_jsonproxy_rows():
    parsed = parsers.parse_jsonproxy(load("jsonproxy_coffee.json"))
    assert len(parsed["results"]) == 10             # the app's promo card is not a result
    first = parsed["results"][0]
    assert list(first) == RESULT_KEYS
    assert first["title"] == "Coffee Beans Photos, Download The BEST Free Coffee..."
    assert first["link"] == "https://www.pexels.com/search/coffee%20beans/"
    assert first["domain"] == "pexels.com"
    assert "<b>" not in first["description"] and "&amp;" not in json.dumps(parsed)
    assert parsed["last_page"] == 25
    assert set(parsers.parse_report(load("report_coffee.json"))) | {"last_page"} == set(parsed)


def test_jsonproxy_without_results():
    parsed = parsers.parse_jsonproxy(load("jsonproxy_no_result.json"))
    assert parsed["results"] == [] and parsed["last_page"] == 1
    assert parsers.parse_jsonproxy({})["results"] == []


# ---- images --------------------------------------------------------------------------

def test_images_page():
    parsed = parsers.parse_images_page(load("images_puppy_page_2.html"))
    assert len(parsed["images"]) == 30
    assert parsed["has_next"] is True
    image = parsed["images"][0]
    assert list(image) == IMAGE_KEYS
    assert image["id"] == "8986fd0c3310dbbbe0fcbb31869fad0c"
    assert image["image"] == "https://i.pinimg.com/736x/21/a7/b9/21a7b9a5fa8bbaabd3fde7caa288abbe.jpg"
    assert (image["width"], image["height"], image["file_type"], image["size_bytes"]) == (736, 981, "jpg", 215163)
    assert image["thumbnail"].startswith("https://avatars.mds.yandex.net/")
    assert image["description"].startswith("Adorable golden retriever puppy standing")
    assert image["source"] == {"domain": "ru.pinterest.com",
                               "link": "https://ru.pinterest.com/pin/golden-retriever-baby--1035968720522787515/"}
    assert image["other_sizes"][0] == {"image": "https://i.pinimg.com/originals/21/a7/b9/21a7b9a5fa8bbaabd3fde7caa288abbe.jpg?nii=t",
                                       "width": 900, "height": 1200, "size_bytes": 307788}
    assert len({i["id"] for i in parsed["images"]}) == 30


def test_images_spelling_fix():
    parsed = parsers.parse_images_page(load("images_misspelled.html"))
    assert parsed["corrected_query"] == "golden retriever puppy"
    assert len(parsed["images"]) == 30


def test_images_page_past_the_end():
    parsed = parsers.parse_images_page(load("images_empty_page.html"))
    assert parsed["images"] == [] and parsed["has_next"] is False


def test_images_page_that_is_the_captcha():
    with pytest.raises(ValueError):
        parsers.parse_images_page(load("captcha_page.html"))


# ---- search by picture ---------------------------------------------------------------

def test_reverse_page():
    parsed = parsers.parse_reverse_page(load("reverse_page_1.html"))
    assert parsed["is_unreadable"] is False
    assert parsed["tags"] == ["фьорд норвегия", "fjord norway", "nærøyfjord norway", "korolevstvo norvegiya",
                              "geirangerfjord norway"]
    assert len(parsed["pages"]) == 28
    page = parsed["pages"][0]
    assert list(page) == ["title", "link", "domain", "description", "thumbnail", "image"]
    assert page["domain"] == "tr.pinterest.com" and page["link"].startswith("https://tr.pinterest.com/")
    assert page["image"]["link"].startswith("https://i.pinimg.com/") and page["image"]["width"] == 550
    assert len(parsed["similar_images"]) == 40
    assert list(parsed["similar_images"][0]) == IMAGE_KEYS
    assert parsed["similar_images"][0]["width"] == 550
    assert len(parsed["other_sizes"]) == 13
    assert parsed["other_sizes"][0]["width"] == 1400 and parsed["other_sizes"][0]["height"] == 900
    assert parsed["yandex_link"].startswith("https://yandex.com/images/")
    assert parsed["has_next"] is True


def test_reverse_page_links_carry_no_yandex_tracking():
    parsed = parsers.parse_reverse_page(load("reverse_page_1.html"))
    links = [p["link"] for p in parsed["pages"]] + [i["source"]["link"] for i in parsed["similar_images"]]
    assert links and not [link for link in links if link and "yandexsmartcamera" in link]
    assert parsed["pages"][0]["link"] == "https://tr.pinterest.com/ronakspaceo/demo/"


@pytest.mark.parametrize("link, expected", [
    ("https://a.example/p?utm_medium=organic&utm_source=yandexsmartcamera", "https://a.example/p"),
    ("https://a.example/p?id=7&utm_medium=organic&utm_source=yandexsmartcamera", "https://a.example/p?id=7"),
    ("https://a.example/p?utm_medium=email&utm_source=yandexsmartcamera", "https://a.example/p?utm_medium=email"),
    ("https://a.example/p?utm_medium=organic", "https://a.example/p?utm_medium=organic"),     # not Yandex's mark
    (None, None),
])
def test_untracked(link, expected):
    assert parsers.untracked(link) == expected


def test_reverse_page_two_holds_other_rows():
    one = parsers.parse_reverse_page(load("reverse_page_1.html"))
    two = parsers.parse_reverse_page(load("reverse_page_2.html"))
    assert len(two["pages"]) == 106 and len(two["similar_images"]) == 40
    assert not {p["link"] for p in one["pages"]} & {p["link"] for p in two["pages"]}
    assert not {i["id"] for i in one["similar_images"]} & {i["id"] for i in two["similar_images"]}


def test_reverse_page_of_a_picture_yandex_could_not_read():
    parsed = parsers.parse_reverse_page(load("reverse_unreadable.html"))
    assert parsed["is_unreadable"] is True
    assert parsed["pages"] == [] and parsed["similar_images"] == [] and parsed["yandex_link"] is None


# ---- videos --------------------------------------------------------------------------

def test_videos():
    parsed = parsers.parse_videos(load("videos_coffee_page_2.json"))
    assert len(parsed["videos"]) == 18 and parsed["has_next"] is True
    video = parsed["videos"][0]
    assert list(video) == ["id", "title", "link", "description", "host", "channel", "duration_seconds", "views",
                           "date", "thumbnail", "embed_link", "width", "height", "is_adult"]
    assert video["id"] == "9749434716222832708"
    assert video["title"].startswith("Cold Coffee | Iced Cold Coffee in 5 Minutes")
    assert video["link"] == "http://www.youtube.com/watch?v=BtJob9f2Zvc"
    assert video["host"] == {"name": "YouTube", "domain": "www.youtube.com"}
    assert video["channel"] == {"name": "HomeCookingShow", "link": "http://www.youtube.com/@HomeCookingShow",
                                "is_verified": False}
    assert (video["duration_seconds"], video["views"], video["date"]) == (196, 301000, "2025-06-13")
    # the page writes millions as "10.7 mln" (thousands as "181.9K"); a video with no count has none
    assert [v["views"] for v in parsed["videos"]][1:4] == [10700000, 181900, None]
    assert parsers._views("2.7 mln") == 2700000 and parsers._views("1.2 bln") == 1200000000
    assert parsers._views("532") == 532 and parsers._views(None) is None
    assert video["thumbnail"].startswith("https://avatars.mds.yandex.net/")
    assert "\x07" not in json.dumps(parsed)


def test_videos_long_filter_and_last_page():
    parsed = parsers.parse_videos(load("videos_long.json"))
    assert len(parsed["videos"]) == 5 and parsed["has_next"] is False
    assert all(v["duration_seconds"] > 3600 for v in parsed["videos"])


def test_videos_without_results():
    assert parsers.parse_videos(load("videos_no_result.json")) == {"corrected_query": None, "videos": [], "has_next": False}
    assert parsers.parse_videos({})["videos"] == []


# ---- suggestions ---------------------------------------------------------------------

def test_suggestions():
    texts = parsers.parse_suggestions(load("suggestions_coffee_ma.json"))
    assert len(texts) == 10
    assert texts[:2] == ["anomalous coffee machine 2", "coffee machine game"]
    assert parsers.parse_suggestions(load("suggestions_none.json")) == []
    assert parsers.parse_suggestions(None) == []


# ---- the refusal ---------------------------------------------------------------------

def test_is_captcha():
    assert fetch.is_captcha("https://yandex.com/showcaptcha?cc=1", "")
    assert fetch.is_captcha("https://yandex.com/showcaptchafast?d=1", "")
    assert fetch.is_captcha("https://yandex.com/images/app/search?text=a&p=1", load("captcha_page.html"))
    assert fetch.is_captcha("", json.dumps(load("captcha.json")))
    assert not fetch.is_captcha("https://yandex.com/images/app/search?text=a&p=1", load("images_puppy_page_2.html"))
    assert not fetch.is_captcha("", json.dumps(load("jsonproxy_coffee.json")))

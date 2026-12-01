"""Offline tests for the Yandex transport: what counts as a refusal, the
404 of a page past the end, and the fallback exit of a call's last try.

    python -m pytest yandex/test_fetch.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from yandex import fetch  # noqa: E402


class Answer:
    def __init__(self, status=200, text="{}", url="https://yandex.com/x"):
        self.status_code, self.text, self.url = status, text, url


class Session:
    def __init__(self, answers, calls):
        self.answers, self.calls = answers, calls

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": params, "headers": headers, "exit": self.exit})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def close(self):
        pass


@pytest.fixture
def wire(monkeypatch):
    """Sessions that answer from a list, and no waiting between tries."""
    state = {"answers": [], "calls": []}

    def exit_session(exit, impersonate="chrome"):
        session = Session(state["answers"], state["calls"])
        session.exit = exit
        return session

    monkeypatch.setattr(fetch.egress, "exit_session", exit_session)
    monkeypatch.setattr(fetch.retry.time, "sleep", lambda s: None)
    monkeypatch.setattr(config, "MAX_RETRIES", 3)
    monkeypatch.setattr(config, "YANDEX_EXIT", "direct")
    monkeypatch.setattr(config, "YANDEX_FALLBACK_EXIT", "residential:clean-fast")
    fetch._drop_session()
    yield state
    fetch._drop_session()


def test_report_is_sent_as_the_page_sends_its_json_call(wire):
    wire["answers"] += [Answer(text='{"report": {"Grouping": []}}')]
    assert fetch.fetch_report("yandex.com", fetch.web_params("coffee beans", page=2, region=84)) == {"report": {"Grouping": []}}
    call = wire["calls"][0]
    assert call["url"] == "https://yandex.com/search/report_alice"
    assert call["params"] == {"text": "coffee beans", "lr": 84, "p": 1}
    assert call["headers"]["accept"] == "application/json, text/plain, */*"
    assert call["headers"]["referer"] == "https://yandex.com/video/search?text=coffee+beans"
    assert "accept-language" not in call["headers"] and "user-agent" not in call["headers"]     # the session's own
    assert call["exit"] == "direct"


def test_captcha_is_retried_and_the_last_try_rides_the_fallback_exit(wire):
    wire["answers"] += [Answer(text='{"type":"captcha","captcha":{}}'),
                        Answer(text="<html>", url="https://yandex.com/showcaptcha?cc=1"),
                        Answer(text='{"docs": []}')]
    assert fetch.fetch_jsonproxy("yandex.com", {"text": "coffee"}) == {"docs": []}
    assert [c["exit"] for c in wire["calls"]] == ["direct", "direct", "residential:clean-fast"]
    wire["answers"] += [Answer(text='{"docs": []}')]
    fetch.fetch_jsonproxy("yandex.com", {"text": "tea"})
    assert wire["calls"][-1]["exit"] == "direct"        # the fallback served one call, not the thread


def test_captcha_on_every_try_is_blocked(wire):
    wire["answers"] += [Answer(text='{"type":"captcha"}')] * 3
    with pytest.raises(fetch.YandexBlocked):
        fetch.fetch_report("yandex.com", {"text": "coffee"})
    assert len(wire["calls"]) == 3


def test_statuses(wire):
    wire["answers"] += [Answer(status=403)] * 3
    with pytest.raises(fetch.YandexBlocked):
        fetch.fetch_suggestions("coffee")
    wire["answers"] += [Answer(status=500)] * 3
    with pytest.raises(fetch.YandexUpstreamError):
        fetch.fetch_suggestions("coffee")
    wire["answers"] += [Answer(status=400)]
    with pytest.raises(fetch.YandexBadRequest):
        fetch.fetch_suggestions("coffee")
    wire["answers"] += [RuntimeError("reset"), Answer(text='["coffee", [], {}]')]
    assert fetch.fetch_suggestions("coffee") == ["coffee", [], {}]


def test_a_page_past_the_end_answers_none(wire):
    wire["answers"] += [Answer(status=404, text="null"), Answer(status=404, text="<html>404"),
                        Answer(status=404, text="<html>404")]
    assert fetch.fetch_videos("yandex.com", "coffee", page=60) is None
    assert fetch.fetch_images("coffee", page=50) is None
    assert fetch.fetch_jsonproxy("yandex.com", {"text": "coffee", "p": 25}) is None
    assert len(wire["calls"]) == 3      # a 404 is final, not retried


def test_images_and_reverse_links(wire):
    wire["answers"] += [Answer(text='<div data-state="{}">'), Answer(text='<div data-state="{}">')]
    fetch.fetch_images("puppy", page=3, size="large", orientation="square", kind="photo", color="red",
                       file_type="png", time_range="7D", site="pinterest.com")
    fetch.fetch_reverse("https://example.com/a.jpg", page=2)
    images, reverse = wire["calls"]
    assert images["url"] == reverse["url"] == "https://yandex.com/images/app/search"
    assert images["params"] == {"text": "puppy", "p": 2, "isize": "large", "iorient": "square", "type": "photo",
                                "icolor": "red", "itype": "png", "recent": "7D", "site": "pinterest.com"}
    assert reverse["params"] == {"rpt": "imageview", "url": "https://example.com/a.jpg", "cbir_page": "similar", "p": 1}
    assert images["headers"]["sec-fetch-mode"] == "navigate"


def test_videos_and_suggestions_links(wire):
    wire["answers"] += [Answer(text='{"results": {}}'), Answer(text='["a", [], {}]')]
    fetch.fetch_videos("yandex.com", "coffee", page=2, duration="long", time_range="9", sort="tm")
    fetch.fetch_suggestions("coffee ma", limit=50, region=84, language="tr")
    videos, suggest = wire["calls"]
    assert videos["params"] == {"text": "coffee", "format": "json", "p": 1, "request": fetch.VIDEO_REQUEST,
                                "duration": "long", "within": "9", "how": "tm"}
    assert suggest["url"] == "https://yandex.com/suggest/suggest-ya.cgi"
    assert suggest["params"]["part"] == "coffee ma" and suggest["params"]["n"] == 30      # never above what the site serves
    assert suggest["params"]["lr"] == 84 and suggest["params"]["uil"] == "tr" and suggest["params"]["srv"] == "serp_com_desktop"

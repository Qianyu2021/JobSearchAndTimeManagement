import socket
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from xml.sax.saxutils import escape

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import init_db, make_engine
from app.llm import LLMOutputError
from app.models import FundedCompany, SeenNews, User
from app.sources.funding import fetch_jobs
from tests.fake_llm import FakeLLM

FEED = "https://news.example/feed"
SECOND_FEED = "https://other-news.example/feed"
STRIPE_BOARD = "https://boards-api.greenhouse.io/v1/boards/stripe/jobs?content=true"
STRIPE_FIXTURE = Path(__file__).parent / "fixtures" / "sources" / "greenhouse.json"


@pytest.fixture
def session():
    engine = make_engine("sqlite://")
    init_db(engine)
    with Session(engine) as database:
        database.add_all(
            [
                User(email="first@example.com", password_hash="unused"),
                User(email="second@example.com", password_hash="unused"),
            ]
        )
        database.commit()
        yield database
    engine.dispose()


@pytest.fixture
def http(monkeypatch):
    monkeypatch.setattr(
        "app.sources.public_web.socket.getaddrinfo",
        lambda host, port, **_: [
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("1.1.1.1", port))
        ],
    )

    def create(routes):
        requests = []

        def handle(request):
            url = str(request.url)
            requests.append(url)
            assert request.headers["user-agent"] == "JobPilot/0.1"
            assert request.extensions["timeout"]["read"] == 15.0
            result = routes[url]
            return result(request) if callable(result) else result

        return httpx.Client(transport=httpx.MockTransport(handle)), requests

    return create


def _feed(*headlines):
    articles = [
        f"<item><title>{escape(title)}</title><link>https://news.example/article/{index}</link>"
        "<description>&lt;b&gt;News summary&lt;/b&gt;</description>"
        "<pubDate>Wed, 09 Dec 2026 15:54:32 +0000</pubDate></item>"
        for index, title in enumerate(headlines)
    ]
    return httpx.Response(
        200, text=f"<rss version='2.0'><channel>{''.join(articles)}</channel></rss>"
    )


def _item(
    title, company="Stripe", round_name="Series B", industry="Fintech", website=None
):
    return {
        "item_key": sha256(title.lower().encode()).hexdigest(),
        "is_funding": company is not None,
        "company": company,
        "round": round_name,
        "amount": "$40M" if company else None,
        "industry": industry,
        "website": website,
    }


def _missing_boards(slug):
    return {
        f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true": httpx.Response(
            404
        ),
        f"https://api.ashbyhq.com/posting-api/job-board/{slug}": httpx.Response(404),
        f"https://api.lever.co/v0/postings/{slug}?mode=json": httpx.Response(404),
    }


def test_funding_detects_board_persists_and_does_not_reclassify_headlines(
    session, http
):
    llm = FakeLLM(
        {
            "funding_news": [
                {
                    "items": [
                        _item("Stripe raises a Series B round"),
                        _item("General market news", None, None, None),
                    ]
                }
            ]
        }
    )
    client, requests = http(
        {
            FEED: _feed("Stripe raises a Series B round", "General market news"),
            SECOND_FEED: _feed("STRIPE raises a Series B round"),
            STRIPE_BOARD: httpx.Response(200, content=STRIPE_FIXTURE.read_bytes()),
        }
    )
    with client:
        (job,) = fetch_jobs(
            session, 1, llm=llm, feed_urls=(FEED, SECOND_FEED), client=client
        )
        session.commit()
        (rerun,) = fetch_jobs(
            session, 1, llm=llm, feed_urls=(FEED, SECOND_FEED), client=client
        )
    assert job == rerun
    assert job.job.title == "Account Executive, AI Sales"
    assert job.label == "Funded: Stripe (Series B, $40M)"
    company = session.get(FundedCompany, job.funded_company_id)
    assert (
        company.user_id,
        company.company,
        company.board_type,
        company.board_slug,
    ) == (1, "Stripe", "greenhouse", "stripe")
    assert company.announced_at.replace(tzinfo=None) == datetime(
        2026, 12, 9, 15, 54, 32
    )
    assert (
        len(session.scalars(select(SeenNews).where(SeenNews.user_id == 1)).all()) == 2
    )
    assert [call.name for call in llm.calls] == ["funding_news"]
    assert "News summary" in llm.calls[0].messages[-1]["content"]
    assert requests.count(STRIPE_BOARD) == 3


def test_funding_applies_both_filters_and_seen_state_is_user_scoped(session, http):
    reply = {
        "items": [
            _item("Stripe raises Series B"),
            _item("Beta raises seed", "Beta", "Seed"),
            _item("Gamma raises Series B", "Gamma", industry="Biotech"),
        ]
    }
    llm = FakeLLM({"funding_news": [reply, reply]})
    client, _ = http(
        {
            FEED: _feed(
                "Stripe raises Series B", "Beta raises seed", "Gamma raises Series B"
            ),
            STRIPE_BOARD: httpx.Response(200, content=STRIPE_FIXTURE.read_bytes()),
        }
    )
    with client:
        for user_id in (1, 2):
            (job,) = fetch_jobs(
                session,
                user_id,
                llm=llm,
                feed_urls=(FEED,),
                rounds=("series b",),
                industries=(" FINTECH ",),
                client=client,
            )
            assert session.get(FundedCompany, job.funded_company_id).user_id == user_id
            session.commit()
    assert [call.name for call in llm.calls] == ["funding_news", "funding_news"]
    assert [
        (row.user_id, row.company)
        for row in session.scalars(
            select(FundedCompany).order_by(FundedCompany.user_id)
        )
    ] == [(1, "Stripe"), (2, "Stripe")]
    assert len(session.scalars(select(SeenNews)).all()) == 6


def test_funding_falls_back_to_website_careers_link_and_verifies_board(session, http):
    site = "https://acme.example/"
    careers = "https://acme.example/careers"
    board_url = "https://boards-api.greenhouse.io/v1/boards/acmejobs/jobs?content=true"
    payload = STRIPE_FIXTURE.read_bytes().replace(
        b"https://stripe.com/jobs/search?gh_jid=8332467",
        b"https://job-boards.greenhouse.io/acmejobs/jobs/8332467",
    )
    llm = FakeLLM(
        {
            "funding_news": [
                {
                    "items": [
                        _item("Acme raises seed", "Acme", "Seed", website=site),
                        _item(
                            "Empty raises seed",
                            "Empty",
                            "Seed",
                            website="https://empty.example/",
                        ),
                    ]
                }
            ]
        }
    )
    client, requests = http(
        {
            FEED: _feed("Acme raises seed", "Empty raises seed"),
            **_missing_boards("acme"),
            **_missing_boards("empty"),
            site: httpx.Response(200, text='<a href="/careers">Careers</a>'),
            careers: httpx.Response(
                200, text='<iframe src="//job-boards.greenhouse.io/acmejobs"></iframe>'
            ),
            board_url: httpx.Response(200, content=payload),
            "https://empty.example/": httpx.Response(
                200, text='<a href="https://jobs.ashbyhq.com/emptyjobs">Jobs</a>'
            ),
            "https://api.ashbyhq.com/posting-api/job-board/emptyjobs": httpx.Response(
                200, json={"jobs": []}
            ),
        }
    )
    with client:
        (job,) = fetch_jobs(session, 1, llm=llm, feed_urls=(FEED,), client=client)
    acme = session.get(FundedCompany, job.funded_company_id)
    empty = session.scalar(
        select(FundedCompany).where(FundedCompany.company == "Empty")
    )
    assert (acme.careers_url, acme.board_type, acme.board_slug) == (
        careers,
        "greenhouse",
        "acmejobs",
    )
    assert (empty.board_type, empty.board_slug) == (None, None)
    assert requests.index(site) > requests.index(
        "https://api.lever.co/v0/postings/acme?mode=json"
    )
    assert requests.index(careers) < requests.index(board_url)


def test_funding_does_not_mark_unclassified_headlines_seen(session, http):
    llm = FakeLLM({"funding_news": [{"items": []}, {"items": []}]})
    client, _ = http({FEED: _feed("Stripe raises Series B")})
    with client, pytest.raises(LLMOutputError):
        fetch_jobs(session, 1, llm=llm, feed_urls=(FEED,), client=client)
    assert list(session.scalars(select(SeenNews))) == []
    assert list(session.scalars(select(FundedCompany))) == []


def test_funding_batches_new_headlines_with_seen_headlines_in_the_feed(session, http):
    titles = [f"General market story {index}" for index in range(21)]
    new_title = "New general market story"
    outcomes = [_item(title, None, None, None) for title in [*titles, new_title]]
    llm = FakeLLM(
        {
            "funding_news": [
                {"items": outcomes[:20]},
                {"items": outcomes[20:21]},
                {"items": outcomes[21:]},
            ]
        }
    )
    first_client, _ = http({FEED: _feed(*titles)})
    second_client, _ = http({FEED: _feed(*titles, new_title)})
    with first_client:
        assert (
            fetch_jobs(session, 1, llm=llm, feed_urls=(FEED,), client=first_client)
            == []
        )
        session.commit()
    with second_client:
        assert (
            fetch_jobs(session, 1, llm=llm, feed_urls=(FEED,), client=second_client)
            == []
        )
    assert [call.name for call in llm.calls] == ["funding_news"] * 3
    assert new_title in llm.calls[-1].messages[-1]["content"]
    assert titles[-1] not in llm.calls[-1].messages[-1]["content"]
    assert len(session.scalars(select(SeenNews)).all()) == 22

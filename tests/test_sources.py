import socket
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.sources import (
    Board,
    ashby,
    careers_page,
    find_board,
    greenhouse,
    lever,
    rss,
    serpapi,
)
from app.sources.base import (
    SourceConfigError,
    SourceDataError,
    SourceHTTPError,
    SourceRequestError,
    SourceTimeout,
)

FIXTURES = Path(__file__).parent / "fixtures" / "sources"
GREENHOUSE = "https://boards-api.greenhouse.io/v1/boards/stripe/jobs?content=true"
ASHBY = "https://api.ashbyhq.com/posting-api/job-board/ramp"
LEVER = "https://api.lever.co/v0/postings/palantir?mode=json"
RSS = "https://weworkremotely.com/remote-jobs.rss"
CAREERS = "https://www.anthropic.com/careers/jobs"
ANTHROPIC = "https://boards-api.greenhouse.io/v1/boards/anthropic/jobs?content=true"


@pytest.fixture
def http(monkeypatch):
    def resolve(host, port, *, type):
        ip = "127.0.0.1" if host == "blocked.example" else "1.1.1.1"
        return [(socket.AF_INET, type, 0, "", (ip, port))]

    monkeypatch.setattr("app.sources.public_web.socket.getaddrinfo", resolve)

    def build(routes):
        seen = []

        def handle(request):
            seen.append(str(request.url))
            assert request.method == "GET"
            assert request.headers["user-agent"] == "JobPilot/0.1"
            assert request.extensions["timeout"] == dict.fromkeys(
                ("connect", "read", "write", "pool"), 15.0
            )
            result = routes[str(request.url)]
            if isinstance(result, str):
                return httpx.Response(200, content=(FIXTURES / result).read_bytes())
            if callable(result):
                return result(request)
            return result

        return httpx.Client(transport=httpx.MockTransport(handle)), seen

    return build


def test_greenhouse_fixture(http):
    http_client, seen = http({GREENHOUSE: "greenhouse.json"})
    with http_client as client:
        (job,) = greenhouse.fetch_jobs("stripe", client=client)
    assert seen == [GREENHOUSE]
    assert (job.title, job.company, job.location) == (
        "Account Executive, AI Sales",
        "Stripe",
        "San Francisco, CA",
    )
    assert job.url == "https://stripe.com/jobs/search?gh_jid=8332467"
    assert job.description.startswith("Who we are About Stripe Stripe is")
    assert job.posted_date == datetime(2026, 11, 6, 15, 32, 55, tzinfo=UTC)
    assert (job.source_type, job.source_id) == ("greenhouse", "8332467")


def test_ashby_fixture(http):
    http_client, seen = http({ASHBY: "ashby.json"})
    with http_client as client:
        (job,) = ashby.fetch_jobs("ramp", company="Ramp", client=client)
    assert seen == [ASHBY]
    assert (job.title, job.company, job.location) == (
        "Software Engineer, Security, Cloud",
        "Ramp",
        "New York, NY (HQ)",
    )
    assert (
        job.url == "https://jobs.ashbyhq.com/ramp/34413f8d-26bf-4bbc-8ade-eb309a0e2245"
    )
    assert job.description.startswith("ABOUT RAMP\n\nRamp is building")
    assert job.posted_date == datetime(2026, 4, 7, 17, 12, 35, 753000, tzinfo=UTC)
    assert (job.source_type, job.source_id) == (
        "ashby",
        "34413f8d-26bf-4bbc-8ade-eb309a0e2245",
    )


def test_ashby_excludes_unlisted_postings(http):
    payload = {"jobs": [{"isListed": False, "title": "Internal position"}]}
    http_client, seen = http({ASHBY: httpx.Response(200, json=payload)})
    with http_client as client:
        assert ashby.fetch_jobs("ramp", client=client) == []
    assert seen == [ASHBY]


def test_lever_fixture(http):
    http_client, seen = http({LEVER: "lever.json"})
    with http_client as client:
        (job,) = lever.fetch_jobs("palantir", company="Palantir", client=client)
    assert seen == [LEVER]
    assert (job.title, job.company, job.location) == (
        "Administrative Business Partner",
        "Palantir",
        "Singapore, Singapore",
    )
    assert (
        job.url == "https://jobs.lever.co/palantir/6ed76ce8-4156-4b60-b120-403538bd66cd"
    )
    assert "A World-Changing Company" in job.description
    assert "Administrative Business Partner (Foundry)" in job.description
    assert job.posted_date == datetime(2026, 8, 11, 17, 38, 11, 368000, tzinfo=UTC)
    assert (job.source_type, job.source_id) == (
        "lever",
        "6ed76ce8-4156-4b60-b120-403538bd66cd",
    )


def test_rss_fixture(http):
    http_client, seen = http({RSS: "rss.xml"})
    with http_client as client:
        (job,) = rss.fetch_jobs(RSS, client=client)
    assert seen == [RSS]
    assert (job.title, job.company, job.location) == (
        "General Counsel",
        "Formidable",
        "Anywhere in the World",
    )
    assert job.url.startswith(
        "https://weworkremotely.com/remote-jobs/formidable-general-counsel?"
    )
    assert (
        job.source_id
        == "https://weworkremotely.com/remote-jobs/formidable-general-counsel"
    )
    assert "Formidable" in job.description
    assert job.posted_date == datetime(2026, 12, 9, 15, 54, 32, tzinfo=UTC)
    assert job.source_type == "rss"


def test_atom_relative_link_after_redirect(http):
    start = "https://example.org/feed"
    end = "https://example.org/job-feeds/jobs.xml"
    atom = b"""<feed xmlns="http://www.w3.org/2005/Atom">
      <title>Jobs</title><entry><title>Engineer</title><id>urn:example:1</id>
        <link href="../jobs/1"/><content type="html">&lt;p&gt;Build things.&lt;/p&gt;</content>
        <author><name>Acme</name></author><published>2026-04-07T18:00:00+01:00</published>
      </entry></feed>"""
    http_client, seen = http(
        {
            start: httpx.Response(302, headers={"location": "/job-feeds/jobs.xml"}),
            end: httpx.Response(200, content=atom),
        }
    )
    with http_client as client:
        (job,) = rss.fetch_jobs(start, client=client)
    assert seen == [start, end]
    assert (job.title, job.company, job.description) == (
        "Engineer",
        "Acme",
        "Build things.",
    )
    assert (job.url, job.source_id) == ("https://example.org/jobs/1", "urn:example:1")
    assert job.posted_date == datetime(2026, 4, 7, 17, tzinfo=UTC)


def test_rss_rejects_a_non_feed_response(http):
    http_client, _ = http({RSS: httpx.Response(200, text="<h1>Not a feed</h1>")})
    with http_client as client, pytest.raises(SourceDataError, match="RSS or Atom"):
        rss.fetch_jobs(RSS, client=client)


def test_serpapi_fixture_only_fetches_one_page_and_prefers_direct_links(http):
    url = "https://serpapi.com/search.json?engine=google_jobs&q=ML+engineer&api_key=test&location=US"
    http_client, seen = http({url: "serpapi.json"})
    start = datetime.now(UTC)
    with http_client as client:
        jobs = serpapi.fetch_jobs(
            "ML engineer", api_key="test", location="US", client=client
        )
    assert seen == [url]
    assert [job.url for job in jobs] == [
        "https://example.com/jobs/ml-engineer",
        "https://jobs.ashbyhq.com/example/job-123",
        "https://www.linkedin.com/jobs/view/200",
    ]
    assert [job.source_id for job in jobs] == [
        "example-direct",
        "example-hosted",
        "example-aggregator",
    ]
    job = jobs[0]
    assert (job.title, job.company, job.location, job.description) == (
        "Machine Learning Engineer",
        "Example Robotics",
        "Remote, US",
        "Build ML tooling for robotics.",
    )
    assert (
        start - timedelta(days=3)
        <= job.posted_date
        <= datetime.now(UTC) - timedelta(days=3)
    )
    assert job.source_type == "serpapi"
    assert jobs[1].posted_date is None


def test_serpapi_requires_a_key_without_requesting_network(http):
    http_client, seen = http({})
    with http_client as client, pytest.raises(SourceConfigError, match="API key"):
        serpapi.fetch_jobs("ML engineer", api_key="", client=client)
    assert seen == []


def test_real_careers_fixture_uses_board_not_llm(http):
    http_client, seen = http(
        {CAREERS: "careers_page.html", ANTHROPIC: "greenhouse-anthropic.json"}
    )
    with http_client as client:
        (job,) = careers_page.fetch_jobs(CAREERS, company="Anthropic", client=client)
    assert seen == [CAREERS, ANTHROPIC]
    assert (job.source_type, job.source_id) == ("greenhouse", "4980436008")
    assert job.title == "[Expression of Interest] Research Manager, Interpretability"


@pytest.mark.parametrize(
    ("link", "endpoint", "fixture", "source_type"),
    [
        (
            "//boards.greenhouse.io/embed/job_board/js?for=stripe",
            GREENHOUSE,
            "greenhouse.json",
            "greenhouse",
        ),
        ("https://jobs.ashbyhq.com/ramp", ASHBY, "ashby.json", "ashby"),
        ("https://jobs.lever.co/palantir", LEVER, "lever.json", "lever"),
    ],
)
def test_careers_embed_links(http, link, endpoint, fixture, source_type):
    page = httpx.Response(200, text=f'<iframe src="{link}"></iframe>')
    http_client, seen = http({CAREERS: page, endpoint: fixture})
    with http_client as client:
        (job,) = careers_page.fetch_jobs(CAREERS, client=client)
    assert seen == [CAREERS, endpoint]
    assert job.source_type == source_type


class FakeCareersLLM:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def complete(self, prompt_name, **inputs):
        self.calls.append((prompt_name, inputs))
        return self.response


def test_careers_fallback_passes_clean_text_and_validates_record(http):
    url = "https://employer.example/careers"
    html = """<nav>Omit navigation</nav><main><h1>Open positions</h1>
       <script>omitted()</script><a href="/jobs/ml">ML Engineer</a></main>"""
    llm = FakeCareersLLM(
        {
            "jobs": [
                {
                    "title": "ML Engineer",
                    "company": "Example Robotics",
                    "location": None,
                    "url": "/jobs/ml",
                    "description": "Build ML tooling",
                    "posted_date": "2026-12-08",
                }
            ]
        }
    )
    http_client, seen = http({url: httpx.Response(200, text=html)})
    with http_client as client:
        (job,) = careers_page.fetch_jobs(url, llm=llm, client=client)
    assert seen == [url]
    assert llm.calls == [
        (
            "careers_jobs",
            {
                "page_text": "Open positions ML Engineer (https://employer.example/jobs/ml)",
                "url": url,
            },
        )
    ]
    assert (job.title, job.company, job.location, job.description) == (
        "ML Engineer",
        "Example Robotics",
        "",
        "Build ML tooling",
    )
    assert job.url == job.source_id == "https://employer.example/jobs/ml"
    assert job.source_type == "careers_page"
    assert job.posted_date == datetime(2026, 12, 8, tzinfo=UTC)


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"jobs": ["a job"]},
        {"jobs": [{"url": "/jobs/1"}]},
        {"jobs": [{"title": "Engineer", "url": "javascript:void(0)"}]},
        {"jobs": [{"title": "Engineer", "url": "/jobs/1", "posted_date": "tomorrow"}]},
    ],
)
def test_careers_rejects_invalid_llm_responses(http, payload):
    http_client, _ = http({CAREERS: httpx.Response(200, text="<h1>Careers</h1>")})
    with http_client as client, pytest.raises(SourceDataError, match="careers_page"):
        careers_page.fetch_jobs(CAREERS, llm=FakeCareersLLM(payload), client=client)


def test_careers_reports_when_no_board_or_extractor_is_available(http):
    http_client, _ = http({CAREERS: httpx.Response(200, text="<h1>Careers</h1>")})
    with (
        http_client as client,
        pytest.raises(SourceConfigError, match="no job extractor"),
    ):
        careers_page.fetch_jobs(CAREERS, client=client)


def test_find_board_tries_empty_and_absent_boards_then_returns_live_match(http):
    greenhouse_url = (
        "https://boards-api.greenhouse.io/v1/boards/palantir/jobs?content=true"
    )
    ashby_url = "https://api.ashbyhq.com/posting-api/job-board/palantir"
    http_client, seen = http(
        {
            greenhouse_url: httpx.Response(404),
            ashby_url: httpx.Response(200, json={"jobs": []}),
            LEVER: "lever.json",
        }
    )
    with http_client as client:
        assert find_board("Palantir", client=client) == Board("lever", "palantir")
    assert seen == [greenhouse_url, ashby_url, LEVER]


@pytest.mark.parametrize(
    ("last_status", "error"), [(404, None), (429, SourceHTTPError)]
)
def test_find_board_distinguishes_missing_boards_from_request_failure(
    http, last_status, error
):
    routes = {}
    for slug in ("acmeinc", "acme-inc"):
        routes[
            f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
        ] = httpx.Response(404)
        routes[f"https://api.ashbyhq.com/posting-api/job-board/{slug}"] = (
            httpx.Response(404)
        )
        routes[f"https://api.lever.co/v0/postings/{slug}?mode=json"] = httpx.Response(
            last_status
        )
    http_client, seen = http(routes)
    with http_client as client:
        if error:
            with pytest.raises(error) as exc:
                find_board("Acme Inc.", client=client)
            assert exc.value.status_code == 429
        else:
            assert find_board("Acme Inc.", client=client) is None
    assert seen == list(routes)


def _fail_with(exc):
    def fail(request):
        raise exc("test", request=request)

    return fail


@pytest.mark.parametrize(
    ("result", "error"),
    [
        (_fail_with(httpx.ReadTimeout), SourceTimeout),
        (_fail_with(httpx.ConnectError), SourceRequestError),
        (httpx.Response(503), SourceHTTPError),
        (httpx.Response(200, text="not json"), SourceDataError),
        (httpx.Response(200, json=[]), SourceDataError),
        (
            httpx.Response(200, json={"jobs": [{"title": "Incomplete"}]}),
            SourceDataError,
        ),
    ],
)
def test_typed_failures_without_retries(http, result, error):
    http_client, seen = http({GREENHOUSE: result})
    with http_client as client, pytest.raises(error, match="greenhouse"):
        greenhouse.fetch_jobs("stripe", client=client)
    assert seen == [GREENHOUSE]


def test_redirect_to_nonpublic_target_is_blocked(http):
    url = "https://example.org/feed"
    http_client, seen = http(
        {
            url: httpx.Response(
                302, headers={"location": "https://blocked.example/feed"}
            ),
        }
    )
    with (
        http_client as client,
        pytest.raises(SourceConfigError, match="public address"),
    ):
        rss.fetch_jobs(url, client=client)
    assert seen == [url]


@pytest.mark.live
def test_live_greenhouse():
    jobs = greenhouse.fetch_jobs("stripe")
    assert jobs and all(job.title and job.url and job.source_id for job in jobs)
    print(f"Greenhouse (stripe): {len(jobs)} jobs")


@pytest.mark.live
def test_live_ashby():
    jobs = ashby.fetch_jobs("ramp")
    assert jobs and all(job.title and job.url and job.source_id for job in jobs)
    print(f"Ashby (ramp): {len(jobs)} jobs")

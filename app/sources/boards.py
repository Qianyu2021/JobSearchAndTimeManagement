import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

import httpx

from . import ashby, greenhouse, lever
from .base import JobRecord, SourceError, SourceHTTPError, valid_slug, web_url

BoardType = Literal["greenhouse", "ashby", "lever"]
_ADAPTERS = {
    "greenhouse": greenhouse.fetch_jobs,
    "ashby": ashby.fetch_jobs,
    "lever": lever.fetch_jobs,
}


@dataclass(frozen=True, slots=True)
class Board:
    source_type: BoardType
    slug: str

    def fetch_jobs(
        self, *, company: str | None = None, client: httpx.Client | None = None
    ) -> list[JobRecord]:
        return _ADAPTERS[self.source_type](self.slug, company=company, client=client)


def board_from_url(url: str) -> Board | None:
    if not (valid_url := web_url(url)):
        return None
    target = httpx.URL(valid_url)
    path = target.path.strip("/").split("/")
    if target.host in {"boards.greenhouse.io", "job-boards.greenhouse.io"}:
        slug = target.params.get("for", "") if path[0] == "embed" else path[0]
        return Board("greenhouse", slug) if valid_slug(slug) else None
    if (
        target.host == "boards-api.greenhouse.io"
        and path[:2] == ["v1", "boards"]
        and len(path) > 2
        and valid_slug(path[2])
    ):
        return Board("greenhouse", path[2])
    if target.host == "jobs.ashbyhq.com" and valid_slug(path[0]):
        return Board("ashby", path[0])
    if target.host == "jobs.lever.co" and valid_slug(path[0]):
        return Board("lever", path[0])
    return None


def find_board(
    company_name: str, *, client: httpx.Client | None = None
) -> Board | None:
    """Return the first board that yields jobs, or None when no jobs are found."""
    folded = unicodedata.normalize("NFKD", company_name.casefold())
    words = re.findall(r"[a-z0-9]+", folded.encode("ascii", "ignore").decode("ascii"))
    if not words:
        return None
    slugs = dict.fromkeys(("".join(words), "-".join(words)))
    first_error: SourceError | None = None
    for slug in slugs:
        for source_type in ("greenhouse", "ashby", "lever"):
            board = Board(source_type, slug)
            try:
                if board.fetch_jobs(company=company_name, client=client):
                    return board
            except SourceHTTPError as exc:
                if exc.status_code not in {404, 410}:
                    first_error = first_error or exc
            except SourceError as exc:
                first_error = first_error or exc
    if first_error is not None:
        raise first_error
    return None

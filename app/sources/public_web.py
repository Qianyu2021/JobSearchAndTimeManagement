import ipaddress
import socket

import httpx

from .base import (
    SourceConfigError,
    SourceRequestError,
    SourceType,
    request,
    require_success,
    web_url,
)

_REDIRECTS = {301, 302, 303, 307, 308}


def _public_address(url: httpx.URL, source_type: SourceType) -> str:
    try:
        addresses = socket.getaddrinfo(
            url.raw_host.decode("ascii"), url.port, type=socket.SOCK_STREAM
        )
        ips = [ipaddress.ip_address(address[4][0]) for address in addresses]
    except (OSError, ValueError):
        raise SourceRequestError(source_type, "could not resolve source host") from None
    if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
        raise SourceConfigError(
            source_type, "source host must resolve to a public address"
        )
    return str(next((ip for ip in ips if ip.version == 4), ips[0]))


def fetch_page(
    url: str, source_type: SourceType, *, client: httpx.Client | None
) -> tuple[httpx.Response, httpx.URL]:
    for _ in range(6):
        valid_url = web_url(url)
        if not valid_url:
            raise SourceConfigError(source_type, "expected a public HTTP(S) URL")
        target = httpx.URL(valid_url)
        if target.port not in {None, 80, 443}:
            raise SourceConfigError(source_type, "expected a standard HTTP(S) port")
        address = _public_address(target, source_type)
        if client is None:
            # Connect to the checked address without a second DNS lookup. A new client per hop
            # prevents TLS connection reuse across different hostnames on a shared IP.
            with httpx.Client(trust_env=False) as http:
                response = request(
                    http,
                    source_type,
                    target.copy_with(host=address),
                    headers={"Host": target.netloc.decode("ascii")},
                    extensions={"sni_hostname": target.raw_host.decode("ascii")},
                )
        else:
            response = request(client, source_type, target)
        if response.status_code not in _REDIRECTS:
            return require_success(response, source_type), target
        location = response.headers.get("location")
        if not location:
            raise SourceRequestError(source_type, "redirect without a destination")
        try:
            url = str(target.join(location))
        except httpx.InvalidURL:
            raise SourceRequestError(
                source_type, "invalid redirect destination"
            ) from None
    raise SourceRequestError(source_type, "too many redirects")

"""Bounded curl transport. Credentials are passed through stdin, never argv."""
from __future__ import annotations

import re
import subprocess
from urllib.parse import urlsplit

from service.riot_experimental import Response, RiotError

MAX_RESPONSE = 4 * 1024 * 1024


def curl_get(url: str, key: str) -> Response:
    target = urlsplit(url)
    if (target.scheme != 'https' or target.hostname not in {
            'vn2.api.riotgames.com', 'sea.api.riotgames.com'}
            or target.port not in (None, 443) or target.username or target.password
            or not re.fullmatch(r'[A-Za-z0-9_-]+', key)):
        raise ValueError('invalid Riot request configuration')
    try:
        result = subprocess.run([
            'curl', '--silent', '--show-error', '--proto', '=https',
            '--connect-timeout', '10', '--max-time', '25',
            '--max-filesize', str(MAX_RESPONSE), '--include', '--config', '-', url,
        ], input=f'header = "X-Riot-Token: {key}"\nheader = "Accept: application/json"\n'.encode(),
            capture_output=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise RiotError('upstream transport failed') from None
    if result.returncode or len(result.stdout) > MAX_RESPONSE + 65536:
        raise RiotError('upstream transport failed or response too large')
    raw = result.stdout
    # A proxy may prepend HTTP CONNECT or informational headers.
    while True:
        head, separator, body = raw.partition(b'\r\n\r\n')
        if not separator:
            raise RiotError('invalid upstream HTTP envelope')
        lines = head.decode('iso-8859-1').splitlines()
        match = re.fullmatch(r'HTTP/\S+ (\d{3})(?: .*)?', lines[0])
        if match is None:
            raise RiotError('invalid upstream status')
        if body.startswith(b'HTTP/'):
            raw = body
            continue
        headers = dict(line.split(':', 1) for line in lines[1:] if ':' in line)
        return Response(int(match.group(1)), {k.lower(): v.strip() for k, v in headers.items()}, body)

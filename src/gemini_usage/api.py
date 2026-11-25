"""Fetch Antigravity quota via the endpoint, agy, or the saved endpoint answer."""

import http.client
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from .auth import LOGIN_HELP, resolve_credentials
from .report import parse_tsv, quota_text, shape

URL = 'https://daily-cloudcode-pa.googleapis.com/v1internal:retrieveUserQuotaSummary'
PLAN_URL = 'https://daily-cloudcode-pa.googleapis.com/v1internal:loadCodeAssist'
DEFAULT_AGY_VERSION = '1.5.17'
FRESH = 300
MAX_AGE = 3600


def config_dir():
    return Path(os.environ.get('GEMINI_USAGE_HOME') or Path.home() / '.gemini-usage')


def write_cache(path, data):
    """Atomically replace the cache with a complete quota payload."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                      prefix=path.name + '.', suffix='.tmp', delete=False)
    try:
        with tmp:
            json.dump(data, tmp)
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def from_last(path, max_age):
    try:
        with path.open(encoding='utf-8') as stream:
            age = max(0, time.time() - os.fstat(stream.fileno()).st_mtime)
            if age >= max_age:
                raise RuntimeError(f'last endpoint answer is {int(age // 60)} min old')
            data = json.load(stream)
        source = f'endpoint, {int(age // 60)} min ago' if age >= 60 else 'endpoint'
        return shape(data, source)
    except FileNotFoundError:
        raise RuntimeError('no saved endpoint answer yet') from None
    except (OSError, ValueError, RecursionError):
        raise RuntimeError('could not read the saved endpoint answer') from None


def _agy_command():
    return shutil.which('agy') or shutil.which(str(Path.home() / '.local/bin/agy')) or 'agy'


def _agy_version():
    try:
        out = subprocess.run([_agy_command(), '--version'], stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, timeout=5)
        version = out.stdout.strip()
        if out.returncode == 0 and version != '0.0.0' and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
            return version
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return DEFAULT_AGY_VERSION


def _headers(verbose):
    os_name = {'darwin': 'darwin', 'linux': 'linux', 'win32': 'windows'}.get(sys.platform)
    arch = {'aarch64': 'arm64', 'arm64': 'arm64', 'x86_64': 'amd64', 'amd64': 'amd64'}.get(
        platform.machine().lower())
    if os_name is None or arch is None:
        raise RuntimeError('this platform has no supported Antigravity User-Agent')
    token = resolve_credentials(verbose=verbose)
    return {
        'Authorization': 'Bearer ' + token,
        'Content-Type': 'application/json',
        'User-Agent': f'antigravity/cli/{_agy_version()} ({os_name}/{arch})',
    }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Keep the bearer token on the original request.
        return None


def _post_json(url, body, headers, timeout):
    request = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'),
                                     headers=headers, method='POST')
    opener = urllib.request.build_opener(_NoRedirect())
    with opener.open(request, timeout=timeout) as response:
        return json.load(response)


def _request(url, body, headers):
    name = 'Antigravity quota endpoint' if url == URL else 'Antigravity plan endpoint'
    try:
        return _post_json(url, body, headers, 15)
    except urllib.error.HTTPError as exc:
        reason = {401: ' (access token rejected)', 403: ' (sign-in or license required)'}.get(exc.code, '')
        raise RuntimeError(f'HTTP {exc.code} from the {name}{reason}') from None
    except (OSError, http.client.HTTPException):
        raise RuntimeError(f'could not reach the {name}') from None
    except (ValueError, TypeError, RecursionError):
        raise RuntimeError(f'invalid request or JSON response from the {name}') from None


def from_agy():
    """Run the official client once and use its TSV answer."""
    try:
        command = [_agy_command(), '-p', '/usage', '--print-timeout', '60s']
        with tempfile.TemporaryDirectory(prefix='gemini-usage-') as directory:
            out = subprocess.run(command, stdin=subprocess.DEVNULL, cwd=directory,
                                 capture_output=True, text=True, timeout=90)
    except FileNotFoundError:
        raise RuntimeError('Antigravity CLI (`agy`) was not found') from None
    except subprocess.TimeoutExpired:
        raise RuntimeError('Antigravity CLI usage request timed out') from None
    except (OSError, ValueError, subprocess.SubprocessError):
        raise RuntimeError('could not run the Antigravity CLI') from None
    if out.returncode != 0:
        raise RuntimeError('Antigravity CLI usage request failed')
    try:
        return shape(parse_tsv(out.stdout), 'agy CLI')
    except ValueError:
        raise RuntimeError('Antigravity CLI did not return usable quota rows') from None


def load_plan(headers=None, verbose=False):
    """Fetch the tier name, keeping the rest of the response out of the report."""
    try:
        if headers is None:
            headers = _headers(verbose)
        data = _request(PLAN_URL, {'metadata': {'ideType': 'ANTIGRAVITY'}}, headers)
    except RuntimeError as exc:
        if verbose:
            print(f'plan unavailable: {exc}', file=sys.stderr)
        return None
    if isinstance(data, dict):
        for key in ('paidTier', 'currentTier'):
            tier = data.get(key)
            if isinstance(tier, dict):
                name = quota_text(tier.get('name'), headers['Authorization'][len('Bearer '):])
                if name:
                    return name
    return None


def usage(config=None, verbose=False, include_plan=False):
    """Return the first available source and look up the plan when requested."""
    path = (config_dir() if config is None else Path(config)) / 'last-usage.json'
    headers = None

    def live():
        nonlocal headers
        request_headers = _headers(verbose)
        data = _request(URL, {}, request_headers)
        out = shape(data, 'endpoint', request_headers['Authorization'][len('Bearer '):])
        headers = request_headers
        try:
            write_cache(path, out['raw'])
        except OSError:
            if verbose:
                print('cache: could not save the endpoint answer', file=sys.stderr)
        return out

    reasons = []
    sources = (('cache', lambda: from_last(path, FRESH)),
               ('endpoint', live),
               ('agy CLI', from_agy),
               ('cache', lambda: from_last(path, MAX_AGE)))
    for name, source in sources:
        try:
            out = source()
        except (RuntimeError, ValueError) as exc:
            if verbose and name != 'cache':
                print(f'usage: {name}: {exc}', file=sys.stderr)
            if str(exc) not in reasons:
                reasons.append(str(exc))
        else:
            if verbose:
                print('usage: ' + out['source'], file=sys.stderr)
            if include_plan:
                out['plan'] = load_plan(headers, verbose=verbose)
            return out
    raise RuntimeError('. '.join([*reasons, LOGIN_HELP]))

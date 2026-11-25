import subprocess
from datetime import datetime, timezone

import pytest

from gemini_usage import auth

from conftest import EMAIL, REFRESH, TOKEN, secret


@pytest.mark.parametrize('encoded', [True, False])
@pytest.mark.parametrize('expiry', [
    '2026-11-25T22:30:55Z',
    '2026-11-25T17:30:55.1-05:00',
    '2026-11-25T17:30:55.063616123-05:00',
    '2026-11-26T04:00:55.063616+05:30',
])
def test_parse_credentials_and_rfc3339(monkeypatch, encoded, expiry):
    now = datetime(2026, 11, 25, 22, 0, tzinfo=timezone.utc).timestamp()
    monkeypatch.setattr(auth.time, 'time', lambda: now)
    assert auth.parse_credentials(' ' + secret(expiry, encoded=encoded) + '\n') == TOKEN


@pytest.mark.parametrize('seconds,usable', [(-1, False), (0, False), (59, False),
                                           (60, False), (60.001, True), (61, True)])
def test_expiry_buffer(monkeypatch, seconds, usable):
    monkeypatch.setattr(auth.time, 'time', lambda: 1800000000)
    expiry = datetime.fromtimestamp(1800000000 + seconds, timezone.utc).isoformat()
    if usable:
        assert auth.parse_credentials(secret(expiry)) == TOKEN
    else:
        with pytest.raises(auth.CredentialsNotFound, match='expired'):
            auth.parse_credentials(secret(expiry))


@pytest.mark.parametrize('raw', [
    'go-keyring-base64:%%%PRIVATE-ACCESS-TOKEN',
    'go-keyring-base64:/w==',
    'go-keyring-base64:e30=',
    '{"token": null}',
    '[1, 2]',
    secret('invalid ' + EMAIL),
    secret('2030-01-01T00:00:00'),
    secret(token=''),
    secret(token='   '),
    secret(token=123),
])
def test_invalid_credentials_are_safe(raw):
    with pytest.raises(auth.CredentialsNotFound) as exc:
        auth.parse_credentials(raw)
    assert str(exc.value) == 'could not read Antigravity credentials'
    assert exc.value.__suppress_context__


@pytest.mark.parametrize('platform,source,command', [
    ('darwin', 'keychain', ['security', 'find-generic-password', '-s', 'gemini', '-a', 'antigravity', '-w']),
    ('linux', 'secret-tool', ['secret-tool', 'lookup', 'service', 'gemini', 'username', 'antigravity']),
])
def test_platform_stores(monkeypatch, capsys, platform, source, command):
    def run(actual, **kwargs):
        assert actual == command
        assert kwargs == dict(stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
        return subprocess.CompletedProcess(actual, 0, secret(), EMAIL)

    monkeypatch.setattr(auth.sys, 'platform', platform)
    monkeypatch.setattr(auth.subprocess, 'run', run)
    assert auth.resolve_credentials(verbose=True) == TOKEN
    assert capsys.readouterr() == ('', 'credentials: ' + source + '\n')


@pytest.mark.parametrize('failure', ['timeout', 'missing', 'denied'])
def test_unavailable_keyring(monkeypatch, capsys, failure):
    def fail(command, **kwargs):
        if failure == 'timeout':
            raise subprocess.TimeoutExpired(command, 15, output=TOKEN, stderr=EMAIL)
        if failure == 'missing':
            raise FileNotFoundError(TOKEN)
        return subprocess.CompletedProcess(command, 1, TOKEN, REFRESH)

    monkeypatch.setattr(auth.sys, 'platform', 'darwin')
    monkeypatch.setattr(auth.subprocess, 'run', fail)
    with pytest.raises(auth.CredentialsNotFound, match='keychain') as exc:
        auth.resolve_credentials(verbose=True)
    assert all(item not in str(exc.value) for item in (TOKEN, REFRESH, EMAIL))
    assert capsys.readouterr() == ('', '')


def test_unsupported_platform_skips_store(monkeypatch):
    monkeypatch.setattr(auth.sys, 'platform', 'win32')
    with pytest.raises(auth.CredentialsNotFound, match='unavailable'):
        auth.resolve_credentials()

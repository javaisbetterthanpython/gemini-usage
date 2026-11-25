import io
import json
import os
import subprocess
import urllib.error
import urllib.request
from copy import deepcopy
from pathlib import Path

import pytest

from gemini_usage import api, auth, cli

from conftest import EMAIL, NOW, REFRESH, TOKEN, secret


def save(config, data, age=0):
    path = config / 'last-usage.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    os.utime(path, (NOW - age, NOW - age))
    return path


@pytest.fixture
def mock_agy(monkeypatch, tsv):
    calls = []
    monkeypatch.setattr(auth.sys, 'platform', 'darwin')
    monkeypatch.setattr(api.platform, 'machine', lambda: 'arm64')

    def run(command, **kwargs):
        calls.append(command)
        assert kwargs['stdin'] == subprocess.DEVNULL
        assert kwargs['capture_output'] and kwargs['text']
        if command[0] == 'security':
            assert kwargs['timeout'] == 15
            return subprocess.CompletedProcess(command, 0, secret(), '')
        if command == ['agy', '--version']:
            assert kwargs['timeout'] == 5
            return subprocess.CompletedProcess(command, 0, '1.5.18\n', '')
        assert command == ['agy', '-p', '/usage', '--print-timeout', '60s']
        assert kwargs['timeout'] == 90
        directory = Path(kwargs['cwd'])
        assert directory.is_dir() and not list(directory.iterdir())
        return subprocess.CompletedProcess(command, 0, tsv, f'ignored {TOKEN} {EMAIL}')

    monkeypatch.setattr(api.subprocess, 'run', run)
    return calls


@pytest.mark.parametrize('age,source', [
    (0, 'endpoint'), (59, 'endpoint'), (60, 'endpoint, 1 min ago'), (299, 'endpoint, 4 min ago'),
])
def test_fresh_cache_skips_credentials_and_agy(tmp_path, quota, age, source, capsys):
    save(tmp_path, quota, age)
    out = api.usage(verbose=True)
    assert out['source'] == source
    assert out['raw'] == quota
    assert capsys.readouterr().err == f'usage: {source}\n'


@pytest.mark.parametrize('flags,include_plan', [
    ([], False), (['--json'], False), (['--all', '--json'], False), (['--all', '--format', 'short'], False),
    (['-v'], True), (['--all'], True), (['-v', '--all'], True), (['-v', '--json'], True),
])
def test_live_request_and_optional_plan(monkeypatch, tmp_path, capsys, mock_agy, quota, plan,
                                        flags, include_plan):
    save(tmp_path, {'old': 'cache'}, age=300)
    private_quota = dict(deepcopy(quota), token=TOKEN, email=EMAIL)
    private_quota['groups'][0]['buckets'][0]['id_token_email'] = EMAIL
    private_plan = dict(plan, url='https://example.invalid/' + EMAIL, access_token=TOKEN)
    calls = []

    class Opener:
        def open(self, request, timeout):
            calls.append(request.full_url)
            assert request.get_method() == 'POST'
            assert request.header_items() == [
                ('Authorization', 'Bearer ' + TOKEN),
                ('Content-type', 'application/json'),
                ('User-agent', 'antigravity/cli/1.5.18 (darwin/arm64)'),
            ]
            assert timeout == 15
            if request.full_url == api.URL:
                assert request.data == b'{}'
                return io.BytesIO(json.dumps(private_quota).encode())
            assert request.full_url == api.PLAN_URL
            assert json.loads(request.data) == {'metadata': {'ideType': 'ANTIGRAVITY'}}
            return io.BytesIO(json.dumps(private_plan).encode())

    def build_opener(handler):
        assert isinstance(handler, urllib.request.HTTPRedirectHandler)
        assert handler.redirect_request(None, None, 302, None, {}, 'https://example.invalid') is None
        return Opener()

    monkeypatch.setattr(api.urllib.request, 'build_opener', build_opener)
    assert cli.main(flags) == 0
    out, err = capsys.readouterr()
    cache = (tmp_path / 'last-usage.json').read_text(encoding='utf-8')
    assert json.loads(cache) == quota
    assert 'Google AI Pro' not in cache
    assert calls == ([api.URL, api.PLAN_URL] if include_plan else [api.URL])
    assert [command[0] for command in mock_agy] == ['security', 'agy']
    if '--json' in flags:
        assert json.loads(out) == quota
    if '-v' in flags:
        assert err == 'credentials: keychain\nusage: endpoint\nplan: Google AI Pro\n'
    else:
        assert not err
    if '--all' in flags and '--json' not in flags and '--format' not in flags:
        assert out.endswith('plan Google AI Pro\n')
        assert 'Models within this group' in out
    for value in (TOKEN, REFRESH, EMAIL, 'Bearer'):
        assert value not in out + err + cache
    assert not list(tmp_path.glob('*.tmp'))


@pytest.mark.parametrize('code', [401, 403, 429])
def test_failed_endpoint_uses_agy_before_stale(monkeypatch, tmp_path, capsys, mock_agy, quota, code):
    path = save(tmp_path, quota, 301)
    calls = []

    def fail(url, *args):
        calls.append(url)
        raise urllib.error.HTTPError(url, code, f'{TOKEN} {EMAIL}', {}, None)

    monkeypatch.setattr(api, '_post_json', fail)
    out = api.usage(verbose=True)
    assert calls == [api.URL]
    assert mock_agy[-1] == ['agy', '-p', '/usage', '--print-timeout', '60s']
    assert len(mock_agy) == 3
    assert out['source'] == 'agy CLI'
    assert all(window['utilization'] == 0 for window in out['windows'])
    assert json.loads(path.read_text(encoding='utf-8')) == quota
    assert path.stat().st_mtime == NOW - 301
    err = capsys.readouterr().err
    assert f'HTTP {code}' in err and err.endswith('usage: agy CLI\n')
    assert TOKEN not in err and EMAIL not in err


def test_expired_token_skips_quota_endpoint(monkeypatch, tsv):
    monkeypatch.setattr(auth.sys, 'platform', 'darwin')
    monkeypatch.setattr(api.platform, 'machine', lambda: 'arm64')
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        output = secret(expiry='2020-01-01T00:00:00Z') if command[0] == 'security' else tsv
        return subprocess.CompletedProcess(command, 0, output, '')

    monkeypatch.setattr(api.subprocess, 'run', run)
    assert api.usage()['source'] == 'agy CLI'
    assert [command[1] for command in calls] == ['find-generic-password', '-p']


def test_401_plan_uses_refreshed_token_without_retrying_quota(monkeypatch, mock_agy, capsys, plan):
    run = subprocess.run
    refreshed = 'TEST-REFRESHED-TOKEN'

    def after_agy(command, **kwargs):
        result = run(command, **kwargs)
        if command[0] == 'security' and ['agy', '-p', '/usage', '--print-timeout', '60s'] in mock_agy:
            result.stdout = secret(token=refreshed)
        return result

    def post(url, body, headers, timeout):
        if url == api.URL:
            assert headers['Authorization'] == 'Bearer ' + TOKEN
            raise urllib.error.HTTPError(url, 401, TOKEN, {}, None)
        assert url == api.PLAN_URL and headers['Authorization'] == 'Bearer ' + refreshed
        return plan

    calls = []

    def counted(*args):
        calls.append(args[0])
        return post(*args)

    monkeypatch.setattr(api.subprocess, 'run', after_agy)
    monkeypatch.setattr(api, '_post_json', counted)
    assert cli.main(['-v', '--all']) == 0
    assert calls == [api.URL, api.PLAN_URL]
    out, err = capsys.readouterr()
    assert out.endswith('(from the agy CLI)\nplan Google AI Pro\n')
    assert 'plan: Google AI Pro' in err
    assert all(value not in out + err for value in (TOKEN, refreshed, EMAIL))


@pytest.mark.parametrize('age,ok', [(300, True), (3599, True), (3600, False), (3700, False)])
def test_stale_cache_age_after_both_live_sources_fail(monkeypatch, tmp_path, quota, age, ok, capsys):
    save(tmp_path, quota, age)
    monkeypatch.setattr(api, '_headers', lambda verbose: {})
    calls = []

    def broken_http(*args):
        calls.append('endpoint')
        raise urllib.error.URLError(TOKEN)

    def broken_agy(command, **kwargs):
        calls.append('agy')
        raise subprocess.TimeoutExpired(command, 90, output=TOKEN, stderr=EMAIL)

    monkeypatch.setattr(api, '_post_json', broken_http)
    monkeypatch.setattr(api.subprocess, 'run', broken_agy)
    assert cli.main(['--json']) == (0 if ok else 1)
    out, err = capsys.readouterr()
    assert calls == ['endpoint', 'agy']
    if ok:
        assert json.loads(out) == quota
        assert not err
    else:
        assert not out
        assert f'{age // 60} min old' in err and 'run `agy` once to sign in' in err
        assert err.count('min old') == 1
        assert TOKEN not in err and EMAIL not in err


def test_plan_from_fresh_cache_only_makes_plan_request(monkeypatch, tmp_path, quota, mock_agy, capsys):
    save(tmp_path, quota)
    calls = []

    def post(url, *args):
        calls.append(url)
        return {'paidTier': {'name': 'https://example.invalid/' + EMAIL},
                'currentTier': {'name': 'Antigravity', 'email': EMAIL}}

    monkeypatch.setattr(api, '_post_json', post)
    assert cli.main(['-v']) == 0
    assert calls == [api.PLAN_URL]
    out, err = capsys.readouterr()
    assert err == 'usage: endpoint\ncredentials: keychain\nplan: Antigravity\n'
    assert EMAIL not in out + err and 'plan' not in out


@pytest.mark.parametrize('error,message', [
    (urllib.error.URLError(TOKEN), 'could not reach'),
    (ValueError('invalid header ' + TOKEN), 'invalid request or JSON'),
])
def test_plan_failure_keeps_quota(monkeypatch, tmp_path, quota, mock_agy, capsys, error, message):
    save(tmp_path, quota)

    def post(url, *args):
        assert url == api.PLAN_URL
        raise error

    monkeypatch.setattr(api, '_post_json', post)
    assert cli.main(['-v', '--all']) == 0
    out, err = capsys.readouterr()
    assert 'Models within this group' in out
    assert 'plan unavailable' in err and message in err
    assert TOKEN not in out + err


@pytest.mark.parametrize('output,code', [('1.5.22\n', 0), ('0.0.0', 0), (EMAIL, 0), ('1.9.0', 1)])
def test_agy_version_strict_output_and_default(monkeypatch, output, code):
    monkeypatch.setattr(api.subprocess, 'run', lambda args, **kw: subprocess.CompletedProcess(args, code, output))
    assert api._agy_version() == ('1.5.22' if output == '1.5.22\n' else '1.5.17')


@pytest.mark.parametrize('error', [FileNotFoundError(TOKEN), subprocess.TimeoutExpired('agy', 5)])
def test_agy_version_process_failure_uses_default(monkeypatch, error):
    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(api.subprocess, 'run', fail)
    assert api._agy_version() == '1.5.17'


@pytest.mark.parametrize('system,machine,target', [
    ('darwin', 'arm64', 'darwin/arm64'),
    ('linux', 'x86_64', 'linux/amd64'),
    ('linux', 'aarch64', 'linux/arm64'),
    ('win32', 'AMD64', 'windows/amd64'),
])
def test_user_agent_os_and_arch(monkeypatch, system, machine, target):
    monkeypatch.setattr(api.sys, 'platform', system)
    monkeypatch.setattr(api.platform, 'machine', lambda: machine)
    monkeypatch.setattr(api, 'resolve_credentials', lambda **kw: TOKEN)
    monkeypatch.setattr(api, '_agy_version', lambda: '1.5.17')
    assert api._headers(False)['User-Agent'] == f'antigravity/cli/1.5.17 ({target})'


def test_corrupt_cache_is_replaced_on_live_success(monkeypatch, tmp_path, quota, mock_agy):
    path = tmp_path / 'last-usage.json'
    path.write_text('bad cache ' + EMAIL, encoding='utf-8')
    os.utime(path, (NOW, NOW))
    monkeypatch.setattr(api, '_post_json', lambda *args: quota)
    assert api.usage()['raw'] == quota
    assert json.loads(path.read_text(encoding='utf-8')) == quota


def test_cache_replacement_failure_keeps_quota_and_previous_cache(
        monkeypatch, tmp_path, quota, mock_agy, capsys):
    previous = dict(quota, description='older endpoint answer')
    path = save(tmp_path, previous, 300)
    monkeypatch.setattr(api, '_post_json', lambda *args: quota)

    def replace(source, target):
        assert json.loads(Path(source).read_text(encoding='utf-8')) == quota
        assert target == path
        raise OSError('could not replace ' + EMAIL)

    monkeypatch.setattr(api.os, 'replace', replace)
    assert api.usage(verbose=True)['raw'] == quota
    assert json.loads(path.read_text(encoding='utf-8')) == previous
    assert list(tmp_path.iterdir()) == [path]
    assert 'cache: could not save' in capsys.readouterr().err


def test_last_format_flag_wins(tmp_path, quota, capsys):
    save(tmp_path, quota)
    assert cli.main(['--json', '--format', 'short']) == 0
    assert capsys.readouterr().out.startswith('Gemini 5h 0%')
    assert cli.main(['--format', 'short', '--json']) == 0
    assert json.loads(capsys.readouterr().out) == quota


def test_agy_unreadable_response_is_safe(monkeypatch, capsys):
    monkeypatch.setattr(api, '_headers', lambda verbose: {'Authorization': 'Bearer ' + TOKEN})
    monkeypatch.setattr(api, '_post_json', lambda *args: {'email': EMAIL})
    monkeypatch.setattr(api.subprocess, 'run',
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, TOKEN + EMAIL, EMAIL))
    assert cli.main(['-v', '--all']) == 1
    out, err = capsys.readouterr()
    assert not out
    assert 'did not return usable quota rows' in err
    assert 'run `agy` once' in err
    assert TOKEN not in err and EMAIL not in err

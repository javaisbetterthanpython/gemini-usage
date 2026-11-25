import base64
import json
import subprocess
import urllib.request
from pathlib import Path

import pytest

from gemini_usage import api

FIXTURES = Path(__file__).with_name('fixtures')
TOKEN = 'PRIVATE-ACCESS-TOKEN'
REFRESH = 'PRIVATE-REFRESH-TOKEN'
EMAIL = 'private@example.invalid'
NOW = 1795620000


def secret(expiry='2030-01-01T00:00:00Z', token=TOKEN, encoded=True):
    data = json.dumps({'token': {'access_token': token, 'token_type': 'Bearer',
                                 'refresh_token': REFRESH, 'expiry': expiry, 'expires_in': 3600},
                       'auth_method': 'google', 'id_token_email': EMAIL})
    return 'go-keyring-base64:' + base64.b64encode(data.encode()).decode() if encoded else data


@pytest.fixture(autouse=True)
def local_only(monkeypatch, tmp_path):
    def forbidden(*args, **kwargs):
        pytest.fail('unmocked HTTP or subprocess call')

    monkeypatch.setenv('GEMINI_USAGE_HOME', str(tmp_path))
    monkeypatch.setattr(subprocess, 'run', forbidden)
    monkeypatch.setattr(urllib.request, 'build_opener', forbidden)
    monkeypatch.setattr(api, '_agy_command', lambda: 'agy')
    monkeypatch.setattr(api.time, 'time', lambda: NOW)


@pytest.fixture
def quota():
    return json.loads((FIXTURES / 'quota_summary.json').read_text(encoding='utf-8'))


@pytest.fixture
def tsv():
    return (FIXTURES / 'agy_usage.tsv').read_text(encoding='utf-8')


@pytest.fixture
def plan():
    return json.loads((FIXTURES / 'load_code_assist.json').read_text(encoding='utf-8'))

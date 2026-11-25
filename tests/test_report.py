import json
from datetime import datetime, timezone

import pytest

from gemini_usage import cli, report

from conftest import EMAIL, REFRESH, TOKEN


@pytest.fixture
def report_clock(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 25, 21, 34, tzinfo=timezone.utc).astimezone(tz)

        @classmethod
        def fromisoformat(cls, text):
            stamp = datetime.fromisoformat(text)
            return cls.fromtimestamp(stamp.timestamp(), stamp.tzinfo) if stamp.tzinfo else stamp

        def astimezone(self, tz=None):
            return super().astimezone(tz or timezone.utc)

    monkeypatch.setattr(report, 'datetime', Clock)


def test_plain_fixture(quota, report_clock):
    out = report.shape(quota, 'endpoint')
    assert out['raw'] == quota
    assert [w['utilization'] for w in out['windows']] == [0.24011, 0.06003, 0, 0]
    assert report.render_plain(out).splitlines() == [
        'Gemini 5-hour: 0% used, resets Thu 02:18 (in 4h44m)',
        'Gemini 7-day: 0% used, resets Wed 21:18 (in 167h44m)',
        'Claude/GPT 5-hour: 0% used',
        'Claude/GPT 7-day: 0% used',
    ]


def test_short_fixture(quota):
    assert report.render_short(report.shape(quota, 'endpoint')) == (
        'Gemini 5h 0% · Gemini 7d 0% · Claude/GPT 5h 0% · Claude/GPT 7d 0%'
    )


def test_details_fixture(quota):
    out = report.shape(quota, 'endpoint')
    out['plan'] = 'Google AI Pro'
    assert report.render_limits(out).splitlines() == [
        f"{report.GROUP_LABELS[group['displayName']]}: {group['description']}" for group in quota['groups']
    ] + ['plan Google AI Pro']


def test_tsv_fixture(tsv, quota):
    data = report.parse_tsv(tsv)
    out = report.shape(data, 'agy CLI')
    assert [w['utilization'] for w in out['windows']] == [0, 0, 0, 0]
    assert [w['resets_at'] for w in out['windows']] == [
        quota['groups'][0]['buckets'][1]['resetTime'], quota['groups'][0]['buckets'][0]['resetTime'],
        None, None,
    ]
    assert all('resetTime' not in bucket for bucket in data['groups'][1]['buckets'])
    assert report.render_plain(out).endswith('(from the agy CLI)')
    assert report.render_limits(out) == ''


def test_tsv_ignores_noise_and_omits_bad_reset():
    rows = [
        'an agy startup message',
        'Gemini Models\tWeekly Limit Remaining\t101%\t',
        'Gemini Models\tUnknown Limit\t10%\t',
        'Gemini Models\tWeekly Limit Remaining\tfoo\t',
        'Gemini Models\tWeekly Limit Remaining\t30%\tbad reset',
        'Gemini Models\tFive Hour Limit Remaining\t0%\t',
        EMAIL + '\tWeekly Limit Remaining\t10%\t',
    ]
    out = report.shape(report.parse_tsv('\n'.join(rows)), 'agy CLI')
    assert report.render_short(out) == 'Gemini 5h 100% · Gemini 7d 70%'
    assert all(window['resets_at'] is None for window in out['windows'])


def test_ungrouped_and_default_remaining():
    data = {'buckets': [
        {'window': 'weekly', 'disabled': True},
        {'window': '5h'},
    ]}
    out = report.shape(data, 'endpoint')
    assert out['raw'] == data
    assert report.render_plain(out) == 'other 5-hour: 0% used\nother 7-day: 100% used'
    assert report.warning_reached(out, 70)
    assert not report.warning_reached(out, 0, weekly_only=True)


def test_partial_response_and_bad_windows():
    data = {'groups': [None, {'displayName': 'New group', 'buckets': [
        {'window': 'unknown'}, {'window': '5h', 'remainingFraction': '-1'}, None,
        {'window': '5h', 'remainingFraction': -1},
        {'window': 'weekly', 'remainingFraction': None, 'resetTime': 'malformed'},
    ]}]}
    out = report.shape(data, 'endpoint')
    assert report.render_plain(out) == 'New group 7-day: 0% used'
    assert out['raw']['groups'][0]['buckets'][-1]['remainingFraction'] is None


@pytest.mark.parametrize('data', [[], {}, {'buckets': [{'window': 'daily'}]}, {'groups': 'broken'}])
def test_summary_without_windows_is_unusable(data):
    with pytest.raises(ValueError, match='summary'):
        report.shape(data, 'endpoint')


def test_reset_format(report_clock):
    assert report.when('2026-11-25T23:36:00.1Z') == 'resets 23:36 (in 2h02m)'
    assert report.when('2026-11-25T21:39:00.123456789Z') == 'resets 21:39 (in 5m)'
    assert report.when('2026-11-25T21:00:00Z') == 'resets 21:00 (in 0m)'


def test_quota_filter_keeps_only_safe_fields(quota):
    raw = dict(quota, email=EMAIL, refresh_token=REFRESH, access_token=TOKEN)
    raw['groups'][0]['buckets'][0].update(access_token=TOKEN, email=EMAIL, description=TOKEN)
    raw['groups'][0]['description'] = 'https://example.invalid/' + EMAIL.replace('@', '%40')
    raw['groups'][1]['description'] = '\x1b[31munsafe'
    out = report.shape(raw, 'endpoint', token=TOKEN)
    for value in (EMAIL, REFRESH, TOKEN, '%40', 'unsafe'):
        assert value not in json.dumps(out['raw']) + report.render_limits(out)
    assert 'description' in out['raw']


@pytest.mark.parametrize('fraction,code', [(0.301, 0), (0.3, 1), (0.299, 1)])
@pytest.mark.parametrize('flag,group,window', [
    ('--warn', report.GEMINI, '5h'), ('--warn-7d', report.GEMINI, 'weekly'),
    ('--warn', report.THIRD_PARTY, 'weekly'),
])
def test_warn_default(monkeypatch, capsys, flag, group, window, fraction, code):
    raw = {'groups': [{'displayName': group, 'buckets': [{'window': window, 'remainingFraction': fraction}]}]}
    monkeypatch.setattr(cli, 'usage', lambda **kwargs: report.shape(raw, 'endpoint'))
    assert cli.main([flag]) == code
    assert '70% used' in capsys.readouterr().out


def test_warn_weekly_exact_and_group_scope(monkeypatch, capsys):
    raw = {'groups': [
        {'displayName': report.GEMINI, 'buckets': [{'window': 'weekly', 'remainingFraction': 0.82}]},
        {'displayName': report.THIRD_PARTY, 'buckets': [{'window': 'weekly', 'remainingFraction': 0.1}]},
    ]}
    monkeypatch.setattr(cli, 'usage', lambda **kwargs: report.shape(raw, 'endpoint'))
    assert cli.main(['--warn-7d', '18', '--json']) == 1
    assert json.loads(capsys.readouterr().out) == raw
    assert cli.main(['--warn-7d', '19', '--warn', '91']) == 0
    assert cli.main(['--warn-7d', '19', '--warn', '90']) == 1


def test_warn_weekly_does_not_check_gemini_5h(monkeypatch):
    raw = {'groups': [{'displayName': report.GEMINI, 'buckets': [{'window': '5h', 'remainingFraction': 0}]}]}
    monkeypatch.setattr(cli, 'usage', lambda **kwargs: report.shape(raw, 'endpoint'))
    assert cli.main(['--warn-7d', '0']) == 0


@pytest.mark.parametrize('flag,text,code', [
    ('--version', 'gemini-usage 0.1.0', 0),
    ('-V', 'gemini-usage 0.1.0', 0),
    ('--help', 'show this help message', 0),
    ('--unexpected', 'unrecognized arguments', 2),
])
def test_argparse(capsys, flag, text, code):
    with pytest.raises(SystemExit) as exc:
        cli.main([flag])
    assert exc.value.code == code
    io = capsys.readouterr()
    assert text in (io.err if code else io.out)

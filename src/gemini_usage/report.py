"""Normalize and render Antigravity quota payloads from the API or agy."""

import re
from datetime import datetime
from decimal import Decimal

GEMINI = 'Gemini Models'
THIRD_PARTY = 'Claude and GPT models'
GROUP_LABELS = {GEMINI: 'Gemini', THIRD_PARTY: 'Claude/GPT'}
WINDOW_LABELS = {'5h': '5-hour', 'weekly': '7-day'}
TSV_WINDOWS = {'Five Hour Limit Remaining': '5h', 'Weekly Limit Remaining': 'weekly'}
NO_RESET = '1970-01-01T00:00:00Z'


def timestamp(iso):
    # Python 3.9 accepts only three or six fractional digits.
    iso = re.sub(r'\.(\d+)', lambda match: '.' + match[1][:6].ljust(6, '0'), iso, count=1)
    stamp = datetime.fromisoformat(iso.replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        raise ValueError('missing time zone')
    return stamp


def quota_text(value, token=None):
    """Keep display text clear of credentials, email addresses, and terminal controls."""
    if (isinstance(value, str) and value and value.isprintable()
            and '@' not in value and '%40' not in value and (not token or token not in value)):
        return value
    return None


def _text_fields(data, keys, token):
    return {key: value for key in keys if (value := quota_text(data.get(key), token)) is not None}


def _remaining_fraction(value):
    return type(value) in (int, float) and 0 <= value <= 1


def _buckets(data, token):
    if not isinstance(data, list):
        return []
    buckets = []
    for bucket in data:
        if not isinstance(bucket, dict):
            continue
        raw = _text_fields(bucket, ('bucketId', 'displayName', 'window', 'resetTime', 'description'), token)
        if type(bucket.get('disabled')) is bool:
            raw['disabled'] = bucket['disabled']
        if 'remainingFraction' in bucket:
            fraction = bucket['remainingFraction']
            # Keep nulls in JSON and ignore malformed non-null readings.
            if fraction is not None and not _remaining_fraction(fraction):
                continue
            raw['remainingFraction'] = fraction
        buckets.append(raw)
    return buckets


def _quota_payload(data, token):
    if not isinstance(data, dict):
        raise ValueError('quota summary is not a JSON object')
    raw = _text_fields(data, ('description',), token)
    if isinstance(data.get('groups'), list):
        raw['groups'] = []
        for group in data['groups']:
            if isinstance(group, dict):
                clean = _text_fields(group, ('displayName', 'description'), token)
                clean['buckets'] = _buckets(group.get('buckets'), token)
                raw['groups'].append(clean)
    if isinstance(data.get('buckets'), list):
        raw['buckets'] = _buckets(data['buckets'], token)
    return raw


def _windows(group):
    for window, label in WINDOW_LABELS.items():
        for bucket in group['buckets']:
            if bucket.get('window') != window:
                continue
            fraction = bucket.get('remainingFraction')
            if fraction is None:
                fraction = 0 if bucket.get('disabled') else 1
            used = float((1 - Decimal(str(fraction))) * 100)
            reset = bucket.get('resetTime')
            yield {'name': group['name'], 'window': window, 'label': label,
                   'short': '7d' if window == 'weekly' else window,
                   'utilization': used, 'resets_at': None if reset == NO_RESET else reset}


def shape(data, source, token=None):
    """Normalize usage windows and retain the quota-only summary for JSON output."""
    raw = _quota_payload(data, token)
    groups = [dict(group, name=group.get('displayName', 'other')) for group in raw.get('groups', [])]
    if raw.get('buckets'):
        groups.append({'name': 'other', 'buckets': raw['buckets']})
    order = {GEMINI: 0, THIRD_PARTY: 1}
    groups.sort(key=lambda group: order.get(group['name'], 2))
    windows = [window for group in groups for window in _windows(group)]
    if not windows:
        raise ValueError('quota summary has no supported usage windows')
    return {'source': source, 'raw': raw, 'windows': windows, 'groups': groups}


def parse_tsv(text):
    """Convert agy's percentage-remaining rows to a quota summary."""
    groups = {}
    for line in text.splitlines():
        fields = line.split('\t')
        if len(fields) != 4:
            continue
        name, label, remaining, reset = (part.strip() for part in fields)
        window = TSV_WINDOWS.get(label)
        match = re.fullmatch(r'([0-9]{1,3})%', remaining)
        if not quota_text(name) or not window or not match or int(match[1]) > 100:
            continue
        bucket = {'displayName': label, 'window': window, 'remainingFraction': int(match[1]) / 100}
        if reset and reset != NO_RESET:
            try:
                timestamp(reset)
            except ValueError:
                pass
            else:
                bucket['resetTime'] = reset
        groups.setdefault(name, []).append(bucket)
    return {'groups': [{'displayName': name, 'buckets': buckets} for name, buckets in groups.items()]}


def warning_reached(usage, threshold, weekly_only=False):
    """Check all windows, or only the Gemini seven-day window."""
    return any(window['utilization'] >= threshold for window in usage['windows']
               if not weekly_only or (window['name'] == GEMINI and window['window'] == 'weekly'))


def when(iso):
    if not iso:
        return ''
    try:
        local = timestamp(iso).astimezone()
    except (ValueError, OverflowError, OSError):
        return ''
    now = datetime.now().astimezone()
    mins = max(0, int((local - now).total_seconds() // 60))
    h, m = divmod(mins, 60)
    span = f'{h}h{m:02d}m' if h else f'{m}m'
    day = '' if local.date() == now.date() else local.strftime('%a ')
    return f'resets {day}{local:%H:%M} (in {span})'


def pct(window):
    return f"{window['utilization']:.0f}%"


def render_plain(usage):
    out = []
    for window in usage['windows']:
        name = GROUP_LABELS.get(window['name'], window['name'])
        line = f"{name} {window['label']}: {pct(window)} used"
        reset = when(window['resets_at'])
        out.append(line + ', ' + reset if reset else line)
    if usage['source'] != 'endpoint':
        out.append(f"(from the {usage['source']})")
    return '\n'.join(out)


def render_short(usage):
    return ' · '.join(
        f"{GROUP_LABELS.get(window['name'], window['name'])} {window['short']} {pct(window)}"
        for window in usage['windows']
    )


def render_limits(usage):
    """Render the group descriptions and plan when the source provides them."""
    lines = [f"{GROUP_LABELS.get(group['name'], group['name'])}: {group['description']}"
             for group in usage['groups'] if group.get('description')]
    if usage.get('plan'):
        lines.append(f"plan {usage['plan']}")
    return '\n'.join(lines)

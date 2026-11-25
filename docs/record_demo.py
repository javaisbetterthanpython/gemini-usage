#!/usr/bin/env python3
"""Render docs/demo.gif with agg using the real CLI and illustrative local data.

Run from a checkout: python3 docs/record_demo.py
Requires agg (https://github.com/asciinema/agg) on PATH. The recorded commands
use no credentials or network. The temporary asciicast is deleted afterward.
Set GEMINI_USAGE_DEMO_FONT_DIR if DejaVu Sans Mono is outside agg's font search path.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests' / 'fixtures'
LOCAL_CLI = '''
import os
import subprocess
from pathlib import Path

from gemini_usage import api
from gemini_usage.auth import CredentialsNotFound
from gemini_usage.cli import main

def no_http(*args, **kwargs):
    raise AssertionError("the demo attempted an HTTP request")

def no_credentials(*args, **kwargs):
    raise CredentialsNotFound("the demo uses illustrative data")

def fake_agy(command, **kwargs):
    assert command[1:] == ['-p', '/usage', '--print-timeout', '60s']
    tsv = Path(os.environ['GEMINI_USAGE_DEMO_TSV']).read_text(encoding='utf-8')
    return subprocess.CompletedProcess(command, 0, tsv, '')

api._post_json = no_http
api.resolve_credentials = no_credentials
api._agy_command = lambda: 'agy'
api.subprocess.run = fake_agy
api.load_plan = lambda *args, **kwargs: 'Google AI Pro'
raise SystemExit(main())
'''


def main():
    agg = shutil.which('agg')
    if not agg:
        raise SystemExit('Install agg from https://github.com/asciinema/agg/releases first.')

    now = datetime.now(timezone.utc)
    short_reset = (now + timedelta(hours=2, minutes=42)).replace(second=0, microsecond=0)
    weekly_reset = (now + timedelta(days=2)).replace(hour=3, minute=0, second=0, microsecond=0)
    payload = json.loads((FIXTURES / 'quota_summary.json').read_text(encoding='utf-8'))
    weekly, short = payload['groups'][0]['buckets']
    weekly.update(remainingFraction=0.41, resetTime=weekly_reset.isoformat())
    short.update(remainingFraction=0.77, resetTime=short_reset.isoformat())

    events = []
    elapsed = 0.0

    def emit(text, delay=0.0):
        nonlocal elapsed
        elapsed += delay
        events.append([round(elapsed, 3), 'o', text.replace('\n', '\r\n')])

    def page():
        emit('\x1b[2J\x1b[H\x1b[?25l'
             '\x1b[1;36mgemini-usage | Antigravity plan limits\x1b[0m\n'
             '\x1b[90mIllustrative quota data\x1b[0m\n\n')

    with tempfile.TemporaryDirectory(prefix='gemini-usage-demo-') as directory:
        config = Path(directory)
        (config / 'last-usage.json').write_text(json.dumps(payload), encoding='utf-8')
        tsv = config / 'agy_usage.tsv'
        rows = []
        for group in payload['groups']:
            for bucket in group['buckets']:
                remaining = f"{bucket['remainingFraction']:.0%}"
                reset = bucket.get('resetTime', '1970-01-01T00:00:00Z')
                rows.append('\t'.join((group['displayName'], bucket['displayName'], remaining, reset)))
        tsv.write_text('\n'.join(rows) + '\n', encoding='utf-8')
        env = dict(os.environ, GEMINI_USAGE_HOME=directory, TZ='UTC',
                   PYTHONPATH=str(ROOT / 'src'), PYTHONIOENCODING='utf-8',
                   GEMINI_USAGE_DEMO_TSV=str(tsv))

        def record(args, expected=0, show_exit=False, agy_only=False):
            command = 'gemini-usage' + ((' ' + ' '.join(args)) if args else '')
            if show_exit:
                command += '; echo "exit: $?"'
            emit('\x1b[32m$ \x1b[0m')
            for char in command:
                emit(char, 0.035)
            emit('\n', 0.2)
            run_env = dict(env, GEMINI_USAGE_HOME=str(config / 'empty')) if agy_only else env
            result = subprocess.run([sys.executable, '-c', LOCAL_CLI] + args,
                                    capture_output=True, text=True,
                                    cwd=ROOT, env=run_env, timeout=15)
            if result.returncode != expected or result.stderr:
                raise RuntimeError(f'{command} failed: {result.stderr}')
            if agy_only and '(from the agy CLI)' not in result.stdout:
                raise RuntimeError('The fallback scene did not use the agy CLI.')
            emit(result.stdout, 0.15)
            if show_exit:
                emit(f'exit: {result.returncode}\n')

        page()
        record([])
        elapsed += 4
        page()
        record(['--all'])
        elapsed += 6
        page()
        record(['--warn', '50'], expected=1, show_exit=True)
        elapsed += 4
        page()
        record(['--format', 'short'])
        emit('\n\x1b[90mWhen the direct endpoint fails, the Antigravity CLI can answer:\x1b[0m\n\n', 2)
        record([], agy_only=True)
        cast = config / 'demo.cast'
        with cast.open('w', encoding='utf-8') as stream:
            stream.write(json.dumps({'version': 2, 'width': 104, 'height': 20,
                                     'title': 'gemini-usage plan limits demo'}) + '\n')
            for event in events:
                stream.write(json.dumps(event) + '\n')
        font_dir = os.environ.get('GEMINI_USAGE_DEMO_FONT_DIR')
        font_args = ['--font-dir', font_dir] if font_dir else []
        subprocess.run([agg, *font_args, '--theme', 'github-dark', '--font-size', '17',
                        '--font-family', 'DejaVu Sans Mono', '--idle-time-limit', '8',
                        '--last-frame-duration', '5', str(cast), str(ROOT / 'docs/demo.gif')],
                       check=True)
    print('Regenerated docs/demo.gif')


if __name__ == '__main__':
    main()

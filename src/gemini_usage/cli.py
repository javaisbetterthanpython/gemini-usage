"""Command-line entry point for gemini-usage."""

import argparse
import json
import sys

from . import __version__
from .api import usage
from .report import render_limits, render_plain, render_short, warning_reached


def build_parser():
    p = argparse.ArgumentParser(
        prog='gemini-usage',
        description='Show Antigravity plan usage for the 5-hour and weekly windows.',
    )
    p.add_argument('--json', action='store_const', dest='format', const='json',
                   help='print the raw quota summary JSON (alias for --format json)')
    p.add_argument('--warn', type=int, nargs='?', const=70, metavar='N',
                   help='exit 1 when any usage window is at or above N%% (default 70)')
    p.add_argument('--warn-7d', type=int, nargs='?', const=70, metavar='N',
                   help='exit 1 when the Gemini 7-day window is at or above N%% (default 70)')
    p.add_argument('--all', action='store_true',
                   help='add group descriptions and the plan (plain format)')
    p.add_argument('--format', choices=('plain', 'json', 'short'),
                   help='output format (default: plain)')
    p.add_argument('-v', '--verbose', action='store_true',
                   help='log credential and usage sources and the plan to stderr')
    p.add_argument('-V', '--version', action='version', version='gemini-usage %s' % __version__)
    p.set_defaults(format='plain')
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        out = usage(verbose=args.verbose, include_plan=args.verbose or (args.all and args.format == 'plain'))
    except RuntimeError as exc:
        print('gemini-usage: ' + str(exc), file=sys.stderr)
        return 1
    if args.verbose and out.get('plan'):
        print('plan: ' + out['plan'], file=sys.stderr)
    if args.format == 'json':
        json.dump(out['raw'], sys.stdout, indent=1)
        print()
    elif args.format == 'short':
        print(render_short(out))
    else:
        print(render_plain(out))
        if args.all:
            details = render_limits(out)
            if details:
                print(details)
    if args.warn is not None and warning_reached(out, args.warn):
        return 1
    if args.warn_7d is not None and warning_reached(out, args.warn_7d, weekly_only=True):
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

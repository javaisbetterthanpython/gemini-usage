"""Read Antigravity's Google OAuth access token from the system keyring."""

import base64
import json
import subprocess
import sys
import time

from .report import timestamp

KEYRING_PREFIX = "go-keyring-base64:"
LOGIN_HELP = "run `agy` once to sign in with Google"


class CredentialsNotFound(RuntimeError):
    """Raised when no usable Antigravity access token can be located."""


def parse_credentials(secret):
    """Extract a bearer token with more than 60 seconds left."""
    try:
        secret = secret.strip()
        if secret.startswith(KEYRING_PREFIX):
            secret = base64.b64decode(secret[len(KEYRING_PREFIX):], validate=True)
        token = json.loads(secret)['token']
        access_token = token['access_token']
        expiry = timestamp(token['expiry']).timestamp()
        if not isinstance(access_token, str) or not access_token or access_token.isspace():
            raise ValueError
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        raise CredentialsNotFound('could not read Antigravity credentials') from None
    if expiry <= time.time() + 60:
        raise CredentialsNotFound('the Antigravity access token has expired or is about to expire')
    return access_token


def resolve_credentials(verbose=False):
    """Return the access token from Keychain or Secret Service."""
    if sys.platform == 'darwin':
        source = 'keychain'
        command = ['security', 'find-generic-password', '-s', 'gemini', '-a', 'antigravity', '-w']
    elif sys.platform == 'linux':
        source = 'secret-tool'
        command = ['secret-tool', 'lookup', 'service', 'gemini', 'username', 'antigravity']
    else:
        raise CredentialsNotFound('direct keyring access is unavailable on this platform')
    try:
        out = subprocess.run(command, stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, timeout=15)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise CredentialsNotFound(f'could not read Antigravity credentials from {source}') from None
    if out.returncode != 0:
        raise CredentialsNotFound(f'no Antigravity credentials found in {source}')
    if verbose:
        print('credentials: ' + source, file=sys.stderr)
    return parse_credentials(out.stdout)

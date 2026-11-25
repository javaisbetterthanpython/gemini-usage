# How this tool was built (a guide for the next LLM/engineer)

`gemini-usage` follows the layout, flags, and terminal output of
`codex-usage`. The protocol and fixtures came from a manual check with
Antigravity CLI 1.5.17.

## 1. The goal and discovery

Antigravity's `/usage` shows plan limits. Inspecting strings in the `agy` binary
revealed `v1internal:retrieveUserQuotaSummary` and
`v1internal:loadCodeAssist`. The first endpoint returns the model groups and
their shared usage windows. The second identifies the subscribed tier.

## 2. The request that returns both groups

```http
POST https://daily-cloudcode-pa.googleapis.com/v1internal:retrieveUserQuotaSummary
Authorization: Bearer <access token>
Content-Type: application/json
User-Agent: antigravity/cli/1.5.17 (darwin/arm64)

{}
```

Use the `daily-cloudcode-pa` host, as `agy` does. The production
`cloudcode-pa` host answers the same request with an older model list and
untouched windows: after real Gemini use it still reported 100% remaining.

The User-Agent is required for the `Gemini Models` group. A generic agent or a
fabricated version such as `0.0.0` returned a partial summary. Read the version
from `agy --version` with a five-second timeout and use the verified version
`1.5.17` if the installed version cannot be read. Map the OS to
`darwin`, `linux`, or `windows` and the architecture to `arm64` or `amd64`.
Use a 15-second `urllib` timeout and disable redirects so authorization stays
on the original request. HTTP 401 indicates a rejected token. HTTP 403
indicates a sign-in or license issue.

## 3. Credentials and refresh

The official CLI stores its Google OAuth token through go-keyring. Read that
entry with the macOS system Keychain tool or, on Linux, with `secret-tool` when
available. The secret consists of `go-keyring-base64:` followed by base64 JSON.
Read `token.access_token` and `token.expiry` only. Expiry is RFC 3339 and may
include a UTC offset or nanosecond precision. Truncate or pad fractional
seconds to six digits for Python 3.9 and skip the direct request when the
token expires within 60 seconds.

`agy` already implements sign-in and refresh. Letting it handle those steps
keeps Google OAuth client IDs, client secrets, and refresh logic out of this
package. Verbose logs can name the credential store.

## 4. The quota response

See [quota_summary.json](../tests/fixtures/quota_summary.json) for a complete
example. Each entry under `groups` provides a display name, optional
description, and buckets. Each bucket has a `window` of `5h` or `weekly`.
Top-level buckets display as the `other` group. Calculate percent used as
`(1 - remainingFraction) * 100` and round only for display. An absent
fraction defaults to 100% remaining, or 0% remaining if the bucket is disabled.
Render available reset timestamps in local time.

Keep the quota schema in the cache and JSON output. Filter display text to
exclude email addresses and the request token. The plan endpoint takes
`{"metadata": {"ideType": "ANTIGRAVITY"}}` and uses the same headers. Read
`paidTier.name` first, then `currentTier.name`. The rest of that response can
contain account information, including email in URLs, and is discarded.

## 5. The cache

Store the successful quota endpoint response as `last-usage.json` under
`GEMINI_USAGE_HOME` or `~/.gemini-usage`. A temporary file and `os.replace`
give concurrent readers a complete JSON document. Use file mtime to accept
an answer younger than five minutes before making a request, or younger than
an hour after both live methods fail.

## 6. The fallback through agy

When the token is missing or expired, or the endpoint path fails, invoke
`agy -p /usage --print-timeout 60s` with stdin closed, a temporary working
directory, and a 90-second subprocess timeout. The command refreshes the
stored token when needed.

Parse the four TSV columns in [agy_usage.tsv](../tests/fixtures/agy_usage.tsv).
Map the bucket display name to its window, convert the whole percent
remaining to a fraction, and omit the epoch timestamp used for an unset
reset. Use those readings for this invocation. The direct quota endpoint is
never retried. On a detail request, read the refreshed credential for the
optional plan lookup. A later invocation can use it for exact quota readings.

# Lessons

## Antigravity needs its real User-Agent

- A generic format or version `0.0.0` can return a successful response missing
  the Gemini group. Use the installed `agy` version or a verified fallback.

## The official CLI owns OAuth refresh

- Use the current access token for the direct request. The official CLI can
  refresh credentials and report quota in one fallback call.
- Keep the endpoint cache quota-only. The optional tier lookup can include
  account details in unrelated fields.

## PyPI tokens are project-scoped

- A scoped token can upload only to its project. Use an account-wide token
  for the first upload if the project does not yet exist, then use a token
  scoped to the new project for subsequent releases.

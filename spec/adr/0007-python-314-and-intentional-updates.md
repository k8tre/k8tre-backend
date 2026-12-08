# 0007. Python 3.14, current dependencies, and updates only by review

- Status: accepted
- Date: 2026-12-01
- Supersedes: the `fastapi[all]` consequence in ADR 0002

## Context

- The portal ran on Python 3.11, which has had security fixes only since
  2024 and reaches end of life in 2027-10.
- Its dependencies were frozen at the 0.2.0-beta.2 versions (ADR 0002). By
  2026-12-01, 50 of the 67 runtime packages had newer releases. A pip-audit
  scan found known vulnerabilities in 10 of them, among them authlib,
  pyjwt, cryptography and urllib3.
- `fastapi[all]` installed tooling the app never uses (CLI, cloud tooling,
  sentry-sdk, OpenTelemetry exporters).
- The base image and the CI actions were referenced by tags, which can move.

The portal is the main way into the TRE, so it should be the first service to
follow a strict update process.

## Decision

- **Python 3.14** (supported until 2030-10). 3.15 waits until every
  dependency has a ready-made build for it. frozenlist 1.8.0, which
  kubernetes needs through aiohttp, had none.
- **Dependencies upgraded** to the newest release at least 7 days old, and
  locked with that cutoff.
- **Explicit runtime dependencies instead of `fastapi[all]`**: only what the
  app imports or runs, pinned exactly. The runtime went from 67 to 52
  packages.
- **Everything pinned:**
  - Python packages in `uv.lock`
  - the base image and the uv image by digest; uv has a stage of its own so
    that Dependabot updates it, and CI reads the uv version from it
  - CI actions by commit SHA
  - the one exception: an OS fix the base image lacks (libzstd1 and OpenSSL
    today) is upgraded by name, not version, because Debian's security
    archive keeps only the newest build and an exact version would stop the
    build at the next fix. The image scan checks the result.
- **CVE gates in CI:**
  - pip-audit (PyPI and OSV) on the locked runtime dependencies
  - Trivy on the image, failing on fixable HIGH or CRITICAL findings before
    anything is pushed

  Both run on every PR and tag, and weekly.
- **Updates only through reviewed PRs.** Dependabot covers uv, docker and
  github-actions, with a 7-day cooldown for version updates. Security
  updates are not delayed.
- The general policy is the
  [patch and update strategy](../../docs/patch-and-update-strategy.md).

## Consequences

- At the time of the change:
  - no known vulnerabilities in the runtime dependencies
  - no fixable HIGH or CRITICAL findings in the image
- The behaviour is unchanged (tests and snapshots pass) apart from two
  response-header details:
  - `.js` files are served as `text/javascript` (Python's mimetypes)
  - responses carry `Vary: Origin` (Starlette's CORS middleware)
- A newly published CVE fails CI and blocks releases until it is fixed or
  given a recorded, time-limited exception.
- The base image's system pip is removed from the final image, because it
  bundled vulnerable packages and nothing uses it.
- Authlib 1.9 warns that its httpx integration is deprecated in favour of
  httpx2. It works today. Moving to httpx2 is a follow-up.

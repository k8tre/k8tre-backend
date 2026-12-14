# 0002. Pin the direct dependencies and lock all of them

- Status: accepted
- Date: 2026-11-24

## Context

`requirements.txt` had only lower bounds (`authlib>=1.2.1`,
`fastapi[all]>=0.101.0`, …), so every image build installed whatever was
newest. `0.3.0-rc.1` picked up Authlib 1.9.10, which builds its client on
httpx2. 82 packages changed against `0.2.0-beta.2`, and login broke
(`TypeError` in `/auth/callback`). A partial Dependabot bump of the unused
OpenTelemetry packages also made the requirements unresolvable.

## Decision

- Pin the direct dependencies exactly (`==`) to the versions in the
  known-good `0.2.0-beta.2` image: fastapi 0.140.0, authlib 1.7.2,
  python-dotenv 1.2.2, PyJWT 2.13.0, kubernetes 36.0.3.
- Lock every transitive dependency too: 67 pins, matching that image
  exactly. This was first done with pip-compile (`8e2ea14`), and with uv
  since ADR 0004.
- Drop packages nothing imports (python-jose, OpenTelemetry).
- Upgrades arrive as Dependabot PRs that change the pins and the lock, never
  silently at build time.

## Consequences

- An image build is reproducible from the lock. A dependency change is
  always a reviewed diff.
- Someone has to review and merge the Dependabot PRs. The OpenTelemetry
  group in `dependabot.yaml` is kept so those packages move together if they
  return.
- `fastapi[all]` still brings developer and cloud tooling into the image.
  The pins allow it, and it is listed as a finding.

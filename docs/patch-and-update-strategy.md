# Patch and update strategy for Python applications

| | |
| --- | --- |
| Applies to | Every Python application we build and run, including its container image and CI |
| Owner | _to be assigned (ISMS)_ |
| Approved by | _to be completed_ |
| Review | Every 12 months, and after any security incident caused by a dependency |

## 1. Purpose

To keep our applications free of known vulnerabilities without letting
untested code reach production. Updates happen on purpose and through review,
never as a side effect of a rebuild, and security fixes are applied quickly.

## 2. Principles

1. **Everything is pinned.** Every version that ends up in an image or runs in
   CI is fixed: the runtime, the dependencies, the base image and the CI
   actions. Rebuilding the same commit gives the same result. The one
   exception is an OS security fix applied ahead of the base image (section 3).
2. **Every change is a reviewed pull request.** Updates are proposed
   automatically, but a person approves and merges them.
3. **Newest is not automatically safest.** Routine updates wait 7 days after
   a release. Broken or compromised releases are usually found and withdrawn
   within that time.
4. **Security fixes don't wait.** They skip the waiting period and follow the
   response times in section 5.
5. **Fewer dependencies, less exposure.** Install only what the application
   uses. Optional extras that pull in tooling (CLIs, telemetry exporters,
   "all" bundles) are not used in production images.
6. **Supported versions only.** Python, the base image and the dependencies
   must be versions that still receive security fixes.

## 3. What is pinned, and how

| Item | How it is pinned |
| --- | --- |
| Python version | `requires-python` in `pyproject.toml`, and the base image |
| Direct dependencies | Exact versions (`==`) in `pyproject.toml` |
| All other dependencies | `uv.lock`, with hashes; builds use `--locked` |
| Development, docs and audit tools | Dependency groups in `pyproject.toml`, locked the same way, never installed in the image |
| Package manager (uv) | Its image, by tag **and** digest, as a stage of its own in the Dockerfile, so Dependabot updates it; CI reads the version from there; a minimum version in `pyproject.toml` |
| Base image | Tag **and** digest (`python:3.14-slim@sha256:…`) |
| OS packages patched ahead of the base image | Upgraded by name from the distribution's security repository (`apt-get install --only-upgrade <package>`), not by exact version: that repository keeps only the newest build, so an exact version stops the build at the next fix. The image scan checks the result. Removed when the base image catches up |
| CI actions | Full commit SHA, with the version as a comment |

## 4. How vulnerabilities and updates are found

| Check | When | Effect |
| --- | --- | --- |
| Dependency audit (pip-audit, PyPI and OSV databases) of the locked runtime dependencies | Every pull request, every release tag, weekly | Fails on any known vulnerability |
| Image scan (Trivy) of the built image, OS and Python packages | Every pull request, every release tag, weekly | Fails on fixable HIGH or CRITICAL findings; reports the rest |
| Dependabot security alerts | Continuously | Alert, and a security update PR where a fix exists |
| Dependabot version updates (dependencies, base image, package manager, CI actions) | Weekly, after a 7-day cooldown | Update PR |
| Runtime and base image support status | Every quarter | Upgrade plan if needed (section 7) |

The weekly runs matter: a vulnerability can be published against a version
we already run, with no change in our code.

## 5. Response times for vulnerabilities

The time runs from when a fix is available (or, if there is none, from
disclosure) until the fixed version is deployed to production. The severity
is the CVSS or advisory severity, adjusted by the service owner for how the
application actually uses the affected code.

| Severity | Internet-facing or authentication path | Other services |
| --- | --- | --- |
| Critical, or known to be exploited | 72 hours | 7 days |
| High | 7 days | 14 days |
| Medium | 30 days | 30 days |
| Low | Next routine update, at most 90 days | Next routine update, at most 90 days |

A failing audit or scan blocks releases, so it has to be dealt with before
the next release whatever its severity.

## 6. Routine updates

1. Dependabot opens update PRs weekly, once a release is 7 days old. Related
   packages are grouped so they move together.
2. The reviewer checks, for each PR:
   - the changelog for breaking changes and behaviour changes
   - that CI passes: tests, lint, dependency audit, image scan
   - that no other pinned version moved unexpectedly
3. Merge, release, and deploy to the test environment before production.
4. Larger upgrades (a new major version, many packages at once) are done by
   hand in their own PR:
   - pick the newest release that is at least 7 days old
     (`uv lock --upgrade --exclude-newer <date 7 days ago>`)
   - run the audit and the image scan before merging
   - compare the behaviour before and after (tests and a smoke test of the
     image)

Updates are applied at least monthly. Don't let them pile up: many small
updates are easier to review and roll back than one large one.

## 7. Python version and base image

- Run a Python version with **bugfix** support, or at least 12 months of
  security support left. Python's support dates are published at
  <https://devguide.python.org/versions/>.
- Start the move to a newer Python when the current one moves to
  security-only support, and finish it before end of life.
- Before upgrading, check that every dependency installs from a ready-made
  build for the new version. Compiling from source is a sign that a
  dependency doesn't support it yet.
- The base image follows the Python version. Dependabot proposes new digests
  of the same tag, which bring OS and Python patch releases.

## 8. Emergency security updates

1. The cooldown doesn't apply. If the fix is newer than the usual cutoff, lock
   it explicitly (`uv lock --upgrade-package <pkg>`).
2. The PR still goes through review and the full CI checks.
3. Deploy to the test environment, check the affected function, then deploy to
   production within the response time.
4. If the base image doesn't have an OS fix yet, upgrade that package by name
   in the Dockerfile (section 3) and record when to remove it.
5. Rollback is redeploying the previous image tag.

## 9. When there is no fix

1. Assess whether the vulnerable code is reachable in our application.
2. Reduce the risk where possible: remove or replace the dependency, disable
   the affected feature, or block it at the network or proxy level.
3. Record an exception, either in the scanner's ignore list
   (`pip-audit --ignore-vuln <ID>`, `.trivyignore`) or in the exceptions
   register. Each exception has the advisory ID, the reason, the owner and a
   review date at most 30 days ahead.
4. Remove the exception as soon as a fix exists, and apply the fix within the
   response time.

## 10. Records

These provide the evidence for this process. Keep them for the ISMS retention
period.

- Pull requests and their reviews: what changed, why and who approved it
- CI runs: audit and scan results for each release
- The SBOM and signature attached to each released image
- Dependabot alerts and their resolution
- The exceptions register (section 9)

## 11. Roles

| Role | Responsibility |
| --- | --- |
| Service owner | Keeps the application within these rules; triages findings; approves exceptions for Medium and Low |
| Reviewer | Reviews update PRs against section 6 |
| Security lead | Approves exceptions for High and Critical; owns this document |

## 12. Reference implementation

The portal repository implements this strategy:

| Requirement | Where |
| --- | --- |
| Pinned dependencies | `pyproject.toml`, `uv.lock` |
| Pinned base image, OS patches, no unused tools in the image | `Dockerfile` |
| Pinned CI actions, dependency audit, image scan, weekly run | `.github/workflows/` |
| Update PRs with a 7-day cooldown | `.github/dependabot.yaml` |
| How to upgrade and audit | [Development](development.md) |

# 0006. Publish the image as `ghcr.io/karectl/portal`

- Status: accepted
- Date: 2026-11-30

## Context

The image kept its monorepo name, `ghcr.io/karectl/karectl-backend`, when
the code moved to `karectl/portal` (ADR 0001). Everything else now says
portal: the repository, the Python package (ADR 0005) and the in-cluster
Service (`portal.backend.svc.cluster.local`). The issue asks for the image
to be renamed to `portal` too.

The old name appears in three places:

- karectl's per-environment overlays
  (`apps/backend/envs/*/image-patch.yaml`)
- the Kyverno `verify-image-signatures` pattern
  `ghcr.io/karectl/karectl-backend*`
- karectl's own manual `image-backend.yml`, which builds the old
  `ci/backend` copy

## Decision

- From the first release after `0.4.0-rc.1`, CI publishes
  `ghcr.io/karectl/portal` (`image-name: portal`).
  - The cosign key, the tag format (`<version>` without the `v`, plus
    `sha-<commit>`) and the pipeline stay the same.
  - The workflow file, workflow and job names stay the same, so required
    checks still match.
- Images already published under `ghcr.io/karectl/karectl-backend` stay
  where they are, for rollback and history.
- karectl changes on branch `chore/ss-portal-image`:
  - Kyverno verifies `ghcr.io/karectl/portal*` as well as
    `ghcr.io/karectl/karectl-backend*`. The Kyverno 1.18 CRD says
    "Wildcards ('*' and '?') are allowed", and the new entry has the same
    form as the existing one.
  - The base placeholder is renamed.
  - Each overlay switches to the new name when a portal tag is deployed to
    that environment.
- The old `karectl-backend*` pattern is removed only when no environment
  runs the old name. karectl's old `image-backend.yml` is removed later,
  together with `ci/backend`.

## Consequences

- GHCR has two packages during the transition. The new one must be made
  public after its first push, because karectl's Deployment pulls without
  credentials.
- The Trivy code-scanning category becomes `trivy-image-portal`, so its
  alerts start a new history.
- Rollback is a revert of the overlay change: the old image is still there.
- Until `ci/backend` is removed, a manual run of karectl's old workflow
  could publish a stale `karectl-backend` image. The cutover checklist says
  not to run it.
- `prd` pins `ghcr.io/karectl/karectl-backend:v1.0.0`, a `v`-prefixed tag
  this repo's pipeline never publishes. The tag format is not changed. When
  `prd` moves to the new name, it uses `ghcr.io/karectl/portal:<version>`
  without the `v`.

The steps are in `docs/release.md` (Cutover to `ghcr.io/karectl/portal`).

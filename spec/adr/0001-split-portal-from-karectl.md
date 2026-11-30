# 0001. Move the portal backend out of karectl into its own repository

- Status: accepted
- Date: 2026-11-19

## Context

The backend was developed in the `karectl/karectl` monorepo under
`ci/backend`, next to the manifests and the other platform images. Its code,
dependency updates and image builds were mixed with unrelated platform
changes, and it had no tests.

## Decision

Move the backend into `karectl/portal`, keeping its git history (the
`karectl/karectl#…` commits). The repo builds, scans, signs and publishes the
image itself (`8355abc`).

The deployment stays in karectl. `apps/backend` holds the Deployment and the
per-environment `image-patch.yaml` overlays, and ArgoCD applies them.

The image name `ghcr.io/karectl/karectl-backend` and the cosign key are kept,
so karectl's Kyverno `verify-image-signatures` policy, which matches
`ghcr.io/karectl/karectl-backend*`, keeps admitting the image.

## Consequences

- The portal has its own CI (tests, lint, image), Dependabot and releases
  (`v*` tags).
- A release becomes two changes: a tag here, then a tag bump in karectl's
  overlays (`docs/release.md`).
- The contract with karectl (forward-auth headers, the internal API, env
  vars, cookies) is now an interface between two repositories, so it is
  written down in `docs/contract.md`.
- Renaming the image is a separate, coordinated change, because the Kyverno
  pattern and the overlays name it.

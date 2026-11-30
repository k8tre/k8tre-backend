# Releases

A release is a git tag. CI turns the tag into a signed image, and a change
in `karectl/karectl` deploys it.

## 1. Tag

```sh
git tag v1.2.3            # or a pre-release, e.g. v1.2.3-rc.1
git push origin v1.2.3
```

`version` in `pyproject.toml` stays `0.0.0`. The tag is the release
version.

## 2. CI builds the image

The `Image - backend` workflow (`.github/workflows/image-backend.yml`)
runs on the tag push:

1. `tests` (pytest) and `lint` (ruff). The image job only starts if both
   pass.
2. `backend image` (`reusable-image-build.yml`):
   - builds the Dockerfile
   - scans the image with Trivy
   - pushes `ghcr.io/karectl/portal` with the tags `<version>`
     (the tag without the `v`, e.g. `1.2.3`) and `sha-<commit>`. There is
     no `latest`.
   - writes an SPDX SBOM
   - signs the image and attests the SBOM with cosign (key-based)

On pull requests the same workflow builds and scans, but pushes nothing. A
manual run builds and scans, and pushes only when "push" is ticked.

## 3. Deploy

In `karectl/karectl`, set the new tag in the overlay for each environment:

```
apps/backend/envs/dev/image-patch.yaml
apps/backend/envs/stg/image-patch.yaml
apps/backend/envs/prd/image-patch.yaml
```

```yaml
          image: ghcr.io/karectl/portal:1.2.3
```

ArgoCD rolls the Deployment once the change is merged. In dev, the Kyverno
policy `verify-image-signatures`
(`apps/kyverno/envs/dev/policies/verify-image-signatures.yaml`) checks the
cosign signature of `ghcr.io/karectl/portal*` images (and
`ghcr.io/karectl/karectl-backend*` until the old name is retired). It is set
to `Audit` with `required: false`, so a failure is reported, not blocked.

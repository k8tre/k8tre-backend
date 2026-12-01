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

1. `tests` (pytest), `lint` (ruff) and `dependency audit` (pip-audit on
   the locked runtime dependencies). The image job only starts if all three
   pass.
2. `backend image` (`reusable-image-build.yml`):
   - builds the Dockerfile
   - scans the image with Trivy, and stops on any fixable HIGH or CRITICAL
     finding, before anything is pushed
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

## Cutover to `ghcr.io/karectl/portal`

Releases up to `0.4.0-rc.1` were published as
`ghcr.io/karectl/karectl-backend`. The next tag is published as
`ghcr.io/karectl/portal` (ADR 0006). Do these steps once, in order.

1. **Merge the portal change** that sets `image-name: portal`.
2. **Tag the first release under the new name**, e.g. `v0.4.0-rc.2`. CI
   publishes `ghcr.io/karectl/portal:<version>` and `:sha-<commit>`,
   signed with the same cosign key.
3. **Make the new GHCR package public.** Org packages start private, and
   karectl's Deployment has no `imagePullSecrets`, so the pull would fail.
   Under the package's settings, set the visibility to public, and check
   that `karectl/portal` has Actions access to the package. Then confirm,
   logged out of `ghcr.io`:

    ```sh
    docker pull ghcr.io/karectl/portal:<version>
    cosign verify --key <karectl cosign public key> ghcr.io/karectl/portal:<version>
    ```

4. **Finish karectl branch `chore/ss-portal-image`.** It already has:
    - `3c31ad89`: Kyverno verifies `ghcr.io/karectl/portal*` as well as the
      old pattern
    - `1fb70334`: the base placeholder is renamed

    Set `apps/backend/envs/dev/image-patch.yaml` and `stg/image-patch.yaml`
    to `ghcr.io/karectl/portal:<version>`, the tag from step 2. Only then
    merge it, so no environment points at an image that doesn't exist.
5. **Check dev after ArgoCD syncs.**
    - The backend pod runs `ghcr.io/karectl/portal:<version>`.
    - Kyverno's policy report shows the signature verified. The policy is
      `Audit`, so a failure wouldn't block the pod; look for it.
    - `/health` returns 200, login works, and JupyterHub and Guacamole open
      through forward-auth.

    Then do the same in stg.
6. **prd moves with its next release.** It pins
   `ghcr.io/karectl/karectl-backend:v1.0.0`, but this repo publishes tags
   without the `v` (`1.0.0`), so that tag never came from this pipeline.
   The tag format is not changing. When prd is promoted, set it to
   `ghcr.io/karectl/portal:<version>` without the `v`, and check that the
   tag exists first.
7. **Don't run karectl's old `.github/workflows/image-backend.yml`.** It
   still builds `ci/backend` as `ghcr.io/karectl/karectl-backend` on manual
   dispatch, and would publish a stale image under the old name. It is
   removed later, together with `ci/backend`.
8. **Retire the old name** once no environment uses it: remove
   `ghcr.io/karectl/karectl-backend*` from the Kyverno policy. Keep the old
   packages for history.

**Rollback:** revert the overlay change in karectl, which points the
environment back at `ghcr.io/karectl/karectl-backend:0.4.0-rc.1`. The old
images and the old Kyverno pattern are still there.

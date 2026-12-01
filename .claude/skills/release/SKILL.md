---
name: release
description: Publish a whale-auth-tools release. Pushes the v<version> tag so CI publishes the container image to GHCR, waits for it, then pushes the helm-v<version> tag so CI publishes the Helm chart. Checks versions, tests and CI first, and asks for confirmation before pushing any tag.
argument-hint: "[--chart-only]"
disable-model-invocation: true
---

# Release image and chart

A release is two git tags, each published by its own GitHub Actions workflow:

1. **`v<app version>`:** `.github/workflows/build-image.yml` publishes
   `ghcr.io/scilifelabdatacentre/whale-auth-tools:<app version>`.
2. **`helm-v<chart version>`:** `.github/workflows/publish-helm.yml`
   publishes the chart to
   `oci://ghcr.io/scilifelabdatacentre/whale-auth-tools/charts`.

The chart pulls the image tag in its `appVersion`, so **the image must be
published before the chart**. Pushed tags are public and trigger publication;
packages pushed to GHCR cannot be quietly withdrawn. Do not run a step out of
order, and do not continue after a failure without asking the user.

With `--chart-only`, the app version is unchanged and its image is already
published. Skip the image tag and release only the chart.

Versions are managed by the `sync-versions` skill and its script:
`python3 .claude/skills/sync-versions/scripts/versions.py`. If versions need
changing, stop and tell the user to run `/sync-versions`, commit, and merge
first. A release never edits files.

## 1. Preflight (read-only)

Run all of these and stop at the first failure, reporting what failed:

1. `git fetch origin --tags`
2. The current branch is `main` and `git status --porcelain --untracked-files=no`
   is empty.
3. `git rev-parse HEAD` equals `git rev-parse origin/main`, so the release
   is exactly what is on GitHub.
4. `python3 .claude/skills/sync-versions/scripts/versions.py check` exits 0. With
   `--chart-only`, use `check --chart-only` instead.
5. Tests pass: `python -m pytest`. Use the project's Python 3.11+ environment.
   If it is broken, say so and ask before continuing.
6. The chart renders with the deployment overlay:
   `helm lint charts/whale-auth-tools -f deploy/openllm-charts/whale-auth-tools.values.yaml`
7. CI for this commit passed:
   `gh run list --commit "$(git rev-parse HEAD)" --json workflowName,status,conclusion`.
   Every run must be `completed` with conclusion `success`. If runs are still
   in progress, wait for them with `gh run watch <id> --exit-status`.

## 2. Confirm

Show the user exactly what will happen and wait for an explicit yes:

```
Commit     <short sha> <subject>
Image tag  v<app>        -> ghcr.io/scilifelabdatacentre/whale-auth-tools:<app>
Chart tag  helm-v<chart> -> oci://ghcr.io/scilifelabdatacentre/whale-auth-tools/charts/whale-auth-tools:<chart>
Changes    git log --oneline <previous v* tag>..HEAD (summarised)
```

## 3. Publish the image (skip with --chart-only)

```sh
git tag -a "v<app>" -m "whale-auth-tools <app>"
git push origin "v<app>"
```

Push only this tag, never `--tags`. Then find and watch the run the tag
started. It can take a few seconds to appear:

```sh
gh run list --workflow build-image.yml --branch "v<app>" --json databaseId,status,conclusion
gh run watch <databaseId> --exit-status
```

If the run fails, stop. Show the failing step's log
(`gh run view <id> --log-failed`) and do not push the chart tag. Do not delete
or move the pushed tag without the user's explicit agreement.

## 4. Publish the chart

Only after the image run succeeded, or with `--chart-only`:

```sh
git tag -a "helm-v<chart>" -m "whale-auth-tools chart <chart>"
git push origin "helm-v<chart>"
gh run list --workflow publish-helm.yml --branch "helm-v<chart>" --json databaseId,status,conclusion
gh run watch <databaseId> --exit-status
```

If it fails, stop and show `gh run view <id> --log-failed`.

## 5. Report

Tell the user what was published, with links to both workflow runs, and how to
deploy it:

```sh
helm upgrade --install whale-auth-tools \
  oci://ghcr.io/scilifelabdatacentre/whale-auth-tools/charts/whale-auth-tools \
  --version <chart> --namespace openllm \
  -f deploy/openllm-charts/whale-auth-tools.values.yaml
```

Remind them that new GHCR packages start private. If the cluster pulls
anonymously, someone must set the package visibility to public. Do not run
`helm upgrade` against a cluster as part of a release unless the user asks.

---
name: sync-versions
description: Show, check, or bump the whale-auth-tools release versions (pyproject.toml version, Chart.yaml appVersion and Chart.yaml version) so they stay in sync. Use when preparing a release, bumping the app or chart version, or when a release workflow failed with a version mismatch.
argument-hint: "[app version] [chart version]"
---

# Sync versions

Three numbers make up a whale-auth-tools release:

| Where | Field | Meaning | Release tag |
| --- | --- | --- | --- |
| `pyproject.toml` | `[project] version` | Application and container image version | `v<version>` |
| `charts/whale-auth-tools/Chart.yaml` | `appVersion` | Image tag the chart pulls; **must equal** the pyproject version | — |
| `charts/whale-auth-tools/Chart.yaml` | `version` | The chart's own version | `helm-v<version>` |

The image workflow refuses a `v*` tag that does not match both the pyproject
version and `appVersion`. The Helm workflow refuses a `helm-v*` tag that does not
match the chart `version`. The API reports the pyproject version, through
package metadata, so there is no third copy to edit.

Use the bundled script for every read and edit. Do not edit these fields by
hand:

```sh
python3 .claude/skills/sync-versions/scripts/versions.py show
python3 .claude/skills/sync-versions/scripts/versions.py check
python3 .claude/skills/sync-versions/scripts/versions.py set --app 0.3.0 [--chart 0.0.5]
```

`check` exits 1 if the app version and `appVersion` differ, a version is not
`MAJOR.MINOR.PATCH`, or `v<app>` or `helm-v<chart>` already exists as a git
tag. Run `git fetch --tags` first so the tag check sees released versions.

## Steps

1. Run `git fetch --tags`, then `versions.py show`. Tell the user the current
   versions and which ones are already released.
2. Decide the new versions:
   - **App version:** use the one the user gave. Otherwise, propose one by
     looking at the changes since the last `v*` tag (`git log v<last>..HEAD`).
     Use a patch bump for fixes, a minor bump for new features or new
     configuration, and a major bump for breaking API changes. Ask the user to
     confirm a proposed version before setting it.
   - **Chart version:** bump it whenever the app version changes, because
     `appVersion` is part of the chart, and whenever anything under
     `charts/whale-auth-tools/` changed since the last `helm-v*` tag. If
     `--chart` is omitted, the script bumps the chart's patch version only when
     the current one is already released; otherwise it keeps it.
   - Never reuse a version that already has a tag.
3. Run `versions.py set ...` and then `versions.py check`. Both must exit 0.
4. Search the docs and overlay for hard-coded old versions and update them if
   they describe the current release:
   `grep -rn "<old version>" README.md deploy charts`. Do not add an
   `image.tag` to `deploy/openllm-charts/whale-auth-tools.values.yaml`; the
   chart pulls its `appVersion`.
5. Show the user `git diff` of the version changes. Do not commit or tag unless
   asked. Publishing is the `/release` skill's job.

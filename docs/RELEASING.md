# Releasing DGC

Production releases are projections of reviewed Git commits. They are never assembled from an
uncommitted working tree and `main` is never force-pushed.

Keep maintainer session exports, private audit notes, handoffs and machine-specific evidence outside
the tracked repository. `scripts/check-public-content.py` runs in preflight; runtime and website
allowlists separately reject undeclared files. Public provider integrations and technical
documentation remain part of the source.

The CLI/core and editor extension intentionally have independent version streams. Core metadata is
derived from `dgc.__version__`; editor metadata is derived from `editors/vscode/package.json` and
must agree with its package lock. The two channel versions do not need to be numerically equal.

Public GitHub (`OpenPeach-ai/dgc`) is the **product** only: CLI, extension, SDK, tests, release
scripts. `scripts/check-public-content.py` (preflight + CI job `public-tree`) fails if `site/`,
`site-src/`, `qa/site/`, `wrangler.json`, or website build scripts are tracked. vibedgc.com is
deployed from a local maintainer tree, not from a public git commit.

## Marketplace proof snapshot

The website source and its measurement script live in the private maintainer site tree. The former
`Site metrics snapshot` workflow is no longer present in the public product repository. Before a
site release, run the following from the maintainer site tree to fetch a fresh public Marketplace
observation into a temporary file, review it, and promote it through the history validator:

```bash
METRICS_STAGE=$(mktemp -d)
METRICS_JSON="$METRICS_STAGE/site-metrics.json"
python3 scripts/site-measurement.py refresh-marketplace \
  --output "$METRICS_JSON" --history-input site-src/data/site-metrics.json
python3 scripts/site-measurement.py check-marketplace \
  --input "$METRICS_JSON" --max-age-hours 48
```

Inspect `"$METRICS_JSON"` for its source, observation time, install count and history. Then run:

```bash
python3 scripts/site-measurement.py promote-marketplace \
  --input "$METRICS_JSON" --max-age-hours 48
python3 scripts/build-site.py
python3 scripts/site-measurement.py check-marketplace --max-age-hours 48
python3 scripts/build-site.py --check
rm -rf -- "$METRICS_STAGE"
```

Review the changed site source and generated pages. The validator refuses stale candidates, count
regressions, conflicting observations and history rewinds. If the observation is older than 48
hours when deploying, fetch a fresh one instead of weakening the gate. Keep site source and
measurement artifacts out of the public product repository.

When a release refreshes the required editor capture, first build and stage the extension at a clean
reviewed precursor commit, then record the installed verified VSIX. Commit the capture manifest and
media before choosing core source commit A. The extension bundle may retain its precursor source
commit: `verify_bundle` requires that commit to be an ancestor and every editor/backend protocol source
to remain unchanged. Reuse those exact captured bytes at A; rebuilding would invalidate the capture's
checksum binding. Record the current CLI capture before A as well. This preserves independent CLI
and extension provenance without permitting non-site changes after the core source tag.

1. Make version and release-note changes in a pull request. Never reuse a published CLI or extension
version. Ensure required CI and CodeQL checks are green and the source branch is clean. Commit the
   reviewed **product** sources as commit A and create annotated tag `vX.Y.Z` at A. Do not commit
   `site/` or `site-src/`.
   Before A, refresh `SECURITY_RELEASES` and `AS_OF` in `dgc/node_check.py` from Node's latest
   security release (nodejs.org/en/blog/vulnerability), so `dgc doctor` names the right fix for an
   out-of-date Node; drop a line from the table when Node ends it, and raise `OLDEST_SUPPORTED`.
   Also before A, every dependency that reaches users is at its latest version, tested with this
   release, or has a written reason: `pip index versions <name>` for each pin in `requirements.lock`
   and `pyproject.toml` (and `sdk/scripts/requirements-release.txt`), `npm outdated` in
   `editors/vscode` and `sdk/typescript`, and the commit pins in `.github/workflows` (resolve an
   annotated tag with `git ls-remote <repo> 'refs/tags/vX^{}'`). Then, in `editors/vscode`, run
   `node scripts/bundle-licenses.mjs` and set the versions in `THIRD_PARTY_NOTICES.md`;
   `test/bundle-licenses.test.mjs` fails until both match what ships. Held on purpose: the
   setuptools build floor (pip takes the newest at install), `@types/vscode` (the editor floor),
   `@types/node` (the oldest supported editor's Node), and build-only majors (TypeScript, jsdom)
   until each is its own change.
2. At A, run `scripts/preflight.sh`, `scripts/build-release.sh`, and (when applicable)
   `scripts/release-extension.sh --build` (or reuse the verified captured precursor bundle).
   Preflight includes `scripts/check-public-content.py`, which rejects website paths in the git
   index. Optional local site deploy (Cloudflare) uses the untracked maintainer tree; it is not a
   public git commit.
3. From clean A, run `scripts/github-release.sh vX.Y.Z`. It verifies the tag matches `dgc.__version__`
   and HEAD, runs preflight, then atomically pushes A to public `main` and the tag. The tag workflow
   creates the GitHub Release. It reruns product gates, builds the Python distribution and
   deterministic runtime-only `dgc.tar.gz`, generates a CycloneDX SBOM whose components exactly
   match the archive's `requirements.lock`, and attaches that SBOM and provenance. Because that lock
   records the installed closure but not dependency edges, the SBOM leaves the optional relationship
   graph unknown rather than mislabeling transitive packages as direct. The editor VSIX is a separate
   artifact: its npm build/development graph must never be mixed into the core runtime SBOM. The
   release gate deliberately accepts only the deterministic fields emitted by DGC's generator—even
   though CycloneDX supports optional extensions—and size-bounds and credential-scans every sidecar.
   The installer archive must never include maintainer scripts, internal tests, benchmark material,
   CI configuration, website source, or internal documentation.

   If a hosted runner's release environment needs a correction after the immutable tag is public,
   review a release-infrastructure-only change on `main`, then dispatch the same `Release` workflow with the
   existing `vX.Y.Z` tag. The workflow checks out that tag for every test and build job and verifies
   that it remains on public `main`; the workflow change cannot alter the product source or move the
   tag. The workflow still creates the GitHub Release after its full source matrix passes.

   When the release job fails on a check that passed on the commit's own CI run and the workflow
   can't be dispatched again, the release is published by hand from the same tag with the files the
   promotion built: the same archive, checksum, SBOM and `provenance.json`, but no GitHub
   attestation. Add its version to the attestation sentences in `SECURITY.md` and `README.md`; the
   website's security page names no version and links to `SECURITY.md`. When a release does carry an
   attestation, make it the "latest that has one" there.
4. The local promotion binding deliberately permits an unpublished tagged source commit; deployment
   and tagged-release gates additionally require that source on public `origin/main`. Deployment is a
   separate final action: `DGC_ENV_FILE=/path/to/private.env scripts/deploy-site.sh`. The script
   requires a clean `main` exactly equal to `origin/main`, enforces a binding-free static Pages
   configuration, runs the complete browser and all-route Lighthouse acceptance gates, and validates
   an exact allowlisted staging directory. Cloudflare credentials are scoped only to the final pinned
   Wrangler upload after every local gate passes.
5. The editor has four deliberately separate phases:

   - `scripts/release-extension.sh --build` creates and verifies registry and self-hosted VSIX files
     bound to the current commit.
   - `scripts/release-extension.sh --stage-site` copies only the verified self-hosted VSIX into the
     site projection; review and commit it separately.
   - `VSCE_PAT=... scripts/release-extension.sh --publish-marketplace` publishes only Marketplace.
   - `OVSX_PAT=... scripts/release-extension.sh --publish-open-vsx` publishes only Open VSX.

   There is intentionally no combined `--publish` mode and no extension phase deploys the website.

After promotion, verify the site checksum, installer, `version.json`, Marketplace and Open VSX
versions, GitHub tag SHA, representative production routes, retired form/blog/API 404s, and a clean
install in a temporary home. If promotion fails, do not rebuild: fix the channel and promote the
same bytes. Roll back by redeploying prior committed site artifacts; never move or rewrite an
existing release tag.

## Google sign-in: the file vibedgc.com serves

The Google Workspace plugin signs in with DGC's own Google app (a desktop app client). Its client id is in
`dgc/plugin_catalog.json`; its secret is never in this repository. DGC fetches it at sign-in from
`https://vibedgc.com/oauth/google-client.json`, which the site must serve with `Content-Type: application/json`,
no redirect, and this body (the secret from the Google Cloud console, under Clients):

```json
{"client_id": "<the catalog's client_id>", "client_secret": "<the client's secret>"}
```

Google's downloaded client JSON (`{"installed": {...}}`) is also accepted as is. DGC refuses the file when its
`client_id` differs from the catalog's. Rotating the secret at Google needs only the file changed; existing sign-ins
keep refreshing with the secret they were made with until Google stops accepting it, then sign in again.

**Before the site serves it (maintainers only):** set `DGC_MAINTAINER_OAUTH_CLIENT_FILE` to the path of the client
JSON you downloaded from Google (mode 600; DGC refuses a file others can read). DGC then uses that file in place of
the address, for the client it names. It is a testing aid, not a user setting: never document it for users or put
the file in a repository.

## SDK releases

The SDK (`dgc-sdk` on PyPI, `@vibedgc/sdk` on npm) has its own version stream and
tags, `sdk-vX.Y.Z`; `vX.Y.Z` tags are CLI releases only. Bump every SDK version surface together
(`tests/test_sdk_packaging.py` checks them), regenerate and sign the checkout manifest with
`make -C sdk sbom`, and dry-run the build with `bash sdk/scripts/release-sdk.sh`. After the commit
is on public `main`, push an annotated `sdk-vX.Y.Z` tag at it. `.github/workflows/publish-dgc-sdk.yml`
is the only publisher: it builds from the tag, tests the built wheel, uploads to PyPI through
Trusted Publishing, publishes the npm package through OIDC Trusted Publishing, and attaches the
same bytes (with attestations, SBOM and `SHA256SUMS`) to a
GitHub release that does not take the Latest badge from the CLI. Never upload SDK files by hand.

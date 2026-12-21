# Propose a Foundation update in a consumer repository

This example runs in a product repository. It queries a reviewed Business Pack
revision, checks one group and refreshes one PR. Nothing runs automatically in
Business Pack. The consumer owns branch choices, update holds, tests and merges.

## Try a preview first

1. Use a disposable checkout of your product with Git, Python 3.10+ and Ruby.
   Copy `propose.py` to its root. Adjust `RECIPE` to the actual Recipe path
   (the file stem must match its id). Adjust both occurrences of
   `recipes/robot.yaml` in the workflow too.
2. Set `TRACK` to Foundation component IDs and branch names. This example
   checks Core on main and holds Endpoint with a reason. Remove a hold to
   resume comparisons. Do not use this example on a shared pin, a generated
   file or a release with matching Docker, lockfile or license fields until
   the consumer updates and validates them together.
3. Run these commands from the product root with a trusted Recipe and Git
   configuration. Reserve `.business-pack` for the temporary tooling checkout.

```bash
git clone https://github.com/hakoniwalab/hakoniwa-business-pack.git .business-pack
git -C .business-pack checkout --detach b7c8d041cddd525b0d8fcf4755ab99c9feeaf9c3
python3 -I propose.py
python3 -I propose.py --write
git diff -- recipes/robot.yaml
```

Preview prints current and candidate commits without editing. A missing ref
or failed lookup stops the job. The sample runs Business Pack's
`update-revision` on one temporary copy for all candidates, including in
preview. Only a successful batch with `--write` replaces the original.
Use a single writer and a standalone Recipe. Duplicate SHA literals and
values that YAML would interpret as numbers are rejected. Quote numeric
revisions. Run `python3 -m unittest` in the example
directory for offline tests. A different SHA can be a rewind. Inspect the
upstream history and run consumer tests before merging.

## Enable proposals

Copy `update-assets.yml` into the consumer's `.github/workflows/`. Keep the
default branch guard and pinned actions. For manual-only evaluation remove
the schedule before copying. Manual runs default to preview. Scheduled runs
propose changes on Tuesdays at 03:23 UTC. Keep the bot branch exclusive to
automation. A new candidate refreshes the same PR. A hold or no change leaves
any existing PR untouched, so close obsolete proposals manually. For a second
independent group use distinct files, branch and concurrency key.

The example gives the built-in token read access. Only the PR action receives
`ASSET_PR_TOKEN`. Set it as a repository Actions secret using a fine-grained
token restricted to this consumer with Contents and Pull requests read/write.
Check organization approval, allowed actions and expiration. For multiple
products, consider a GitHub App installed only on selected repositories.
Mint a short-lived installation token at runtime and supply that step's output
to the PR action. Never store an expiring installation token as a static secret.
Keep write credentials out of PR test jobs and never run this workflow on
untrusted PR code.

If using `github.token` instead, the job needs Contents and Pull requests
write permissions and both organization and repository policies must allow
Actions to create PRs. Check whether CI requires approval. In
[Robot Arm's tests](https://github.com/teras-project/hakoniwa-robot-arm/issues/79)
the built-in token needed approval for CI. A scoped PAT ran CI unattended.

## Verify delivery without waiting for a release

In a sandbox consumer, disable the schedule, use a unique test branch and
set `draft: true` on the PR action. Replace the plan step with the following
step and change `add-paths` to an existing tracked document covered by CI.

```yaml
- id: plan
  if: ${{ !inputs.preview }}
  run: |
    echo "Temporary delivery check $GITHUB_RUN_ID" >> README.md
    echo 'changed=true' >> "$GITHUB_OUTPUT"
```

1. Dispatch with preview off. Check the draft diff and confirm that the
   pull_request run starts without approval for that exact head SHA.
2. Wait for CI, then dispatch again. Check that the same PR gets a different
   head SHA and a new successful run. Check event filters, permissions and
   token expiration if either run is missing.
3. Close without merging, delete the temporary branch and remove the test
   workflow. Restore the real plan and file allowlist before enabling schedules.

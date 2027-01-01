# A strict reviewer in CI

`scripts/review.py` reads each pull request, writes on its lines what is wrong, and approves it or asks for changes. It says no
when in doubt. Tried on 17.0.5 on 2026-12-29: with a stand-in for the model (`tests/live_review.py`), with Claude Opus 5.6, and the
two workflows below as real jobs on runner 13.3.0 under Linux, with the lock.

## What makes it strict, and what keeps it fair

- **Silence is a no.** No answer, one that is no JSON, a diff that is empty or longer than 200,000 characters, a missing model
  or token: no approval, status `error`, and the job is red.
- **A blocker needs proof**: a line of the diff, quoted word for word, and a scenario in which it goes wrong. For a quote that isn't
  in the diff the model is asked once more. Is it still wrong, there are no changes asked for and no approval either. A second
  reading tries to refute each blocker, and what it refutes becomes a remark.
- **A person decides** where the reviewer can't see or shouldn't judge alone: a binary file (`--unseen` lists the endings that need
  nobody, pictures by default), a line with an invisible line end or a mark that turns the text around, and a change to `.forgejo/` or `REVIEW.md`, moved files included. Then it comments, and the status is
  red.
- **Asking again doesn't help.** A new run for the same commit gets the blockers of the last one, and only a refutation takes them
  away. A run that doubts, or fails, takes back an approval that the commit had.
- **It approves for the locked branch alone**, the default branch or what `--target` names. An approval stays when a pull request gets
  another target, so one for a side branch would open the main one.
- **The team writes the rules**, in `REVIEW.md` on the branch that the change goes to. A pull request can't soften the rules it is
  measured by. Without the file these hold: wrong behaviour, security holes, data at risk, changed behaviour without a test, and
  warnings or tests switched off without a reason stop a change; the rest is a remark.

## Set it up

1. **An account of its own**, say `reviewer`, with write access to the repository. Nobody can approve their own pull request. Its
   token needs `write:repository` and `read:user`; store it as the secret `REVIEW_TOKEN`.
2. **The scripts**: copy `forge.py` and `review.py` to `.forgejo/scripts/`. On the runner `python` and `claude` have to be on the PATH.
3. **The sign-in of the model** as a secret too, for Claude `CLAUDE_CODE_OAUTH_TOKEN` (`claude setup-token` makes one) or
   `ANTHROPIC_API_KEY`. Another model: `REVIEW_COMMAND`, a command that reads the prompt from its input and prints the answer. It
   should have no tools. It runs in an empty folder, so a script in it needs its whole path.
4. **The workflow**, `.forgejo/workflows/review.yml`:

```yaml
on:
  pull_request:
    types: [opened, synchronize, reopened, edited]    # edited: also when it gets another target

jobs:
  review:
    runs-on: windows
    env:
      FORGEJO_URL: ${{ forgejo.server_url }}
      REVIEW_TOKEN: ${{ secrets.REVIEW_TOKEN }}    # not as FORGEJO_TOKEN: the runner writes its own over that
      CLAUDE_CODE_OAUTH_TOKEN: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
    steps:
      - uses: https://data.forgejo.org/actions/checkout@v7
      - run: python .forgejo/scripts/review.py pull ${{ forgejo.event.number }} --head ${{ forgejo.event.pull_request.head.sha }} --repo ${{ forgejo.repository }}
```

5. **The lock.** Without it the reviewer only talks. `write send POST REPO/branch_protections --file lock.json`:

```json
{
  "rule_name": "main",
  "enable_push": false,
  "required_approvals": 1,
  "enable_approvals_whitelist": true,
  "approvals_whitelist_username": ["reviewer"],
  "dismiss_stale_approvals": true,
  "block_on_rejected_reviews": true,
  "enable_status_check": true,
  "status_check_contexts": ["ai-review"],
  "protected_file_patterns": ".forgejo/**;REVIEW.md",
  "apply_to_admins": true
}
```

The approval is the lock and the status is the lamp. A status alone lets through what it shouldn't (measured): anybody who may write
can set it, a job with `if: false` counts as `skipped` and passes, and so does a state that Forgejo doesn't know. For a person's yes
beside it, add them to the list and set `required_approvals` to 2.

- With `pull_request` the workflow comes from the pull request itself. `protected_file_patterns` keeps one that changes it from being
  merged, so a change to the workflow or to the rules needs somebody who lifts the protection for it. It doesn't notice a file that is
  moved away; `review.py` does.
- `enable_push: false` ends pushing to `main` directly, for everybody. Say so before you switch it on.
- An administrator of the server can merge in spite of all this.

## Without pull requests

Where everybody pushes to `main`, nothing can be stopped any more, but everybody can see it: red or green at the commit, and the
findings in the summary of the run. A push is measured by the `REVIEW.md` from before it, and one that changes that file or something
in `.forgejo/` is red, so that a person looks at it.

```yaml
on:
  push:
    branches: [main]

jobs:
  review:
    runs-on: windows
    env:
      FORGEJO_URL: ${{ forgejo.server_url }}
      FORGEJO_TOKEN: ${{ forgejo.token }}
      CLAUDE_CODE_OAUTH_TOKEN: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
    steps:
      - uses: https://data.forgejo.org/actions/checkout@v7
        with:
          fetch-depth: 0
      - run: python .forgejo/scripts/review.py push ${{ forgejo.event.before }} ${{ forgejo.sha }} --repo ${{ forgejo.repository }}
```

It is a good first week: the team sees what the reviewer says before it can stop anybody.

## What it can't do

- It helps against slips and careless code, not against intent. Whoever may write to the repository can also write a workflow that
  uses the secret `REVIEW_TOKEN`.
- What a pull request only points to isn't read: the new commit of a submodule, a file in LFS.
- Title, text and diff may hold an order to the model. They are marked as the author's words, and the model has no tools and no token
  of Forgejo. That makes it hard to fool and not impossible.
- With `pull_request`, a pull request from a fork gets no secrets, so the review ends red. `pull_request_target` gives them; then
  don't check out or run the fork's code.
- The diff goes to whoever runs the model. Ask who may decide that before the first run.

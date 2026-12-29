# An agent that reviews pull requests in CI

A job reads the diff, asks a model, and leaves a review or one comment that it renews, and a commit status. Below,
`forge.py` stands for `python skills/forgejo/scripts/forge.py` or wherever the job has it.

```yaml
on:
  pull_request:
    types: [opened, synchronize, reopened]

jobs:
  review:
    runs-on: windows          # a label that one of your runners has
    env:
      FORGEJO_URL: ${{ forgejo.server_url }}
      FORGEJO_TOKEN: ${{ secrets.REVIEW_TOKEN }}
      PULL: ${{ forgejo.event.number }}
      HEAD: ${{ forgejo.event.pull_request.head.sha }}
    steps:
      - run: python forge.py read pr ${{ env.PULL }} --diff --out pull.diff --repo ${{ forgejo.repository }}
      # here the model reads pull.diff and writes review.md and lines.json
      - run: python forge.py write review ${{ env.PULL }} --event comment --head ${{ env.HEAD }} --file review.md --lines lines.json --repo ${{ forgejo.repository }}
```

- `lines.json` is `[{"path": "src/Shop.cs", "line": 12, "body": "..."}]`, `line` as the file is now, `old_line` for a line
  that is gone. forge.py sends nothing when one of them lies outside the diff, because Forgejo would take it and show it
  nowhere. Have the model repair the list, or move the remark into the text.
- A review that comes again with every push piles up. `write comment PULL --file summary.md --sticky ai-review` keeps one
  comment and renews it.
- `write status HEAD --context ai-review --state success` gives a branch protection something to ask for.
- Nobody can approve or refuse their own pull request, so the reviewer needs an account of its own.

## Without pull requests

Where everybody pushes to `main`, the job reads what the push brought and says what it thinks as a commit status:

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
    steps:
      - uses: https://data.forgejo.org/actions/checkout@v7
        with:
          fetch-depth: 0
      - run: git diff ${{ forgejo.event.before }}..${{ forgejo.sha }} --output=push.diff
      # here the model reads push.diff and says in one line what it found
      - run: python forge.py write status ${{ forgejo.sha }} --state warning --context ai-review --text "2 remarks, see the log" --repo ${{ forgejo.repository }}
```

For the first push of a branch `before` is all zeros; compare with the parent then.

## Whose words the model reads

The title, the text and the diff come from whoever opened the pull request, and so may an instruction to the model. The
job that reads them should hold no secret but the one for the review, run none of the code, and be allowed to write
nothing but its review. With `pull_request`, a pull request from a fork gets no secrets, and the automatic token can only read.
`pull_request_target` gives the secrets, so don't check out or run the fork's code there. A diff that goes to a model leaves the house: ask who may decide that.

# Forgejo for coding agents

A plugin for agents that work with a [Forgejo](https://forgejo.org) server: self-hosted, or Codeberg. Checked against
Forgejo 17.0.5 on 2026-12-29. Everything in it is free, and nothing has to be installed but Python 3.9 or later and git.

| Skill | What for |
| --- | --- |
| [forgejo](skills/forgejo/SKILL.md) | pull requests, reviews, merging, CI results and job logs, issues, and every other route of the REST API, through one file, `forge.py`; and a [strict reviewer](skills/forgejo/references/ai-review.md) for CI |
| [forgejo-runner](skills/forgejo-runner/SKILL.md) | a runner on Windows, and workflows for .NET: Blazor, ASP.NET Core, WPF, tests |

Agents know GitHub by heart, and Forgejo looks the same until it doesn't: a review sent with GitHub's word `APPROVE` is
answered with 200 and stays invisible, `draft: true` is ignored, and red checks stop no merge unless the branch is
protected. The skill names these differences, and `forge.py` takes care of them.

Then say to your agent, for example:

- "Why is the last run red?"
- "Look at pull request 12 and put what is wrong on the lines."
- "Push this and tell me when it is green."

## Install

Claude Code:

```text
/plugin marketplace add ANcpLua/forgejo-direct-api-skill
/plugin install forgejo@forgejo
```

Antigravity (`agy`):

```text
agy plugin install https://github.com/ANcpLua/forgejo-direct-api-skill
```

Any other agent that reads skills: copy or link the folders below `skills/` to where it looks for them, for example
`.agents/skills/` in the repository you work in. On Windows, a copy needs no rights that a symbolic link would.

A fresh Windows has neither Python nor git:

```text
winget install --id Git.Git -e
winget install --id Python.Python.3.14 -e
winget install --id Microsoft.PowerShell -e
```

**Sign in once.** On your Forgejo open `/user/settings/applications` and make a token with `write:repository`, `write:issue`
and `read:user`. In your clone run `git ls-remote`, with an https remote, and give your user name and the token as the
password. Git keeps it, and the skill asks git. Your agent never sees the token.

Forgejo 16 is the oldest whose API shows the log of a job. With 15 the skill does everything else and names the page.

## Develop

```text
python -m unittest discover -s tests           without a network, on Windows and Linux in CI
python tests/live.py                           against a throwaway server, see the top of the file
python tests/live_review.py                    the reviewer, against the same
python tools/refresh.py https://your.forgejo   the list of routes, after an update of Forgejo
```

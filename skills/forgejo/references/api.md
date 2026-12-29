# The API by task

For calls of your own, with `forge.py read get` and `write send` or anything else. All paths stand below `/api/v1`;
`REPO` is `repos/{owner}/{repo}`. `read find WORD` lists the routes of the server you work with, `read show METHOD PATH`
the fields of one. What is written here was tried on 17.0.5 or read in its source on 2026-12-29.

## Every call

- Sign in with `Authorization: token TOKEN`, `Bearer TOKEN`, or Basic with the token as the password.
- Scopes, for a token that does its job and no more: `read:repository`, `read:issue` and `read:user` to look;
  `write:repository` and `write:issue` to work with pull requests, comments, Actions and hooks; `read:package`,
  `read:organization` and so on when it needs them. A missing scope is a 403 that names it.
- Lists: always send `page` and `limit` together. 30 is the default, 50 the usual maximum (`GET /settings/api`). The
  header `X-Total-Count` holds the number of all. `GET REPO/issues/{index}/comments` has no pages and sends everything,
  so a loop until a short page never ends there; `since` narrows it.
- A repository that was renamed answers with 301. Most clients repeat a POST as a GET then, and nothing gets written.
- Fields the server doesn't know are dropped without a word, and so is a misspelt label name in a filter.
- Send a POST once. When the answer got lost, look before you repeat it.

## Pull requests

```text
GET REPO/pulls                              state, sort, labels (their ids), poster, base, head
POST REPO/pulls                             title, head, base, body
GET REPO/pulls/{index}
PATCH REPO/pulls/{index}
GET REPO/pulls/{index}.{diffType}           diff or patch
GET REPO/pulls/{index}/files
GET REPO/pulls/{index}/commits
POST REPO/pulls/{index}/requested_reviewers
POST REPO/pulls/{index}/update              brings the base branch in
POST REPO/pulls/{index}/merge
```

- `mergeable: false` means a conflict, a draft, or that the server is still looking, which it does for some seconds after
  a push. A merge in that time is a 405 with `Please try again later`.
- The merge body mixes spellings: `Do`, `MergeTitleField`, `MergeMessageField`, but `head_commit_id` and
  `delete_branch_after_merge`. `head_commit_id` wants the whole hash and gives 409 when the branch has moved.
- `merge_when_checks_succeed` answers 201 and merges later, and it forgets `head_commit_id`: planned for one commit, it merged
  the next one as soon as any status of that turned green (tried). Wait and merge yourself.
- 403 with `delete_branch_after_merge` can come after the merge went through. Look at `merged` before you try again.

## Reviews and comments

```text
GET REPO/pulls/{index}/reviews
POST REPO/pulls/{index}/reviews             event, body, commit_id, comments
GET REPO/pulls/{index}/reviews/{id}/comments
DELETE REPO/pulls/{index}/reviews/{id}/comments/{comment}
POST REPO/pulls/{index}/reviews/{id}/dismissals
GET REPO/issues/{index}/comments            of issues and pull requests alike
POST REPO/issues/{index}/comments
PATCH REPO/issues/comments/{id}
```

- `new_position` is the line number in the file as it is now, `old_position` the one before the change, for a line that
  is gone. They are no positions within the diff.
- An approval counts when it is not `dismissed`, not `stale` (it was for an older commit), and, where the branch is
  protected, `official`.
- A review with comments isn't sent as one: after a 500 some of it may lie there as `PENDING`, and the next one takes it
  along. Look at the list and delete it first.
- `DELETE REPO/issues/comments/{id}` answers 204 for a comment on a line and deletes nothing.

## Runs, jobs and logs

```text
GET REPO/actions/runs                       run_number, head_sha, ref, status, workflow_id, event
GET REPO/actions/runs/{run_id}
GET REPO/actions/runs/{run_id}/jobs
GET REPO/actions/jobs/{job_id}              with the steps, which the list of jobs leaves out
GET REPO/actions/jobs/{job_id}/logs         text; step, attempt, q
GET REPO/actions/runs/{run_id}/logs         a zip of all jobs
GET REPO/actions/runs/{run_id}/artifacts
GET REPO/actions/artifacts/{artifact_id}/zip
POST REPO/actions/runs/{run_id}/rerun
POST REPO/actions/jobs/{job_id}/rerun
POST REPO/actions/runs/{run_id}/cancel
POST REPO/actions/workflows/{workflowfilename}/dispatches
```

- Four numbers look alike: the `id` of a run, its `index_in_repo` (page, address, `run_number`), the `id` of a job, and
  its `task_id`, which no route for logs takes. The number behind `/jobs/` in an address is only the place in the run.
- Logs, the jobs of a run and cancel came with 16, a single job with its steps and rerun with 17.
- `event` filters by an inner name: runs from a push to an open pull request are found under `pull_request_sync` and shown
  as `pull_request`. For the runs of a pull request ask with `ref=refs/pull/12/head`. `event` is empty for a run started by
  hand, `trigger_event` never. Several values go as repeated parameters, and `in_progress` is no status here but a 400.
- A job that no runner takes stays `waiting` without a message, and is cancelled after 24 hours. `blocked` waits for another job or, with
  `need_approval`, for a person.
- A push cancels the unfinished runs of the same branch and workflow, and their commit status then says `failure`.
- Cancel answers 204 for a run that is long over too. Rerun answers 400 while it is still running, keeps the number,
  raises `attempt` and deletes the artifacts. A job takes the jobs along that need it. There is no rerun of the failed ones only.
- Dispatch answers 204 and nothing else, unless `return_run_info: true`: then 201 with `id`, `run_number` and `jobs`.
- No run comes at all when no workflow fits the event, the branch or the path, when the message holds `[skip ci]`, when
  the push was made with the automatic token of a job, or when Actions are off (then the list itself is a 404).

## Commit statuses

```text
GET REPO/commits/{ref}/status
POST REPO/statuses/{sha}                    state, context, description, target_url
```

- `state` of the first route is made from the statuses of the page you asked for. Fetch all pages and judge yourself.
- One status calls it `status`, the combined answer and what you send call it `state`.
- The states are `pending`, `success`, `error`, `failure`, `warning` and `skipped`. Any other word is taken as well, and
  helps nobody. Without a single status the answer is 200 with an empty `state`.
- A tag and a branch on the same commit write to the same context, `ci / test (push)`, and the later one hides the other. The
  list of runs has both.
- Runs that were started by hand write no status, so wait for those by their run.

## Secrets, variables, runners, packages

```text
GET REPO/actions/secrets                    names only
PUT REPO/actions/secrets/{secretname}       data
GET REPO/actions/variables                  with their values
POST REPO/actions/variables/{variablename}  value
POST REPO/actions/runners                   name; answers with uuid and token, once; for the owner only
GET /packages/{owner}
GET REPO/releases
POST REPO/releases/{id}/assets
POST REPO/hooks
```

- The same families exist for `/orgs/{org}`, `/user` and `/admin`.
- `GET REPO/actions/runners/registration-token` shows a credential, though it is a GET. It belongs to the old way of
  registering.
- A branch protection (`POST REPO/branch_protections`) is what makes the server itself refuse red checks:
  `enable_status_check` with `status_check_contexts`, whose names look like `ci / test (pull_request)`. `enable_push` is
  off unless you send it, and then nobody can push to that branch directly.

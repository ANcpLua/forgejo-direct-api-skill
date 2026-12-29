# The server itself

For whoever runs the Forgejo, not for whoever works with it. Look here when a page shows an error that no API call
explains, or before an update. Written on 2026-12-29 from the documentation of 17.0 (https://forgejo.org/docs/v17.0/admin/),
which has the whole of it; none of it was tried here except the first three lines below.

- Which version: `forge.py read whoami`, no rights needed.
- The official programs and images are for Linux. `forgejo` commands want the user that Forgejo runs as, and both paths:
  `sudo -u git forgejo -w /var/lib/forgejo -c /etc/forgejo/app.ini admin user list`. In a container:
  `docker exec -u git NAME forgejo ...`.
- A user, a token: `forgejo admin user create`, `forgejo admin user generate-access-token --scopes ... --raw`.

## How long a version is looked after

A new one comes every three months. The one before it gets fixes for two more weeks, and only the first of each year
(LTS) gets them for longer, one year and three months. The schedule of
2026-12-29 (https://forgejo.org/docs/v17.0/admin/release-schedule/): 15.0 (LTS) until 2027-07-15, 17.0 until 2027-01-28,
18.0 from 2027-01-14, 19.0 (LTS) from 2027-04-15.

## Before and after an update

1. Read the release notes of every major version in between: only the first number brings breaking changes.
2. Empty the queues: `forgejo manager flush-queues`. What lies in them may not be readable for the next version.
3. Make a full backup of the database, the repositories and `app.ini`, and know how to bring it back. There is no way
   down again: an older Forgejo refuses a database that a newer one has touched.
4. Replace the program or the image. It changes the database by itself at the first start.
5. `forgejo doctor check --all --log-file /tmp/doctor.log`, then go through what people do every day: sign in, push,
   open a pull request, let a workflow run. Restoring is easy on the same day and hard a week later.

From Gitea the way goes through Forgejo 10, and only up to Gitea 1.22.

The upgrade guide also has clean-up commands that delete folders inside every repository with `find ... -exec rm -rf`.
They are optional and save space. Leave them to the person who has the backup, and look for hooks of their own first.

## Logs

By default they go to the console, so `journalctl -u forgejo` or `docker logs NAME` has them. For files, in `app.ini`:

```ini
[log]
MODE = console, file
LEVEL = Info
```

They lie in `log/` below the work path as `forgejo.log`, are renewed each day and kept for seven. `LEVEL = Debug` for as
long as you look for something. The lines about SQL also need `LOG_SQL = true` in `[database]`, and may show data.

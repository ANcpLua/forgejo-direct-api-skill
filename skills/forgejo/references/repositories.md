# Packages, releases, moving and mirroring

Tried on 17.0.5 with .NET SDK 10 on 2026-12-29 where it says so, else from https://forgejo.org/docs/v17.0/user/.

## NuGet packages of your own

Every user and every organization has a feed: `https://HOST/api/packages/OWNER/nuget/index.json`. Note the address: it is
not below `/api/v1`. A `nuget.config` beside the solution, without a secret in it (tried):

```xml
<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <packageSources>
    <clear />
    <add key="nuget.org" value="https://api.nuget.org/v3/index.json" />
    <add key="forgejo" value="https://HOST/api/packages/OWNER/nuget/index.json" />
  </packageSources>
  <packageSourceCredentials>
    <forgejo>
      <add key="Username" value="%FORGEJO_USER%" />
      <add key="ClearTextPassword" value="%FORGEJO_TOKEN%" />
    </forgejo>
  </packageSourceCredentials>
  <packageSourceMapping>
    <packageSource key="nuget.org"><package pattern="*" /></packageSource>
    <packageSource key="forgejo"><package pattern="Shop.*" /></packageSource>
  </packageSourceMapping>
</configuration>
```

```text
dotnet pack -c Release -o out
dotnet nuget push out/Shop.Prices.1.0.0.nupkg --source forgejo --api-key TOKEN --skip-duplicate
```

- The token needs `write:package` to push and `read:package` to restore. In a workflow it comes from a secret.
- The mapping sends `Shop.*` to your own feed alone, so nobody can slip in a package of that name on nuget.org.
- **Who may see a package follows its owner and not a repository.** The package of a user whose profile is public can be
  fetched by anyone who reaches the server, without signing in, even when all their repositories are private (tried). For
  something internal take an organization that is `private` or `limited`.
- A version can't be pushed twice: 409. With `--skip-duplicate` that is no error.
- A server without https gives `NU1302` until its source has `allowInsecureConnections="true"` (tried).
- `GET /packages/{owner}` lists them, `DELETE /packages/{owner}/{type}/{name}/{version}` takes one away. Rules that clean up old
  versions are in the settings of the owner.

The other kinds, npm, PyPI, containers and more, work alike: https://forgejo.org/docs/v17.0/user/packages/.

## Releases

```text
python scripts/forge.py write release v1.2.0 --title "1.2.0" --file notes.md --target main --asset out/app.zip
```

Makes the tag too when it isn't there yet. `--draft` shows it to you first, `--prerelease` keeps it from being the latest.

## Bringing a repository in

`write send POST repos/migrate --file move.json`. For GitHub, GitLab, Gitea and Forgejo it brings more than the code (tried
with a public repository from GitHub):

```json
{
  "service": "github",
  "clone_addr": "https://github.com/OWNER/NAME",
  "repo_name": "NAME",
  "private": true,
  "issues": true, "labels": true, "milestones": true, "pull_requests": true, "releases": true, "wiki": true
}
```

- A private source needs `auth_token`. Write the file, send it, delete it, and take the token back at the source.
- `private` is yours to say: left out, the new repository is as visible as the server's default makes it.
- From a server without https it is refused, and so are addresses inside the house, unless the admin allows them in
  `[migrations]` of `app.ini`.
- `service: git` takes any other address and brings the code alone. For a copy of a repository you have a clone of,
  `git push --mirror` to a new empty one does the same.

## Mirrors

- **Pull**: the same call with `"mirror": true` and `"mirror_interval": "8h0m0s"`. The copy can't be written to, and Actions are off in
  it (tried). Only a new repository can become one.
- **Push**: `write send POST REPO/push_mirrors --file mirror.json` with `remote_address`, `remote_username`,
  `remote_password`, `interval`, `sync_on_commit`, and `branch_filter` such as `main, release/*`. It pushes with force and
  overwrites what the other side has. The call answers well even for an address that doesn't exist: look at `last_error` in
  `GET REPO/push_mirrors` afterwards.
- A mirror to a server outside is a publication. Ask before you set one up.

## Searching code

There is no route for it. In the clone, `git grep -n WORD origin/main` is quicker anyway. Across many repositories the web page
does it, `HOST/explore/code`, when the admin has switched the index on, and then for default branches only.

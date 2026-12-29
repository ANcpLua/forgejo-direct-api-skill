# The wiki

Tried on 17.0.5 on 2026-12-29. The wiki of a repository is a second git repository beside it, `NAME.wiki.git`, with one
Markdown file for each page. It is one place for what people read, how things hang together and what changed, and no
duty: where a team reads something else, use that.

```text
python scripts/forge.py read wiki                                  the pages
python scripts/forge.py read wiki Home                             the text of one
python scripts/forge.py write wiki Changelog --file CHANGELOG.md   new, renewed, or left alone when nothing changed
```

- `Home` is the first page, `_Sidebar` stands beside every page and `_Footer` below it.
- Before the first page there is no wiki: its routes answer 404 and its git repository doesn't exist. The first
  `write wiki` makes it.
- For many pages at once clone `https://HOST/OWNER/NAME.wiki.git`, change and push. Files in folders work as pages too, but the
  API doesn't list them. A name with umlauts is escaped in the file, `%C3%84nderungen.md`, so let forge.py make those.
- Pages link to each other with `[[Home]]`. A relative link into the code, `docs/a.md`, leads nowhere from there. Write the
  whole address. `#12`, a commit hash and `@name` become links by themselves, a tag doesn't.
- Whoever may read the repository may read its wiki. Nothing goes in that the code shouldn't hold either.

## Text that stays true

What is written twice drifts apart. Keep the text in the repository, where it changes with the code, and copy it to the wiki
after the push:

```text
git push
python scripts/forge.py read wait
python scripts/forge.py write wiki Changelog --file CHANGELOG.md
python scripts/forge.py write wiki Home --file docs/home.md
```

A changelog that people read stays short: the newest entry on top, and the oldest leaves when there are more than ten. The
older ones are still in the history of the file and in the releases.

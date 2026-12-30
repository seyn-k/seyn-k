# How this profile updates itself

| Workflow | What it refreshes | Schedule (UTC) |
|---|---|---|
| `update-profile.yml` | Followers, repository count, latest commits, public activity | every 6 hours |
| `monthly-activity.yml` | Current month chart and table, six-month trend | daily at 18:35 (00:05 India) and on the 1st |
| `repository-sync.yml` | Recent and new repositories, featured projects, SAP list | every 8 hours |
| `refresh-stats.yml` | Statistics, streaks, languages, milestones, contribution graph | twice a day |

All four also run when you push `README.md`, `profile.json` or `scripts/` to `main`, and from
**Actions > (workflow) > Run workflow**.

Pushing code to another repository does not start these workflows. The next scheduled run
picks it up, so expect a delay of a few hours. No personal access token is needed.

## What you can change

- `profile.json`: `exclude` hides repositories, `pinned` keeps them first in Featured projects,
  `no_live` drops the Live link, `descriptions` overrides the GitHub description.
  `count_only_languages` limits which languages are counted for a repository that has installed
  libraries committed in it (`selenium_method`, `aiot-smart-home`).
  A new repository needs a description (on GitHub or here) to be featured.
- `README.md`: edit anything **outside** `<!--name:start-->` and `<!--name:end-->` markers.
  About me, Tech stack and Currently learning are hand written.

## If something goes wrong

- Open the failed run under **Actions** and read the log. A failed run leaves the old content in place.
- `Permission denied` on push: check **Settings > Actions > General** allows the workflow to write,
  and that no branch rule blocks `github-actions[bot]` on `main`.
- GitHub can disable schedules in a public repository after 60 days without activity.
  Re-enable them from the Actions tab.
- Cards are files in this repository, so they keep working if a third party is down. Only the
  technology badges (shields.io) and the view counter (komarev.com) come from outside.

## Test locally

    GITHUB_TOKEN=<token> python3 scripts/update_profile.py --only all

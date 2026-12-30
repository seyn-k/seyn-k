#!/usr/bin/env python3
"""Draws every SVG card and refreshes the live README sections. Standard library only.

  GITHUB_TOKEN=... python scripts/update_profile.py --only stats   # live data
  python scripts/update_profile.py --data sample.json             # offline (tests)

Sections: profile, activity, repos, stats, all (default). Everything is fetched and
rendered in memory first, so a failed request leaves the current files untouched.
"""
import argparse
import datetime as dt
import json
import logging
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request
from html import escape
from zoneinfo import ZoneInfo

USER = "seyn-k"
ROOT = pathlib.Path(__file__).resolve().parent.parent
TZ = ZoneInfo("Asia/Kolkata")
# Warm editorial palette: one set for GitHub's light theme, one for dark. Backgrounds stay transparent.
THEMES = {
    "light": {"ink": "#2b2a27", "muted": "#77736a", "rule": "#e6e1d6", "accent": "#c2674a"},
    "dark": {"ink": "#f1eee6", "muted": "#a39e93", "rule": "#37342f", "accent": "#d9825f"},
}
HIDDEN_LANGS = {"Jupyter Notebook"}  # notebook output would swamp the byte counts
SERIF = "font-family:'Iowan Old Style','Palatino Linotype',Palatino,Georgia,serif"
SANS = "font-family:-apple-system,'Segoe UI',Helvetica,Arial,sans-serif"

QUERY = """
query($user:String!,$from:DateTime!,$to:DateTime!){ user(login:$user){
  followers{ totalCount }
  publicRepos: repositories(ownerAffiliations:OWNER,privacy:PUBLIC){ totalCount }
  year: contributionsCollection{ contributionCalendar{ totalContributions weeks{ contributionDays{ date contributionCount } } } }
  month: contributionsCollection(from:$from,to:$to){
    contributionCalendar{ totalContributions }
    commitContributionsByRepository(maxRepositories:25){ repository{ name url isPrivate } contributions{ totalCount } } }
  repositories(first:100,ownerAffiliations:OWNER,privacy:PUBLIC,orderBy:{field:PUSHED_AT,direction:DESC}){
    nodes{ name url description homepageUrl isFork isArchived createdAt pushedAt stargazerCount
      primaryLanguage{ name }
      defaultBranchRef{ target{ ... on Commit{ history(first:5){ nodes{ messageHeadline committedDate url author{ user{ login } } } } } } }
      languages(first:15){ edges{ size node{ name color } } } } } } }
"""

log = logging.getLogger("profile")


def request(url, payload=None, attempts=4):
    """GET or POST JSON, retrying rate limits and server errors with backoff."""
    headers = {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "User-Agent": USER,
               "Accept": "application/vnd.github+json"}
    body = json.dumps(payload).encode() if payload else None
    for attempt in range(1, attempts + 1):
        wait = 5 * 2 ** (attempt - 1)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, body, headers), timeout=60) as resp:
                log.info("fetched %s (rate limit left: %s)", url, resp.headers.get("x-ratelimit-remaining"))
                result = json.load(resp)
            errors = result.get("errors") if isinstance(result, dict) else None
            if not errors:
                return result
            problem = f"GraphQL errors: {errors}"
        except urllib.error.HTTPError as err:
            if err.code not in (403, 429, 500, 502, 503, 504):
                raise
            problem = f"HTTP {err.code}"
            if err.headers.get("retry-after"):
                wait = int(err.headers["retry-after"])
            elif err.headers.get("x-ratelimit-remaining") == "0":
                wait = int(err.headers["x-ratelimit-reset"]) - int(time.time()) + 5
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as err:
            problem = str(err)
        if attempt == attempts or wait > 600:
            raise RuntimeError(f"giving up on {url}: {problem}")
        log.warning("%s; retry %d in %ds", problem, attempt, wait)
        time.sleep(max(wait, 1))


def fetch(now):
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    variables = {"user": USER, "from": start.isoformat(), "to": now.isoformat()}
    data = request("https://api.github.com/graphql", {"query": QUERY, "variables": variables})["data"]["user"]
    return data


def svg(w, h, body, label, css=""):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{escape(label)}">'
            f'<title>{escape(label)}</title><style>text{{{SANS}}}.serif{{{SERIF}}}'
            '.fade{animation:fade 1.4s ease-out both}@keyframes fade{from{opacity:0}}'
            f'{css}@media (prefers-reduced-motion:reduce){{*{{animation:none!important}}}}</style>{body}</svg>\n')


def text(x, y, s, size, fill, extra=""):
    return f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" {extra}>{escape(str(s))}</text>'


def streaks(days, today):
    longest = run = 0
    for _, n in days:
        run = run + 1 if n else 0
        longest = max(longest, run)
    past = [(d, n) for d, n in days if d <= today]
    if past and past[-1] == (today, 0):  # today is not over yet
        past.pop()
    current = 0
    for _, n in reversed(past):
        if not n:
            break
        current += 1
    return current, longest


def languages(repos):
    total = {}
    for repo in repos:
        if repo["isFork"]:
            continue
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            if name not in HIDDEN_LANGS:
                size, _ = total.get(name, (0, None))
                total[name] = (size + edge["size"], edge["node"]["color"] or MUTED)
    return sorted(total.items(), key=lambda kv: -kv[1][0])


def month_svg(c, days, key, label, total):
    mine = [(d, n) for d, n in days if d[:7] == key]
    year, month = map(int, key.split("-"))
    length = (dt.date(year + month // 12, month % 12 + 1, 1) - dt.date(year, month, 1)).days
    counts = {int(d[8:]): n for d, n in mine}
    peak = max(counts.values(), default=0) or 1
    step = 720 / length
    body = [text(0, 18, label, 17, c["ink"], 'class="serif"'),
            text(720, 18, f"{total} contribution{'s' if total != 1 else ''}", 13, c["muted"], 'text-anchor="end"'),
            f'<line x1="0" x2="720" y1="92.5" y2="92.5" stroke="{c["rule"]}"/>']
    for day in range(1, length + 1):
        x, n = (day - .5) * step, counts.get(day, 0)
        if n:
            h = 6 + 46 * n / peak
            body.append(f'<line class="fade" style="animation-delay:{day*.025:.2f}s" x1="{x:.1f}" x2="{x:.1f}" y1="{92-h:.1f}" y2="92" stroke="{c["accent"]}" stroke-width="5" stroke-linecap="round"/>')
        else:
            body.append(f'<circle cx="{x:.1f}" cy="92.5" r="1.5" fill="{c["muted"]}" opacity=".6"/>')
    for day in (1, 8, 15, 22, length):
        body.append(text(f"{(day - .5) * step:.1f}", 112, day, 11, c["muted"], 'text-anchor="middle"'))
    return svg(720, 120, "".join(body), f"{label}: {total} contributions")


def year_svg(c, weeks, summary):
    peak = max((d["contributionCount"] for w in weeks for d in w["contributionDays"]), default=0) or 1
    body, last_month, last_x = [], None, -99
    for i, week in enumerate(weeks[-53:]):
        x = 2 + i * 13.55
        first = dt.date.fromisoformat(week["contributionDays"][0]["date"])
        if first.month != last_month:
            if last_month is not None and x - last_x > 34:
                body.append(text(f"{x:.1f}", 12, f"{first:%b}", 11, c["muted"]))
                last_x = x
            last_month = first.month
        for day in week["contributionDays"]:
            row = (dt.date.fromisoformat(day["date"]).weekday() + 1) % 7
            n = day["contributionCount"]
            cx, cy = x + 5, 28 + row * 13.5
            if n:
                opacity = .4 + .6 * (n / peak) ** .5
                body.append(f'<circle class="fade" style="animation-delay:{i*.02:.2f}s" cx="{cx:.1f}" cy="{cy}" r="4.5" fill="{c["accent"]}" opacity="{opacity:.2f}"/>')
            else:
                body.append(f'<circle cx="{cx:.1f}" cy="{cy}" r="2" fill="{c["rule"]}"/>')
    body.append(text(0, 138, summary, 13, c["muted"]))
    return svg(720, 146, "".join(body), "Contributions over the last year. " + summary)


def languages_svg(c, langs):
    top = langs[:5]
    whole = sum(v[0] for _, v in langs) or 1
    shares = [(name, size / whole) for name, (size, _) in top]
    if len(langs) > len(top):
        shares.append(("Other", 1 - sum(p for _, p in shares)))
    body, x = [], 0.0
    for i, (name, part) in enumerate(shares):
        width = 720 * part
        body.append(f'<rect class="fade" x="{x:.1f}" y="0" width="{max(width - 2, 1):.1f}" height="6" rx="3" fill="{c["accent"]}" opacity="{1 - i * .16:.2f}"/>')
        x += width
    for i, (name, part) in enumerate(shares):
        lx = (i % 3) * 250
        ly = 30 + (i // 3) * 22
        body.append(f'<circle cx="{lx+4}" cy="{ly-4}" r="4" fill="{c["accent"]}" opacity="{1 - i * .16:.2f}"/>'
                    f'<text x="{lx+16}" y="{ly}" font-size="13" fill="{c["ink"]}">{escape(name)}<tspan dx="8" fill="{c["muted"]}">{100*part:.1f}%</tspan></text>')
    return svg(720, 60, "".join(body), "Languages in public code: " + ", ".join(f"{n} {100*p:.0f}%" for n, p in shares))


def themed(name, draw, *args):
    return {f"{name}-{theme}.svg": draw(colours, *args) for theme, colours in THEMES.items()}


def replace_block(readme, tag, content):
    pattern = re.compile(f"(<!--{tag}:start-->).*?(<!--{tag}:end-->)", re.S)
    if not pattern.search(readme):
        sys.exit(f"README.md is missing the {tag} markers")
    return pattern.sub(lambda m: f"{m[1]}\n{content}\n{m[2]}", readme)


def md(s):
    return escape(s or "", quote=False).replace("|", "\\|").replace("`", "'").replace("\n", " ")


def local(stamp):
    return dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(TZ)


def listed(repos, config):
    """Own repositories worth showing: not forks, not archived, not excluded."""
    hidden = {USER, *config["exclude"]}
    return [r for r in repos if not r["isFork"] and not r["isArchived"] and r["name"] not in hidden]


def about(repo, config):
    return md(config["descriptions"].get(repo["name"]) or repo["description"])


def profile_section(data, config, now):
    commits = []
    for r in data["repositories"]["nodes"]:
        target = (r["defaultBranchRef"] or {}).get("target") or {}
        if r["isFork"] or r["name"] in {USER, *config["exclude"]}:
            continue
        for c in target.get("history", {}).get("nodes", []):
            user = (c["author"] or {}).get("user") or {}
            if (user.get("login") or "").lower() == USER.lower():
                commits.append((local(c["committedDate"]), r["name"], c))
    commits.sort(key=lambda item: item[0], reverse=True)
    lines, day = [], None
    for when, name, c in commits[:5]:
        if when.date() != day:
            if day:
                lines.append("")
            day = when.date()
            lines += [f"<sub>{when.day} {when:%B %Y}</sub>", ""]
        else:
            lines.append(">")
        lines.append(f"> [{md_link(c['messageHeadline'])}]({c['url']}) <sub>{md(name)}</sub>")
    counts = (f"<sub>{data['publicRepos']['totalCount']} public repositories · "
              f"{data['followers']['totalCount']} followers</sub>")
    return {}, {"commits": "\n".join(lines) or "_No recent public commits._", "counts": counts}


def calendar_days(data):
    weeks = data["year"]["contributionCalendar"]["weeks"]
    return sorted((d["date"], d["contributionCount"]) for w in weeks for d in w["contributionDays"])


def picture(name, alt):
    return (f'<picture><source media="(prefers-color-scheme: dark)" srcset="assets/{name}-dark.svg">'
            f'<img src="assets/{name}-light.svg" width="100%" alt="{alt}"></picture>')


def activity_section(data, config, now):
    month = data["month"]
    ranked = sorted((c for c in month["commitContributionsByRepository"]
                     if not c["repository"]["isPrivate"] and c["repository"]["name"] not in {USER, *config["exclude"]}),
                    key=lambda c: -c["contributions"]["totalCount"])[:4]
    if ranked:
        line = "Most of it went into " + " · ".join(
            f"[{md(c['repository']['name'])}]({c['repository']['url']}) <sub>{c['contributions']['totalCount']}</sub>" for c in ranked)
    else:
        line = f"A fresh page: no public commits yet in {now:%B}."
    svgs = themed("month", month_svg, calendar_days(data), f"{now:%Y-%m}", f"{now:%B %Y}",
                  month["contributionCalendar"]["totalContributions"])
    return svgs, {"month": line}


def repos_section(data, config, now):
    repos = listed(data["repositories"]["nodes"], config)
    # Pinned first, then the most recently pushed repositories that have a description.
    pinned = [r for name in config["pinned"] for r in repos if r["name"] == name]
    featured = (pinned + [r for r in repos if r not in pinned and about(r, config)])[:4]
    blocks = []
    for r in featured:
        langs = sorted(r["languages"]["edges"], key=lambda e: -e["size"])[:2]
        meta = [e["node"]["name"] for e in langs if e["node"]["name"] not in HIDDEN_LANGS]
        live = r["homepageUrl"] or (f"https://{USER}.github.io/{r['name']}/" if r["name"] in config["pages"] else "")
        if live.startswith("https://") and r["name"] not in config["no_live"]:
            meta.append(f'<a href="{escape(live)}">visit&nbsp;↗</a>')
        title = md(config["titles"].get(r["name"], r["name"]))
        blocks.append(f"### [{title}]({r['url']})\n\n{about(r, config)}<br>\n<sub>{' · '.join(meta)}</sub>")

    sap = [r for r in repos if (r["primaryLanguage"] or {}).get("name", "").startswith("ABAP")]
    others = [r for r in repos if r not in featured and r not in sap][:5]
    also = " · ".join(f"[{md(config['titles'].get(r['name'], r['name']))}]({r['url']})" for r in others)
    tail = [f"**Also lately** &nbsp; {also}"] if also else []
    if sap:
        tail.append("**SAP ABAP practice** &nbsp; " + " · ".join(
            f"[{md(r['name'])}]({r['url']})" for r in sap))
    return {}, {"featured": "\n\n".join(blocks), "recent": "\n\n".join(tail)}


def stats_section(data, config, now):
    calendar = data["year"]["contributionCalendar"]
    days = calendar_days(data)
    own = [r for r in data["repositories"]["nodes"] if not r["isFork"]]
    current, longest = streaks(days, now.date().isoformat())
    active = sum(1 for _, n in days if n)
    summary = (f"{calendar['totalContributions']} contributions in the past year · {active} active days · "
               f"longest streak {longest} day{'s' if longest != 1 else ''} · current {current}")
    return {**themed("year", year_svg, calendar["weeks"], summary),
            **themed("languages", languages_svg, languages(own))}, {}


SECTIONS = {"profile": profile_section, "activity": activity_section, "repos": repos_section, "stats": stats_section}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", choices=[*SECTIONS, "all"], default="all")
    parser.add_argument("--data", help="render from a saved JSON file instead of the API")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    wanted = list(SECTIONS) if args.only == "all" else [args.only]
    config = json.loads((ROOT / "profile.json").read_text())
    if args.data:
        data = json.loads(pathlib.Path(args.data).read_text())
        now = dt.datetime.fromisoformat(data["now"])
    else:
        now = dt.datetime.now(TZ)
        data = fetch(now)

    # Which repositories have a GitHub Pages site is only exposed by the REST API.
    if not args.data and "repos" in wanted:
        rest = request(f"https://api.github.com/users/{USER}/repos?per_page=100&sort=pushed")
        config["pages"] = [r["name"] for r in rest if r.get("has_pages")]
    else:
        config["pages"] = data.get("pages", [])

    # Repositories with committed libraries: count only the listed languages.
    for repo in data["repositories"]["nodes"]:
        keep = config.get("count_only_languages", {}).get(repo["name"])
        if keep is not None:
            repo["languages"]["edges"] = [e for e in repo["languages"]["edges"] if e["node"]["name"] in keep]

    readme_path = ROOT / "README.md"
    readme = readme_path.read_text()
    files = {}
    for name in wanted:
        svgs, blocks = SECTIONS[name](data, config, now)
        files.update({ROOT / "assets" / k: v for k, v in svgs.items()})
        for tag, content in blocks.items():
            readme = replace_block(readme, tag, content)
    files[readme_path] = readme

    for path, content in files.items():
        if not path.exists() or path.read_text() != content:
            path.write_text(content)
            log.info("updated %s", path.relative_to(ROOT))


def md_link(s):
    return md(s).replace("[", "\\[").replace("]", "\\]")[:90]


if __name__ == "__main__":
    try:
        main()
    except Exception:
        logging.exception("update failed; existing files were left as they were")
        sys.exit(1)

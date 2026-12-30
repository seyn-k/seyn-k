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
import urllib.parse
import urllib.request
from html import escape
from zoneinfo import ZoneInfo

USER = "seyn-k"
ROOT = pathlib.Path(__file__).resolve().parent.parent
TZ = ZoneInfo("Asia/Kolkata")
BG, BORDER, PINK, VIOLET, TEXT, MUTED = "#0d0b14", "#2a2140", "#ff2e93", "#8b5cf6", "#ece9f5", "#9a93ad"
LEVELS = ["#1b1628", "#4a1942", "#86205f", "#c4267a", "#ff2e93"]
HIDDEN_LANGS = {"Jupyter Notebook"}  # notebook output would swamp the byte counts
FONT = "font-family:'Segoe UI',Ubuntu,Helvetica,Arial,sans-serif"
MONO = "font-family:'SFMono-Regular',Consolas,'Liberation Mono',Menlo,monospace"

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


def fetch(now, need_events):
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    variables = {"user": USER, "from": start.isoformat(), "to": now.isoformat()}
    data = request("https://api.github.com/graphql", {"query": QUERY, "variables": variables})["data"]["user"]
    data["events"] = None
    if need_events:
        try:  # nice to have: the old section is kept if this fails
            data["events"] = request(f"https://api.github.com/users/{urllib.parse.quote(USER)}/events/public?per_page=100")
        except Exception as err:
            log.warning("events unavailable, keeping the previous section: %s", err)
    return data


def svg(w, h, body, label, css=""):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{escape(label)}">'
            f'<title>{escape(label)}</title><style>text{{{FONT}}}{css}'
            '@media (prefers-reduced-motion:reduce){*{animation:none!important}}</style>'
            f'<defs><linearGradient id="g" x1="0" x2="1"><stop offset="0" stop-color="{PINK}"/><stop offset="1" stop-color="{VIOLET}"/></linearGradient></defs>'
            f'{body}</svg>\n')


def card(w, h, title, body, css=""):
    return svg(w, h, f'<rect x=".5" y=".5" width="{w-1}" height="{h-1}" rx="12" fill="{BG}" stroke="{BORDER}"/>'
                     f'<rect x="20" y="20" width="4" height="16" rx="2" fill="url(#g)"/>'
                     f'<text x="34" y="33" font-size="15" font-weight="600" fill="{TEXT}">{escape(title)}</text>{body}', title, css)


def text(x, y, s, size=13, fill=MUTED, extra=""):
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


def tiles(items, w=420):
    out = []
    for i, (value, label) in enumerate(items):
        x, y = 20 + (i % 2) * 194, 54 + (i // 2) * 66
        out.append(f'<rect x="{x}" y="{y}" width="186" height="58" rx="8" fill="#151122"/>'
                   + text(x + 14, y + 28, value, 22, PINK, 'font-weight="700"') + text(x + 14, y + 47, label, 11))
    return "".join(out)


def language_card(langs):
    top = langs[:6]
    whole = sum(v[0] for _, v in langs) or 1
    body, x = ['<clipPath id="c"><rect x="20" y="54" width="380" height="10" rx="5"/></clipPath><g clip-path="url(#c)"><rect x="20" y="54" width="380" height="10" fill="#1b1628"/>'], 20.0
    for _, (size, color) in top:
        width = 380 * size / whole
        body.append(f'<rect x="{x:.1f}" y="54" width="{width:.1f}" height="10" fill="{color}"/>')
        x += width
    body.append("</g>")
    for i, (name, (size, color)) in enumerate(top):
        cx, cy = 26 + (i % 2) * 194, 94 + (i // 2) * 32
        body.append(f'<circle cx="{cx}" cy="{cy-4}" r="5" fill="{color}"/>' + text(cx + 12, cy, name, 12, TEXT)
                    + text(cx + 166, cy, f"{100*size/whole:.1f}%", 12, MUTED, 'text-anchor="end"'))
    return card(420, 188, "Most used languages", "".join(body))


def graph_card(weeks, total):
    peak = max((d["contributionCount"] for w in weeks for d in w["contributionDays"]), default=0) or 1
    body, last_month, last_x = [], None, -99
    for i, week in enumerate(weeks[-53:]):
        x = 40 + i * 15
        first = dt.date.fromisoformat(week["contributionDays"][0]["date"])
        if first.month != last_month:
            if x - last_x > 36 and last_month is not None:
                body.append(text(x, 60, first.strftime("%b"), 11))
                last_x = x
            last_month = first.month
        for day in week["contributionDays"]:
            row = (dt.date.fromisoformat(day["date"]).weekday() + 1) % 7
            n = day["contributionCount"]
            level = 0 if not n else min(4, 1 + int(3 * (n / peak) ** .5))
            anim = f' class="on" style="animation-delay:{i*.06:.2f}s"' if n else ""
            body.append(f'<rect x="{x}" y="{70+row*15}" width="11" height="11" rx="2.5" fill="{LEVELS[level]}"{anim}/>')
    body.append(text(850 - 24, 33, f"{total} contributions in the last year", 12, MUTED, 'text-anchor="end"'))
    css = ".on{animation:pulse 5s ease-in-out infinite}@keyframes pulse{0%,12%,100%{opacity:1}6%{opacity:.35}}"
    return card(850, 192, "Contribution graph", "".join(body), css)


def month_card(days, month_name, total):
    mine = [(d, n) for d, n in days if d[:7] == month_name[0]]
    peak = max((n for _, n in mine), default=0) or 1
    step = 800 / max(len(mine), 1)
    body = []
    for i, (date, n) in enumerate(mine):
        x, h = 26 + i * step, max(3, 90 * n / peak)
        fill = "url(#g)" if n else LEVELS[0]
        body.append(f'<rect class="bar" style="animation-delay:{i*.03:.2f}s" x="{x:.1f}" y="{160-h:.1f}" width="{step-6:.1f}" height="{h:.1f}" rx="3" fill="{fill}"/>')
        if n:
            body.append(text(f"{x+(step-6)/2:.1f}", f"{154-h:.1f}", n, 10, TEXT, 'text-anchor="middle"'))
        body.append(text(f"{x+(step-6)/2:.1f}", 176, int(date[8:]), 10, MUTED, 'text-anchor="middle"'))
    body.append(text(826, 33, f"{total} contributions", 12, MUTED, 'text-anchor="end"'))
    css = ".bar{transform-box:fill-box;transform-origin:bottom;animation:grow .7s ease-out both}@keyframes grow{from{transform:scaleY(0)}}"
    return card(850, 192, f"{month_name[1]}, day by day", "".join(body), css)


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
    rows = [f"- [{md_link(c['messageHeadline'])}]({c['url']}) in **{name}** <sub>{when:%d %b}</sub>"
            for when, name, c in commits[:6]]
    blocks = {
        "counts": f"<b>{data['followers']['totalCount']}</b> followers · <b>{data['publicRepos']['totalCount']}</b> public repositories",
        "commits": "\n".join(rows) or "_No recent public commits._",
    }
    if data["events"] is not None:
        blocks["events"] = events_list(data["events"], config)
    return {}, blocks


def events_list(events, config):
    seen, rows = set(), []
    for e in sorted(events, key=lambda e: e["created_at"], reverse=True):
        name = e["repo"]["name"].split("/", 1)[1]
        kind, payload = e["type"], e.get("payload") or {}
        if name in {USER, *config["exclude"]}:
            continue
        verb = {"PushEvent": "Pushed code to", "PublicEvent": "Made public:", "ReleaseEvent": "Published a release of",
                "ForkEvent": "Forked", "WatchEvent": "Starred", "PullRequestEvent": "Worked on a pull request in",
                "IssuesEvent": "Worked on an issue in"}.get(kind)
        if kind == "CreateEvent" and payload.get("ref_type") in ("repository", "branch"):
            verb = "Created a repository or branch in"
        when = local(e["created_at"])
        key = (verb, e["repo"]["name"], when.date())
        if verb and key not in seen:
            seen.add(key)
            rows.append(f"- {verb} [{md(e['repo']['name'])}](https://github.com/{e['repo']['name']}) <sub>{when:%d %b}</sub>")
    return "\n".join(rows[:6]) or "_No recent public activity._"


def calendar_days(data):
    weeks = data["year"]["contributionCalendar"]["weeks"]
    return sorted((d["date"], d["contributionCount"]) for w in weeks for d in w["contributionDays"])


def activity_section(data, config, now):
    days = calendar_days(data)
    month = data["month"]
    month_total = month["contributionCalendar"]["totalContributions"]
    label = now.strftime("%B %Y")
    ranked = sorted((c for c in month["commitContributionsByRepository"]
                     if not c["repository"]["isPrivate"] and c["repository"]["name"] not in {USER, *config["exclude"]}),
                    key=lambda c: -c["contributions"]["totalCount"])[:6]
    if ranked:
        rows = [f"**{label}: where the commits went**", "", "| Repository | Commits |", "|:--|--:|"]
        rows += [f"| [{md(c['repository']['name'])}]({c['repository']['url']}) | {c['contributions']['totalCount']} |" for c in ranked]
    else:
        rows = [f"_No public commits yet in {label}. New ones will appear here._"]

    totals = {}
    for date, n in days:
        totals[date[:7]] = totals.get(date[:7], 0) + n
    year, mon = now.year, now.month
    recent = []
    for _ in range(6):
        recent.append(f"{year}-{mon:02d}")
        year, mon = (year, mon - 1) if mon > 1 else (year - 1, 12)
    peak = max((totals.get(k, 0) for k in recent), default=0) or 1
    rows += ["", "**Six-month trend**", "", "| Month | Contributions | |", "|:--|--:|:--|"]
    for key in reversed(recent):
        n = totals.get(key, 0)
        bar = "▇" * max(1 if n else 0, round(20 * n / peak))
        rows.append(f"| {dt.date.fromisoformat(key + '-01'):%b %Y} | {n} | {bar} |")
    svgs = {"month.svg": month_card(days, (now.strftime("%Y-%m"), label), month_total)}
    return svgs, {"month": "\n".join(rows)}


def repos_section(data, config, now):
    repos = listed(data["repositories"]["nodes"], config)
    recent = [f"- [**{md(r['name'])}**]({r['url']}){' · ' + about(r, config) if about(r, config) else ''}"
              f" <sub>updated {local(r['pushedAt']):%d %b %Y}</sub>" for r in repos[:5]]
    new = sorted((r for r in repos if (now - local(r["createdAt"])).days <= 30), key=lambda r: r["createdAt"], reverse=True)
    fresh = " · ".join(f"[{md(r['name'])}]({r['url']})" for r in new[:8])

    # Featured: pinned names first, then whatever was pushed most recently and has a description.
    pinned = [r for name in config["pinned"] for r in repos if r["name"] == name]
    featured = (pinned + [r for r in repos if r not in pinned and about(r, config)])[:6]
    table = ["| Project | What it does | Languages | Links |", "|:--|:--|:--|:--|"]
    for r in featured:
        langs = sorted(r["languages"]["edges"], key=lambda e: -e["size"])[:2]
        names = ", ".join(e["node"]["name"] for e in langs if e["node"]["name"] not in HIDDEN_LANGS)
        links = f"[Code]({r['url']})"
        live = r["homepageUrl"] or (f"https://{USER}.github.io/{r['name']}/" if r["name"] in config["pages"] else "")
        if live.startswith("https://") and r["name"] not in config["no_live"]:
            links += f" · [Live]({live})"
        table.append(f"| **{md(r['name'])}** | {about(r, config)} | {names} | {links} |")

    sap = [r for r in repos if (r["primaryLanguage"] or {}).get("name", "").startswith("ABAP")]
    if sap:
        table += ["", "**SAP ABAP practice:** " + " · ".join(f"[{md(r['name'])}]({r['url']})" for r in sap)]
    return {}, {"recent": "\n".join(recent), "new": f"**New in the last 30 days:** {fresh}" if fresh else "",
                "featured": "\n".join(table)}


def stats_section(data, config, now):
    calendar = data["year"]["contributionCalendar"]
    days = calendar_days(data)
    own = [r for r in data["repositories"]["nodes"] if not r["isFork"]]
    total = calendar["totalContributions"]
    current, longest = streaks(days, now.date().isoformat())
    active = sum(1 for _, n in days if n)
    best = max(days, key=lambda d: d[1], default=("", 0))
    langs = languages(own)
    month_total = data["month"]["contributionCalendar"]["totalContributions"]
    return {
        "stats.svg": card(420, 188, "GitHub statistics", tiles([
            (total, "contributions, last year"), (month_total, f"contributions in {now:%B}"),
            (data["publicRepos"]["totalCount"], "public repositories"), (active, "active days, last year")])),
        "streak.svg": card(420, 188, "Streaks", tiles([
            (f"{current}d", "current streak"), (f"{longest}d", "longest streak, last year"),
            (best[1], "most in one day"), (f"{dt.date.fromisoformat(best[0]):%d %b}" if best[1] else "-", "busiest day")])),
        "languages.svg": language_card(langs),
        "milestones.svg": card(420, 188, "Milestones", tiles([
            (len(langs), "languages in public code"),
            (len({d[:7] for d, n in days if n}), "active months, last year"),
            (sum(1 for r in own if local(r["pushedAt"]).strftime("%Y-%m") == f"{now:%Y-%m}"), "repositories pushed this month"),
            (sum(r["stargazerCount"] for r in own), "stars earned")])),
        "activity.svg": graph_card(calendar["weeks"], total),
    }, {}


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
        data = fetch(now, "profile" in wanted)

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

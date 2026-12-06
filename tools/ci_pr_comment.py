"""Post or update the x86 builds comment on a pull request: the run's jobs, their state and its downloadable assets.

    python tools/ci_pr_comment.py PR_NUMBER

Run by .github/workflows/x86-builds.yml when a pull request's run starts and again when its builds end, so the one
comment (found by MARKER) always shows the latest run. Reads GITHUB_REPOSITORY, GITHUB_RUN_ID, GITHUB_SERVER_URL and
GITHUB_SHA (for a pull request, use the head commit: PR_HEAD_SHA) and calls the GitHub API through gh with GH_TOKEN.
An older run never overwrites a newer run's comment. Without permission to comment (a pull request from another
repository gets a read-only token) it writes the same text to the job summary and exits 0. Standard library only.
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

MARKER = '<!-- x86-builds-report -->'
SELF_PREFIX = 'PR comment'   # this workflow's comment jobs, left out of the table
ICON = {'success': '✅', 'failure': '❌', 'cancelled': '⏹️', 'skipped': '⏭️', 'timed_out': '⌛', 'in_progress': '⏳',
        'queued': '🕓', 'waiting': '🕓', 'pending': '🕓'}


def gh(*args, data=None):
    cmd = ['gh', 'api', *args]
    if data is not None:
        cmd += ['--input', '-']
    r = subprocess.run(cmd, input=json.dumps(data) if data is not None else None, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f'gh api {" ".join(args)}: {r.stderr.strip()}')
    return json.loads(r.stdout) if r.stdout.strip() else None


def paged(path, key=None):
    """Every item of a paginated list endpoint (key: the list's field in an object response)."""
    items, page = [], 1
    while True:
        sep = '&' if '?' in path else '?'
        got = gh(f'{path}{sep}per_page=100&page={page}')
        batch = got[key] if key else got
        items += batch
        if len(batch) < 100:
            return items
        page += 1


def seconds(start, end):
    if not start:
        return ''
    t0 = datetime.fromisoformat(start.replace('Z', '+00:00'))
    t1 = datetime.fromisoformat(end.replace('Z', '+00:00')) if end else datetime.now(timezone.utc)
    s = int((t1 - t0).total_seconds())
    return f'{s // 60}m {s % 60:02d}s' if s >= 60 else f'{s}s'


def body(repo, run_id, server, sha):
    run = gh(f'repos/{repo}/actions/runs/{run_id}')
    jobs = [j for j in paged(f'repos/{repo}/actions/runs/{run_id}/jobs', 'jobs') if not j['name'].startswith(SELF_PREFIX)]
    arts = [a for a in paged(f'repos/{repo}/actions/runs/{run_id}/artifacts', 'artifacts') if not a['expired']]
    states = [j['conclusion'] if j['status'] == 'completed' else j['status'] for j in jobs]
    if any(j['status'] != 'completed' for j in jobs):
        overall = '⏳ running'
    elif all(s in ('success', 'skipped') for s in states):
        overall = '✅ passed'
    else:
        overall = '❌ failed'
    run_url = f'{server}/{repo}/actions/runs/{run_id}'
    now = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    lines = [MARKER, f'<!-- run:{run_id} -->', f'### x86 builds: {overall}', '',
             f'Commit `{sha[:7]}` · [run #{run["run_number"]}]({run_url}) (attempt {run["run_attempt"]}) · updated {now}',
             '', '| Job | State | Time |', '|---|---|---|']
    for j, s in zip(jobs, states):
        lines.append(f'| [{j["name"]}]({j["html_url"]}) | {ICON.get(s, "❔")} {s.replace("_", " ")} | '
                     f'{seconds(j.get("started_at"), j.get("completed_at"))} |')
    builds = [a for a in arts if not a['name'].endswith('-logs')]
    logs = [a for a in arts if a['name'].endswith('-logs')]
    if builds or logs:
        lines += ['', '| Asset | Size | Expires |', '|---|---|---|']
        for a in builds + logs:
            url = f'{run_url}/artifacts/{a["id"]}'
            lines.append(f'| [{a["name"]}]({url}) | {a["size_in_bytes"] / 2**20:.1f} MiB | {a["expires_at"][:10]} |')
        lines += ['', 'Downloads need a GitHub sign-in. Each asset is a full release (the Windows setup zip, the '
                  'Linux setup AppImage) with `SHA256SUMS`: no game files inside, the setup builds the game from the '
                  "player's own. CI has no recorded shader variants, so these prepare each shader's default variant "
                  'only.']
    elif overall == '⏳ running':
        lines += ['', 'Assets are listed here when the builds finish.']
    return '\n'.join(lines) + '\n'


def run_of(comment_body):
    for line in comment_body.splitlines():
        if line.startswith('<!-- run:'):
            return int(line[len('<!-- run:'):].split()[0])
    return 0


def main():
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        sys.exit('usage: ci_pr_comment.py PR_NUMBER')
    pr = sys.argv[1]
    repo, run_id = os.environ['GITHUB_REPOSITORY'], int(os.environ['GITHUB_RUN_ID'])
    server = os.environ.get('GITHUB_SERVER_URL', 'https://github.com')
    sha = os.environ.get('PR_HEAD_SHA') or os.environ.get('GITHUB_SHA', '')
    text = body(repo, run_id, server, sha)
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary, 'a', encoding='utf-8') as f:
            f.write(text)
    mine = [c for c in paged(f'repos/{repo}/issues/{pr}/comments')
            if c['body'].startswith(MARKER) and c['user']['login'] == 'github-actions[bot]']
    try:
        if mine:
            if run_of(mine[-1]['body']) > run_id:
                print(f'comment {mine[-1]["id"]} shows a newer run; left alone')
                return 0
            gh(f'repos/{repo}/issues/comments/{mine[-1]["id"]}', '-X', 'PATCH', data={'body': text})
            print(f'updated comment {mine[-1]["id"]} on #{pr}')
        else:
            c = gh(f'repos/{repo}/issues/{pr}/comments', '-X', 'POST', data={'body': text})
            print(f'posted comment {c["id"]} on #{pr}')
    except RuntimeError as e:   # a read-only token (pull request from another repository): the summary has the text
        print(f'could not comment on #{pr} ({e}); the job summary holds the report')
    return 0


if __name__ == '__main__':
    sys.exit(main())

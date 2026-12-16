#!/usr/bin/env python3
"""Dragon Sentinel 0.2.1: local read-only metadata preflight."""
import argparse
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import time

MAX_LOG = 128 * 1024 * 1024
MAX_LINE = 4 * 1024 * 1024
MAX_META = 256 * 1024
MAX_DIRS = 4096


def regular(path):
    fd = os.open(os.path.expanduser(path), os.O_RDONLY | os.O_NONBLOCK | getattr(os, 'O_NOFOLLOW', 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('not_regular')
        return os.fdopen(fd, 'rb')
    except BaseException:
        os.close(fd)
        raise


def read(path, limit=MAX_META):
    with regular(path) as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError('limit')
    return data


def obj(path):
    value = json.loads(read(path))
    if not isinstance(value, dict):
        raise ValueError('not_object')
    return value


def optional(path):
    try:
        return obj(path) if path else {}
    except (OSError, ValueError, TypeError):
        return {}


def num(x):
    return x if type(x) in (int, float) and math.isfinite(x) else None


def count(x):
    return x if type(x) is int and x >= 0 else None


def timestamp(x):
    if num(x) is not None:
        return x
    if isinstance(x, str):
        try:
            d = dt.datetime.fromisoformat(x.replace('Z', '+00:00'))
            return d.timestamp() if d.tzinfo else None
        except (ValueError, OverflowError):
            return None
    return None


def age(x, now):
    x = timestamp(x)
    return max(0, int(now - x)) if x is not None and x <= now + 5 else None


def fresh(x, now, ttl):
    a = age(x, now)
    return a is not None and a <= ttl


def label(x):
    return x if isinstance(x, str) and re.fullmatch(r'[A-Za-z0-9_.:/-]{1,128}', x) else None


def identity(sid):
    return hashlib.sha256(sid.encode()).hexdigest()[:24] if isinstance(sid, str) and sid else None


def scan(seat, now):
    adapter = seat.get('adapter', 'codex-jsonl')
    sid = seat.get('session_id')
    out = dict(compactions=None, observed_compactions=0, last_activity_age_s=None,
               last_turn_age_s=None, current_turn_age_s=None, log_age_s=None,
               complete=False, binding='unverified', issues=[])
    selector = seat.get('compact_event', 'compacted')
    if adapter == 'codex-jsonl' and selector not in ('compacted', 'event_msg.context_compacted'):
        out['issues'].append('unsupported_selector')
        return out
    latest = turn = active = None
    seen = 0
    try:
        with regular(seat['log']) as f:
            before = os.fstat(f.fileno())
            out['log_age_s'] = age(before.st_mtime, now)
            if before.st_size > MAX_LOG:
                raise ValueError('log_limit')
            remaining = before.st_size
            while remaining:
                raw = f.readline(min(remaining, MAX_LINE + 1))
                if len(raw) > MAX_LINE or not raw.endswith(b'\n'):
                    out['issues'].append('partial_or_oversize_line')
                    break
                remaining -= len(raw)
                row = json.loads(raw)
                if not isinstance(row, dict):
                    raise ValueError('invalid_record')
                p = row.get('payload') if isinstance(row.get('payload'), dict) else {}
                kind, sub = row.get('type'), p.get('type')
                if not seen and adapter == 'codex-jsonl' and sid:
                    found = [p[k] for k in ('session_id', 'id') if isinstance(p.get(k), str)]
                    out['binding'] = 'matched' if kind == 'session_meta' and found and all(x == sid for x in found) else 'mismatch'
                    if out['binding'] != 'matched':
                        out['issues'].append('session_mismatch')
                        return out
                seen += 1
                if adapter == 'dsh-jsonl':
                    t = num(row.get('time'))
                    t = t / 1000 if t is not None else None
                    compact, start, end = kind == 'compaction/end', kind == 'turn/start', kind == 'turn/end'
                else:
                    t = timestamp(row.get('timestamp'))
                    compact = kind == 'compacted' if selector == 'compacted' else kind == 'event_msg' and sub == 'context_compacted'
                    start, end = kind == 'event_msg' and sub == 'task_started', kind == 'event_msg' and sub == 'task_complete'
                if t is not None and age(t, now) is not None:
                    latest = max(latest, t) if latest is not None else t
                    if start or end:
                        turn = t
                        active = t if start else None
                if compact:
                    out['observed_compactions'] += 1
            after = os.fstat(f.fileno())
            current = os.stat(seat['log'], follow_symlinks=False)
            if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns) or (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
                out['issues'].append('log_changed_during_read')
            if not seen:
                out['issues'].append('empty_log')
            out['complete'] = not out['issues'] and remaining == 0
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        out['issues'].append('log_unavailable_or_invalid')
    if out['complete']:
        if adapter == 'dsh-jsonl' and seat.get('export_session_verified') is True:
            out['binding'] = 'matched' if sid else 'unverified'
        out.update(last_activity_age_s=age(latest, now), last_turn_age_s=age(turn, now), current_turn_age_s=age(active, now))
        if seat.get('selector_verified') is True and (not sid or out['binding'] == 'matched') and (adapter != 'dsh-jsonl' or seat.get('export_session_verified') is True):
            out['compactions'] = out['observed_compactions']
    if seat.get('selector_verified') is not True:
        out['issues'].append('selector_unverified')
    return out


def proc_info(pid):
    try:
        raw = read(f'/proc/{pid}/stat', 8192).decode()
        fields = raw[raw.rfind(')') + 2:].split()
        return int(fields[19]), fields[0]
    except (OSError, ValueError, IndexError):
        return None, None


def matches_codex_resume(args, sid):
    # Match exact argv tokens, including the observed valueless resume option.
    # Do not treat arbitrary option values or later prompt text as the SID.
    if not args or args[0].rsplit(b'/', 1)[-1] != b'codex' or not sid:
        return False
    target = sid.encode()
    for j in range(1, len(args) - 2):
        if args[j:j+2] == [b'exec', b'resume']:
            k = j + 2
            if args[k:k+1] == [b'--skip-git-repo-check']:
                k += 1
            return args[k:k+1] == [target]
    return False


def process(seat):
    pid, ticks = count(seat.get('pid')), count(seat.get('start_ticks'))
    sid = seat.get('session_id')
    if seat.get('discover_process') is True and isinstance(sid, str) and sid and seat.get('adapter', 'codex-jsonl') == 'codex-jsonl':
        matches = []
        try:
            for i, p in enumerate(Path('/proc').iterdir()):
                if i >= MAX_DIRS:
                    return 'unknown', None, None
                if not p.name.isdigit():
                    continue
                try:
                    args = read(str(p / 'cmdline'), 65536).split(b'\0')
                    if matches_codex_resume(args, sid):
                        t, state = proc_info(int(p.name))
                        if t is not None and state not in ('Z', 'X'):
                            matches.append((int(p.name), t))
                except (OSError, ValueError):
                    continue
        except OSError:
            return 'unknown', None, None
        if len(matches) != 1:
            return ('ambiguous' if matches else 'unknown'), None, None
        pid, ticks = matches[0]
    if not pid or ticks is None:
        return 'unknown', None, None
    actual, state = proc_info(pid)
    if actual is None:
        return 'not_visible', pid, ticks
    if actual != ticks:
        return 'identity_mismatch', pid, ticks
    return ('exited' if state in ('Z', 'X') else 'present'), pid, ticks


def snapshot(seat, now, ttl):
    s = optional(seat.get('snapshot'))
    sid = seat.get('session_id')
    valid = fresh(s.get('observed_at_epoch'), now, ttl) and (not sid or s.get('session_id') == sid)
    out = dict(compactions=None, last_activity_age_s=None, last_turn_age_s=None,
               current_turn_age_s=None, binding='matched' if valid and sid else 'unverified', issues=[])
    if not valid:
        out['issues'].append('snapshot_unavailable_stale_or_mismatched')
        return out
    out.update(compactions=count(s.get('compactions')), last_activity_age_s=age(s.get('last_activity_at'), now),
               last_turn_age_s=age(s.get('last_turn_at'), now), current_turn_age_s=age(s.get('current_turn_started_at'), now))
    return out


def task_info(seat, cfg, proc, now, ttl):
    out = dict(in_flight=None, last_exit_code=None, last_task_state='unknown', running_since=None, current_task_age_s=None, task_evidence='unknown', in_flight_candidate=None)
    sid = seat.get('session_id')
    s = optional(seat.get('task_snapshot') or (seat.get('snapshot') if seat.get('adapter') == 'snapshot' else None))
    if sid and s.get('session_id') == sid and fresh(s.get('observed_at_epoch'), now, ttl):
        state = s.get('last_task_state')
        out.update(in_flight=count(s.get('in_flight')), last_exit_code=s.get('last_exit_code') if type(s.get('last_exit_code')) is int else None,
                   last_task_state=state if state in ('running', 'idle', 'exited', 'failed', 'waiting', 'unknown') else 'unknown', task_evidence='host_snapshot')
        if state == 'running' and age(s.get('running_since'), now) is not None:
            out.update(running_since=timestamp(s['running_since']), current_task_age_s=age(s['running_since'], now))
        return out
    root = cfg.get('tasks_root')
    if not root or not sid or seat.get('adapter', 'codex-jsonl') != 'codex-jsonl':
        return out
    entries = []
    try:
        for i, p in enumerate(Path(root).iterdir()):
            if i >= MAX_DIRS:
                return out
            if p.is_symlink() or not p.is_dir() or not re.match(r'^\d{8}-\d{6}-', p.name):
                continue
            try:
                if read(str(p / 'session.id'), 512).decode().strip() != sid:
                    continue
                started = dt.datetime.strptime(p.name[:15], '%Y%m%d-%H%M%S').replace(tzinfo=dt.timezone.utc).timestamp()
                try:
                    code = int(read(str(p / 'exit.code'), 64).strip())
                    open_task = False
                except FileNotFoundError:
                    code, open_task = None, True
                except (OSError, ValueError):
                    code, open_task = None, False
                entries.append((started, p, code, open_task))
            except (OSError, ValueError):
                continue
    except OSError:
        return out
    if not entries:
        return out
    entries.sort(key=lambda e: e[0], reverse=True)
    started, p, code, open_task = entries[0]
    out['last_exit_code'] = next((e[2] for e in entries if e[2] is not None), None)
    out['task_evidence'] = 'session_matched_directories'
    if code is not None:
        out['last_task_state'] = 'exited_0' if code == 0 else 'exited_nonzero'
    elif open_task:
        out['last_task_state'] = 'unfinished_unconfirmed'
        try:
            if proc == 'present' and age(started, now) is not None and fresh((p / 'run.log').stat().st_mtime, now, ttl):
                out.update(last_task_state='running_candidate', in_flight_candidate=1, running_since=started, current_task_age_s=age(started, now))
        except OSError:
            pass
    # Historical directories cannot prove exact in-flight counts.
    return out


def mailbox(cfg, now, ttl):
    out = dict(pending=None, pending_count=None, acked_age_s=None, last_update_age_s=None, quality='unknown')
    if cfg.get('mailbox_state'):
        s = optional(cfg['mailbox_state'])
        if not fresh(s.get('checked_at'), now, ttl):
            return out
        state, digest, ack = s.get('state'), s.get('digest'), s.get('acked_digest')
        if state in ('idle', 'updated') and isinstance(digest, str) and digest:
            out.update(pending=0 if state == 'idle' and digest == ack else 1, quality='digest_binary', last_update_age_s=age(s.get('updated_at'), now))
    else:
        s = optional(cfg.get('mailbox_snapshot'))
        if fresh(s.get('observed_at_epoch'), now, ttl):
            out.update(pending=count(s.get('pending')), pending_count=count(s.get('pending_count')), acked_age_s=age(s.get('acked_at'), now), last_update_age_s=age(s.get('updated_at'), now), quality='fresh_snapshot')
    return out


def git_query(wd, args):
    env = {k: os.environ[k] for k in ('PATH', 'HOME', 'LANG') if k in os.environ}
    env.update(GIT_OPTIONAL_LOCKS='0', GIT_TERMINAL_PROMPT='0')
    try:
        r = subprocess.run(['git', '--no-optional-locks', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', '-C', wd] + args,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=4, env=env, check=True)
        return r.stdout if len(r.stdout) <= MAX_LOG else None
    except (OSError, subprocess.SubprocessError, TypeError):
        return None


def file_meta(path, now, fingerprint=False):
    if not path:
        return dict(exists=None, age_s=None, sha256=None)
    try:
        with regular(path) as f:
            before = os.fstat(f.fileno())
            sha = None
            if fingerprint and before.st_size <= MAX_LOG:
                h = hashlib.sha256()
                remaining = before.st_size
                while remaining:
                    b = f.read(min(remaining, 65536))
                    if not b:
                        break
                    h.update(b)
                    remaining -= len(b)
                after = os.fstat(f.fileno())
                if not remaining and (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns):
                    sha = h.hexdigest()
            return dict(exists=True, age_s=age(before.st_mtime, now), sha256=sha)
    except FileNotFoundError:
        return dict(exists=False, age_s=None, sha256=None)
    except (OSError, ValueError):
        return dict(exists=None, age_s=None, sha256=None)


def workspace(seat, now, ttl):
    wd = seat.get('worktree') or seat.get('workspace')
    head = branch = dirty = None
    if wd:
        b = git_query(wd, ['symbolic-ref', '--quiet', '--short', 'HEAD'])
        h = git_query(wd, ['rev-parse', '--verify', 'HEAD'])
        d = git_query(wd, ['status', '--porcelain=v1', '-z', '--no-renames', '--untracked-files=normal', '--ignore-submodules=all'])
        branch = label(b.decode(errors='replace').strip()) if b else None
        head = label(h.decode(errors='replace').strip()) if h else None
        dirty = len([x for x in d.split(b'\0') if x]) if d is not None else None
    hand = file_meta(seat.get('handoff'), now, True)
    gate = optional(seat.get('gate_snapshot'))
    gate_status = 'unknown'
    if seat.get('session_id') and gate.get('session_id') == seat['session_id'] and hand['sha256'] and gate.get('handoff_sha256') == hand['sha256'] and fresh(gate.get('observed_at_epoch'), now, ttl) and gate.get('decision') in ('PASS', 'FAIL'):
        gate_status = gate['decision']
    return dict(branch=branch, head=head, dirty_count=dirty, next_brief=file_meta(seat.get('next_brief'), now), handoff=hand, gate=gate_status)


def bindings(cfg):
    local = cfg.get('seats', [])
    if not isinstance(local, list):
        raise ValueError('invalid_seats')
    def keyed(rows):
        result = {}
        if not isinstance(rows, list) or len(rows) > 32:
            raise ValueError('invalid_seats')
        for s in rows:
            key = label(s.get('id'))
            if not key or key in result:
                raise ValueError('invalid_id')
            result[key] = s
        return result
    static = keyed(local)
    if not cfg.get('registry'):
        return list(static.values())
    live = keyed(obj(cfg['registry'])['seats'])
    result = []
    for key, row in live.items():
        if not isinstance(row.get('session_id'), str) or not row['session_id']:
            raise ValueError('missing_session_id')
        s = {**cfg.get('seat_defaults', {}), **static.get(key, {})}
        # Never inherit the previous session's runtime identity or data path.
        for field in ('session_id', 'log', 'pid', 'start_ticks', 'snapshot'):
            s.pop(field, None)
        s.update(row)
        s.setdefault('discover_process', True)
        result.append(s)
    return result


def delta(row, previous):
    rows = previous.get('seats', [])
    old = next((s for s in rows if isinstance(s, dict) and s.get('id') == row['id']), {}) if isinstance(rows, list) else {}
    a, b = row.get('session_key'), old.get('session_key')
    changed = a != b if a and b else None
    x, y = row.get('compactions'), old.get('compactions')
    n = x - y if changed is False and count(x) is not None and count(y) is not None and x >= y else None
    p, q = row.get('pid'), old.get('pid')
    t, u = row.get('start_ticks'), old.get('start_ticks')
    valid_proc = row.get('process') == old.get('process') == 'present' and all(count(v) is not None for v in (p,q,t,u))
    return dict(compactions=n, session_changed=changed, pid_changed=p != q if valid_proc else None, process_changed=(p,t) != (q,u) if valid_proc else None)


def overview(cfg, selected=None, previous=None, now=None):
    now = time.time() if now is None else now
    limit, ttl = count(cfg.get('threshold', 12)), count(cfg.get('metadata_max_age_s', 120))
    if not limit or not ttl:
        raise ValueError('invalid_limits')
    if previous and (timestamp(previous.get('observed_at_epoch')) is None or timestamp(previous['observed_at_epoch']) > now):
        previous = None
    rows = []
    for s in bindings(cfg):
        if selected is not None and s['id'] != selected:
            continue
        adapter = s.get('adapter', 'codex-jsonl')
        if adapter == 'snapshot':
            data = snapshot(s, now, ttl)
        elif adapter in ('codex-jsonl', 'dsh-jsonl'):
            data = scan(s, now)
        else:
            data = dict(compactions=None, issues=['unsupported_adapter'])
        proc, pid, ticks = process(s)
        if data.get('binding') == 'mismatch':
            proc, pid, ticks = 'unknown', None, None
        n = data['compactions']
        flags = list(data['issues'])
        if n is not None and n >= limit:
            flags.append('threshold_reached')
        elif n is not None and n >= limit // 2:
            flags.append('midpoint_observe')
        if proc in ('identity_mismatch', 'exited', 'not_visible', 'ambiguous'):
            flags.append('process_' + proc)
        if data.get('last_activity_age_s') is not None and data['last_activity_age_s'] > ttl:
            flags.append('activity_old_observation')
        row = dict(id=s['id'], session_key=identity(s.get('session_id')) if data.get('binding') == 'matched' else None, process=proc, pid=pid, start_ticks=ticks, **data, flags=flags)
        row.update(task_info(s if data.get('binding') != 'mismatch' else {}, cfg, proc, now, ttl))
        if selected is not None or cfg.get('overview_workspace') is True:
            row['workspace'] = workspace(s, now, ttl)
        row['delta'] = delta(row, previous or {})
        rows.append(row)
    if selected is not None and not rows:
        raise ValueError('unknown_seat')
    return dict(schema=2, observed_at_epoch=int(now), threshold=limit, seats=rows, mailbox=mailbox(cfg, now, ttl), model_calls=0, session_triggers=0)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--config', required=True)
    p.add_argument('--previous')
    p.add_argument('command', choices=['overview','inspect','anomalies'])
    p.add_argument('seat', nargs='?')
    a = p.parse_args()
    try:
        if (a.command == 'inspect') != bool(a.seat):
            raise ValueError('invalid_seat_argument')
        cfg = obj(a.config)
        result = overview(cfg, a.seat, optional(a.previous or cfg.get('previous_snapshot')))
        if a.command == 'anomalies':
            result['seats'] = [s for s in result['seats'] if s['flags']]
        elif a.command == 'overview':
            keys = ('id','session_key','process','pid','start_ticks','compactions','last_activity_age_s','last_turn_age_s','current_task_age_s','in_flight','in_flight_candidate','task_evidence','last_exit_code','last_task_state','running_since','delta','flags','workspace')
            result['seats'] = [{k:s.get(k) for k in keys} for s in result['seats']]
        print(json.dumps(result, ensure_ascii=False, separators=(',', ':')))
        return 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        print('{"error":"invalid_or_unreadable_config","model_calls":0,"session_triggers":0}')
        return 2


if __name__ == '__main__':
    raise SystemExit(main())

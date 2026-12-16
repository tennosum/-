#!/usr/bin/env python3
"""Read-only, bounded, local preflight. Python 3.8+, no dependencies."""
import argparse
import json
import os
import stat
import time
from pathlib import Path

MAX_LOG = 64 * 1024 * 1024
MAX_LINE = 1024 * 1024
MAX_META = 64 * 1024


def read_json(path):
    with Path(path).expanduser().open('rb') as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise ValueError('not_regular')
        raw = f.read(MAX_META + 1)
    if len(raw) > MAX_META:
        raise ValueError('metadata_limit')
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise ValueError('not_object')
    return result


def integer(value):
    return value if type(value) is int and value >= 0 else None


def scan(path, selector):
    result = dict(compactions=None, observed_compactions=0, error_events=0,
                  log_age_s=None, complete=False, issues=[])
    if selector not in ('event_msg.context_compacted', 'compacted'):
        result['issues'].append('unsupported_selector')
        return result
    try:
        p = Path(path).expanduser()
        if not p.is_file():
            raise OSError()
        with p.open('rb') as f:
            before = os.fstat(f.fileno())
            result['log_age_s'] = max(0, int(time.time() - before.st_mtime))
            if before.st_size > MAX_LOG:
                result['issues'].append('log_limit')
                return result
            remaining = before.st_size
            seen = 0
            while remaining:
                raw = f.readline(min(MAX_LINE + 1, remaining))
                if not raw or len(raw) > MAX_LINE or not raw.endswith(b'\n'):
                    result['issues'].append('partial_or_oversize_line')
                    break
                remaining -= len(raw)
                try:
                    obj = json.loads(raw)
                    if not isinstance(obj, dict):
                        raise ValueError()
                except (ValueError, UnicodeError):
                    result['issues'].append('invalid_jsonl')
                    break
                seen += 1
                kind = obj.get('type')
                payload = obj.get('payload')
                subtype = payload.get('type') if isinstance(payload, dict) else None
                if (selector == 'compacted' and kind == 'compacted') or (selector == 'event_msg.context_compacted' and kind == 'event_msg' and subtype == 'context_compacted'):
                    result['observed_compactions'] += 1
                if kind == 'event_msg' and subtype == 'error':
                    result['error_events'] += 1
            after = os.fstat(f.fileno())
            current = p.stat()
            if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns) or current.st_ino != before.st_ino:
                result['issues'].append('log_changed_during_read')
            if not seen:
                result['issues'].append('empty_or_unreadable_log')
            result['complete'] = not result['issues'] and remaining == 0
            if result['complete']:
                result['compactions'] = result['observed_compactions']
    except (OSError, TypeError, ValueError):
        result['issues'].append('log_unavailable')
    return result


def process(pid, expected):
    if integer(pid) is None or pid == 0 or integer(expected) is None:
        return 'unknown'
    try:
        raw = Path('/proc', str(pid), 'stat').read_text()
        fields = raw[raw.rfind(')') + 2:].split()
        if int(fields[19]) != expected:
            return 'identity_mismatch'
        return 'exited' if fields[0] in ('Z', 'X') else 'present'
    except FileNotFoundError:
        return 'not_visible'
    except (OSError, ValueError, IndexError):
        return 'unknown'


def metadata(path, key, max_age):
    if not path:
        return None, 'not_configured'
    try:
        obj = read_json(path)
        ts = integer(obj.get('observed_at_epoch'))
        value = integer(obj.get(key))
        if ts is None or value is None:
            return None, 'invalid_metadata'
        age = time.time() - ts
        if age < -5 or age > max_age:
            return None, 'stale_metadata'
        return value, 'fresh'
    except (OSError, ValueError, TypeError):
        return None, 'metadata_unavailable'


def overview(cfg):
    limit = integer(cfg.get('threshold', 12))
    age_limit = integer(cfg.get('metadata_max_age_s', 120))
    if not limit or not age_limit:
        raise ValueError('invalid_limits')
    rows = []
    seen = set()
    seats = cfg.get('seats')
    if not isinstance(seats, list) or len(seats) > 32:
        raise ValueError('invalid_seats')
    for seat in seats:
        sid = seat['id']
        if not isinstance(sid, str) or not sid or len(sid) > 64 or sid in seen:
            raise ValueError('invalid_seat_id')
        seen.add(sid)
        adapter = seat.get('adapter', 'codex-jsonl')
        if adapter == 'codex-jsonl':
            log = scan(seat.get('log'), seat.get('compact_event'))
            # A zero count is valid only after the local selector is explicitly verified.
            if seat.get('selector_verified') is not True:
                log['compactions'] = None
                log['issues'].append('selector_unverified')
        elif adapter == 'snapshot':
            n, quality = metadata(seat.get('snapshot'), 'compactions', age_limit)
            log = dict(compactions=n, issues=[] if quality == 'fresh' else [quality])
        else:
            log = dict(compactions=None, issues=['unsupported_adapter'])
        n = log['compactions']
        proc = process(seat.get('pid'), seat.get('start_ticks'))
        flags = list(log['issues'])
        if proc in ('identity_mismatch', 'exited', 'not_visible'):
            flags.append('process_' + proc)
        if n is not None and n >= limit:
            flags.append('threshold_reached')
        elif n is not None and n >= limit // 2:
            flags.append('midpoint_observe')
        rows.append(dict(id=sid, process=proc, **log, flags=flags))
    pending, quality = metadata(cfg.get('mailbox_snapshot'), 'pending', age_limit)
    return dict(schema=1, observed_at_epoch=int(time.time()), threshold=limit,
                seats=rows, mailbox=dict(pending=pending, quality=quality),
                model_calls=0, session_triggers=0)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', required=True)
    parser.add_argument('command', choices=['overview', 'inspect', 'anomalies'])
    parser.add_argument('seat', nargs='?')
    args = parser.parse_args()
    try:
        cfg = read_json(args.config)
        if args.command == 'inspect':
            cfg['seats'] = [s for s in cfg['seats'] if s['id'] == args.seat]
            if len(cfg['seats']) != 1:
                raise ValueError('unknown_seat')
        elif args.seat is not None:
            raise ValueError('unexpected_seat')
        result = overview(cfg)
        if args.command == 'anomalies':
            result['seats'] = [s for s in result['seats'] if s['flags']]
        elif args.command == 'overview':
            result['seats'] = [{k: s[k] for k in ('id','process','compactions','flags')} for s in result['seats']]
        print(json.dumps(result, ensure_ascii=False, separators=(',', ':')))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        print('{"error":"invalid_or_unreadable_config","model_calls":0,"session_triggers":0}')
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

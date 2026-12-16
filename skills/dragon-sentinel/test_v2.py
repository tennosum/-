import importlib.util
import json
import tempfile
import time
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('sentinel', Path(__file__).parent/'scripts/preflight_v2.py')
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p = Path(self.tmp.name)
        self.now = int(time.time())
        self.sid = 'session-a'
        self.log = self.p/'a.jsonl'
        self.seat = {'id':'a','log':str(self.log),'session_id':self.sid,'compact_event':'compacted','selector_verified':True}
        self.cfg = {'seats':[self.seat]}
        self.events = [{'type':'session_meta','payload':{'id':self.sid},'timestamp':self.now-50}, {'type':'event_msg','payload':{'type':'task_started'},'timestamp':self.now-30}, {'type':'compacted','payload':{'message':'SECRET'},'timestamp':self.now-20}, {'type':'response_item','payload':{'type':'function_call_output','output':'SECRET'},'timestamp':self.now-5}]
        self.write_log(self.events)
    def write_log(self, events):
        self.log.write_text(''.join(json.dumps(x)+'\n' for x in events))
    def write_obj(self, name, data):
        p=self.p/name; p.write_text(json.dumps(data)); return str(p)
    def row(self, cfg=None, previous=None):
        return s.overview(cfg or self.cfg, previous=previous, now=self.now)['seats'][0]
    def test_metadata(self):
        r=self.row(); self.assertEqual((r['compactions'],r['last_activity_age_s'],r['last_turn_age_s'],r['current_turn_age_s']),(1,5,30,30)); self.assertNotIn('SECRET',json.dumps(r))
    def test_large_line(self):
        self.events[-1]['payload']['output']='a'*(2*1024*1024); self.write_log(self.events); self.assertEqual(self.row()['compactions'],1)
    def test_partial(self):
        with self.log.open('a') as f: f.write('{')
        self.assertIsNone(self.row()['compactions'])
    def test_mismatch(self):
        self.seat['session_id']='another'; r=self.row(); self.assertIsNone(r['compactions']); self.assertEqual(r['binding'],'mismatch')
    def test_unverified(self):
        self.seat['selector_verified']=False; self.assertIsNone(self.row()['compactions'])
    def test_registry_refresh(self):
        reg=self.write_obj('reg.json',{'seats':[{'id':'a','session_id':'new','log':str(self.log)}]}); self.cfg['registry']=reg
        self.assertEqual(self.row()['binding'],'mismatch')
        self.events[0]['payload']['id']='new'; self.write_log(self.events); self.assertEqual(self.row()['compactions'],1)
    def test_missing_registry(self):
        self.cfg['registry']=str(self.p/'missing'); self.assertRaises(OSError,self.row)
    def test_raw_mailbox(self):
        self.cfg['mailbox_state']=self.write_obj('mail.json',{'state':'updated','digest':'new','acked_digest':'old','hits':62,'checked_at':self.now,'updated_at':self.now-20})
        m=s.overview(self.cfg,now=self.now)['mailbox']; self.assertEqual(m['pending'],1); self.assertIsNone(m['pending_count']); self.assertIsNone(m['acked_age_s']); self.assertEqual(m['last_update_age_s'],20)
    def test_stale_mailbox(self):
        self.cfg['mailbox_state']=self.write_obj('mail.json',{'state':'idle','digest':'a','acked_digest':'a','checked_at':self.now-121}); self.assertIsNone(s.overview(self.cfg,now=self.now)['mailbox']['pending'])
    def test_task_candidate_not_exact(self):
        root=self.p/'tasks'; root.mkdir(); d=root/(s.dt.datetime.fromtimestamp(self.now-30,s.dt.timezone.utc).strftime('%Y%m%d-%H%M%S')+'-TEST'); d.mkdir(); (d/'session.id').write_text(self.sid); (d/'run.log').touch(); self.cfg['tasks_root']=str(root)
        with patch.object(s,'process',return_value=('present',10,42)):
            r=self.row(); self.assertEqual(r['last_task_state'],'running_candidate'); self.assertEqual(r['in_flight_candidate'],1); self.assertIsNone(r['in_flight'])
        r=self.row(); self.assertEqual(r['last_task_state'],'unfinished_unconfirmed'); self.assertIsNone(r['in_flight'])
    def test_snapshot_and_gate(self):
        self.seat.update(adapter='snapshot',snapshot=self.write_obj('snap.json',{'session_id':self.sid,'observed_at_epoch':self.now,'compactions':12,'in_flight':1,'last_task_state':'running','running_since':self.now-10}))
        h=self.p/'handoff.json'; h.write_text('{}'); self.seat['handoff']=str(h); self.seat['gate_snapshot']=self.write_obj('gate.json',{'session_id':self.sid,'observed_at_epoch':self.now,'handoff_sha256':s.hashlib.sha256(b'{}').hexdigest(),'decision':'PASS'})
        r=s.overview(self.cfg,'a',now=self.now)['seats'][0]; self.assertEqual(r['workspace']['gate'],'PASS'); self.assertEqual(r['in_flight'],1); self.assertIn('threshold_reached',r['flags']); h.write_text('{ }'); self.assertEqual(s.overview(self.cfg,'a',now=self.now)['seats'][0]['workspace']['gate'],'unknown')
    def test_delta(self):
        old=s.overview(self.cfg,now=self.now); self.events.append({'type':'compacted','timestamp':self.now}); self.write_log(self.events); self.assertEqual(self.row(previous=old)['delta']['compactions'],1)
        self.seat['session_id']='new'; self.events[0]['payload']['id']='new'; self.write_log(self.events); r=self.row(previous=old); self.assertTrue(r['delta']['session_changed']); self.assertIsNone(r['delta']['compactions'])
    def test_dsh_export(self):
        self.seat.update(adapter='dsh-jsonl',export_session_verified=True); self.write_log([{'type':'compaction/start','time':(self.now-3)*1000},{'type':'compaction/end','time':(self.now-2)*1000},{'type':'compaction/prune','time':self.now*1000}]); self.assertEqual(self.row()['compactions'],1)
    def test_pid(self):
        import os
        ticks,_=s.proc_info(os.getpid()); self.assertIsNotNone(ticks); self.assertEqual(s.process({'pid':os.getpid(),'start_ticks':ticks})[0],'present'); self.assertEqual(s.process({'pid':os.getpid(),'start_ticks':ticks+1})[0],'identity_mismatch')
    def test_resume_argv(self):
        prefix = [b'/usr/bin/codex', b'exec', b'resume']
        sid = self.sid.encode()
        cases = [
            (prefix + [sid], True),
            (prefix + [b'--skip-git-repo-check', sid, b'-c', b'model=test'], True),
            (prefix + [b'--skip-git-repo-check', b'other', sid], False),
            (prefix + [b'--unknown', sid], False),
            (prefix + [b'--skip-git-repo-check'], False),
            (prefix + [b'other', b'exec', b'resume', sid], False),
            ([b'/usr/bin/other'] + prefix[1:] + [sid], False),
            ([b'codex', b'resume', b'exec', sid], False),
            (prefix + [sid + b'-suffix'], False),
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                self.assertEqual(s.matches_codex_resume(args, self.sid), expected)

    def test_discover_process_resume_flag(self):
        proc = self.p/'proc'; proc.mkdir()
        def add(pid, sid):
            d = proc/str(pid); d.mkdir()
            (d/'cmdline').write_bytes(b'\x00'.join([b'/usr/bin/codex', b'exec', b'resume', b'--skip-git-repo-check', sid.encode(), b'-c', b'model=test']) + b'\x00')
        add(10, self.sid)
        add(11, 'another-session')
        self.seat['discover_process'] = True
        with patch.object(s, 'Path', return_value=proc), patch.object(s, 'proc_info', return_value=(42, 'S')):
            self.assertEqual(s.process(self.seat), ('present', 10, 42))
            add(12, self.sid)
            self.assertEqual(s.process(self.seat), ('ambiguous', None, None))

    def test_gate_missing(self):
        self.assertEqual(s.overview(self.cfg,'a',now=self.now)['seats'][0]['workspace']['gate'],'unknown')

if __name__=='__main__': unittest.main()

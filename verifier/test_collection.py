"""Offline orchestration tests; fake model outputs are not scientific traces."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import cli

class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.run=Path(self.temp.name)/'plan'
        with patch.object(cli.subprocess,'check_output',return_value='sha256:'+'0'*64):
            cli.main(['plan','--output',str(self.run),'--task-id','1','--repeats','1'])
        sys.path.insert(0,str(self.run))
        spec=importlib.util.spec_from_file_location('test_frozen',self.run/'collect.py')
        self.collector=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.collector)

    def tearDown(self):
        sys.path.remove(str(self.run));self.temp.cleanup()

    def test_source_drift_rejected(self):
        (self.run/'tasks.json').write_text('[]')
        with self.assertRaises(ValueError):cli.checked(self.run)

    def test_dry_run_never_calls_model(self):
        with patch.object(cli.subprocess,'call',side_effect=AssertionError('execution forbidden')):
            self.assertEqual(cli.main(['collect','--run',str(self.run)]),0)

    def test_feedback_repairs_and_duplicate_refused(self):
        module=self.collector
        reply=SimpleNamespace(content=json.dumps({'code':'from skidl import *'}),output_tokens=5,
                              provider_usage={'completion_tokens':5},served_model='offline-fake',finish_reason='stop',model_io=None)
        replies=[]
        def fake(messages,limit):replies.append((list(messages),limit));return reply
        scores=[{'official':{'status':'completed','passed':False},'task_gate':{'passed':False}},
                {'official':{'status':'completed','passed':True},'task_gate':{'passed':True},'accepted':True}]
        job={'job_id':'unit','task_id':1,'repeat':0}
        with patch.object(module,'HTTPModel',return_value=fake),patch.object(module,'verify',side_effect=scores):
            result=module.episode(job,self.run)
            self.assertEqual(result['state'],'official_pass_pending_curation')
            self.assertEqual(len(replies),2)
            self.assertIn('Verifier feedback',replies[1][0][-1]['content'])
            with self.assertRaises(ValueError):module.episode(job,self.run)

    def test_unverified_stops_without_claiming_success(self):
        module=self.collector
        reply=SimpleNamespace(content=json.dumps({'code':'from skidl import *'}),output_tokens=5,
                              provider_usage={},served_model='offline-fake',finish_reason='stop',model_io=None)
        score={'official':{'status':'completed','passed':True},'task_gate':{'status':'unverified','passed':False},'assessment':'unverified','accepted':False}
        with patch.object(module,'HTTPModel',return_value=lambda messages,limit:reply),patch.object(module,'verify',return_value=score):
            result=module.episode({'job_id':'unknown','task_id':2,'repeat':0},self.run)
        self.assertEqual(result['state'],'needs_spec_review')
        self.assertEqual(len(result['turns']),1)

    def test_total_token_budget_is_enforced(self):
        module=self.collector
        module.P['generation']['max_output_tokens_per_episode']=7
        module.P['generation']['max_completion_tokens_per_call']=5
        limits=[]
        def fake(messages,limit):
            limits.append(limit)
            return SimpleNamespace(content='invalid json',output_tokens=limit,provider_usage={},served_model='offline-fake',finish_reason='length',model_io=None)
        with patch.object(module,'HTTPModel',return_value=fake):
            result=module.episode({'job_id':'budget','task_id':1,'repeat':0},self.run)
        self.assertEqual(limits,[5,2]);self.assertEqual(result['state'],'budget_exhausted')

if __name__=='__main__':unittest.main()

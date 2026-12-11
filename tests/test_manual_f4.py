import json
import unittest
from scripts.experiments.manual_f4.manual_policy import counts,request
from scripts.experiments.manual_f4 import build_manual_f4_request
from harness_self_evo.contracts import Candidate
from harness_self_evo.workflow import build_request
class PolicyTest(unittest.TestCase):
    def test_typed_and_nc(self):
        val=counts('from skidl import *\nn_v=Net("V")\np_U1=Part("test","R")\np_U1["1"] += n_v\np_U1["2"] += NC\n')
        self.assertEqual((val['direct_declared_pin_to_net'],val['typed_name']),(2,2))
    def test_draft_errors(self):
        val=counts('n=Net("V")\nn[1] += signal\nx = n\n')
        self.assertEqual((val['other_wiring'],val['unbound_wiring_names'],val['indirect_assignment']),(1,1,1))
    def test_format(self): self.assertEqual(counts(None),{"parse_error":1})
    def test_matched_prefix_and_budget(self):
        p={"messages":[{"role":r,"content":v} for r,v in [('system','s'),('user',json.dumps({'original_task':{},'component_catalog':{}})),('user',json.dumps({'provided_artifacts':[{'id':k,'content':'/mnt/cfd/private/demo.py' if k=='V2' else '{}'} for k in ['P1','G2','V2','C3']]})),('user','original')]],'max_tokens':11}
        a,b=request(p,'control'),request(p,'manual')
        self.assertEqual(a['messages'][:-1],b['messages'][:-1]);self.assertEqual(a['max_tokens'],b['max_tokens'])
        self.assertNotIn('/mnt/cfd',str(b));self.assertEqual(p['messages'][-1]['content'],'original')
        self.assertEqual(a['messages'][-1]['content'],'original');self.assertIn('direct',b['messages'][-1]['content'])
    def test_rebinding(self):
        self.assertEqual(counts('a=Net("a")\na=Part("test","R")')["rebound"],1)
    def test_native_stages_and_manual_final(self):
        cand=Candidate.from_dict({"skeleton":"plan_then_repair","review":"evidence_bound","context":"all_allowed_ancestors","teaching_style":"concise","notes":{"design":"","review":"","revise":""}})
        task={"task_id":"pcbb:1","public":{"Id":1}};catalog={"components":[]}
        seen={k:{"kind":"verifier" if k=="V2" else "model","content":{} if k=="V2" else "{}"} for k in ("P1","G2","V2","C3")}
        for stage,role,parents in (("P1","plan",[]),("G2","design",["P1"]),("C3","review",["P1","G2","V2"]),("F4","revise",list(seen))):
            args=(cand,task,catalog,stage,role,parents,seen,199)
            original=build_request(*args);expected=request(original,"manual") if stage=="F4" else original
            self.assertEqual(build_manual_f4_request(*args),expected)
if __name__=="__main__":unittest.main()

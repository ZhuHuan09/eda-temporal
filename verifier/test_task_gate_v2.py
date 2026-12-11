import ast
import copy
import unittest
from make_fixtures import specs
from test_gate import snapshot
from task_gate_v2 import check,TASKS
from additional_fixtures import specs as extra

class ConsistencyTests(unittest.TestCase):
    def test_additional_positives_and_essential_deletions(self):
        for t,s in extra.items():
            self.assertEqual(check(t,snapshot(s))['status'],'pass',t)
            # Every non-decoupling passive is an explicitly required function.
            for i,row in enumerate(s):
                if t in {28,43} and row[1]=='C':continue
                changed=copy.deepcopy(s);changed.pop(i)
                self.assertEqual(check(t,snapshot(changed))['status'],'fail',(t,row[0]))
    def test_reference_rc_input_equivalence(self):
        s=copy.deepcopy(extra[33]);s[0][3]['1']='LOCAL_FILTER';s[1][3]['1']='LOCAL_FILTER'
        s.append(['R_FILTER','R','10',{'1':'VIN','2':'LOCAL_FILTER'}])
        self.assertEqual(check(33,snapshot(s))['status'],'pass')
        s[-1][3]['2']='DISCONNECTED'
        self.assertEqual(check(33,snapshot(s))['status'],'fail')

    def test_pilot_positive(self):
        for t,s in specs.items():
            r=check(t,snapshot(s));self.assertEqual(r['status'],'pass',(t,r['errors']))
    def test_all_62_reject_empty(self):
        for t in TASKS:self.assertEqual(check(t,{'components':[]})['status'],'fail',t)
    def test_other_tasks_cannot_pass_by_pilot_substitution(self):
        for t in TASKS:
            if t not in specs:self.assertNotEqual(check(t,snapshot(specs[1]))['status'],'pass',t)
    def test_terminal_rename_equivalence(self):
        for t,s in specs.items():
            ss=snapshot(copy.deepcopy(s))
            for i,c in enumerate(ss['components']):c['ref']='RENAMED'+str(i)
            ss['components'].reverse()
            self.assertEqual(check(t,ss)['status'],'pass',t)
    def test_required_part_mutation(self):
        for t,s in specs.items():
            ss=snapshot(copy.deepcopy(s));ss['components'][0]['part_id']='FAKE'
            self.assertEqual(check(t,ss)['status'],'fail',t)
    def test_semicolon_ast_preserves_calls(self):
        original="from skidl import *; r=Part('test','R',ref='R1'); n=Net('VIN'); r['1']+=n"
        normalized=ast.unparse(ast.parse(original))
        legacy=normalized.replace('from skidl import *','# import stripped')
        self.assertEqual(ast.dump(ast.parse(normalized)).count("id='Part'"),1)
        self.assertEqual(ast.dump(ast.parse(legacy)).count("id='Part'"),1)

if __name__=='__main__':unittest.main()

import copy,unittest
from gate import check,value
from make_fixtures import specs

def snapshot(spec):
    return {'components':[{'ref':ref,'part_id':part,'value':v,'pins':[{'pin_id':n,'net':net} for n,net in pins.items()]} for ref,part,v,pins in spec]}

class GateTests(unittest.TestCase):
    def test_positives(self):
        for t,s in specs.items():self.assertTrue(check(t,snapshot(s))['passed'],t)
    def test_empty(self):
        for t in specs:self.assertFalse(check(t,{'components':[]})['passed'])
    def test_internal_net_invariance(self):
        for t,s in specs.items():
            s=copy.deepcopy(s)
            for c in s:
                for p,n in c[3].items():
                    if n in {'NP','NM','HO_INTERNAL','LO_INTERNAL'}:c[3][p]='arbitrary_'+n
            self.assertTrue(check(t,snapshot(s))['passed'],t)
    def test_scientific_values(self):
        self.assertAlmostEqual(value('1e-7F'),100e-9)
        for v in ['nan','inf','-1','0','1/0','1e999']:self.assertIsNone(value(v))
    def test_all_missing_essential_pins(self):
        for t,pins in {3:[1,2,3,4,5],5:[1,2,3,4],14:list(range(1,9)),37:[1,2,3,4,6,7,8],42:list(range(1,9))}.items():
            for p in pins:
                s=copy.deepcopy(specs[t]);del s[0][3][str(p)]
                self.assertFalse(check(t,snapshot(s))['passed'],(t,p))
    def test_flash_pullups_alternative(self):
        s=copy.deepcopy(specs[42]);s[0][3]['3']='WP';s[0][3]['7']='HOLD'
        s += [['R2','R','10k',{'1':'WP','2':'VDD'}],['R3','R','10k',{'1':'HOLD','2':'VDD'}]]
        self.assertTrue(check(42,snapshot(s))['passed'])
    def test_cannot_replace_task(self):
        for t in specs:
            for other,s in specs.items():
                if t!=other:self.assertFalse(check(t,snapshot(s))['passed'],(t,other))

if __name__=='__main__':unittest.main()

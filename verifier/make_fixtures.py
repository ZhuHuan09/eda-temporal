"""Handwritten acceptance witnesses for ORIGINAL tasks; never SFT data."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parent

def code(spec):
    nets=sorted({n for _,_,_,pins in spec for n in pins.values()})
    names={n:'n'+str(i) for i,n in enumerate(nets)}
    lines=['from skidl import *']+[f'{names[n]} = Net({n!r})' for n in nets]
    for i,(ref,part,val,pins) in enumerate(spec):
        lines.append(f'p{i} = Part("test", {part!r}, ref={ref!r}, value={val!r})')
        for pin,n in pins.items():lines.append(f'p{i}[{str(pin)!r}] += {names[n]}')
    return '\n'.join(lines)+'\n'

def passive(ref,pid,v,a,b):return [ref,pid,v,{'1':a,'2':b}]
specs={
1:[passive('R1','R','567k','VIN','VSENSE'),passive('R2','R','33k','VSENSE','GND')],
3:[['U1','OPA328','OPA328',{'1':'VOUT','2':'GND','3':'NP','4':'NM','5':'VDD'}],passive('R1','R','10k','VINN','NM'),passive('R2','R','5k','NM','VOUT'),passive('R3','R','10k','VINP','NP'),passive('R4','R','5k','NP','VREF'),passive('C1','C','100n','VDD','GND')],
5:[['U1','TLV1117-33','TLV1117-33',{'1':'GND','2':'VOUT','3':'VIN','4':'VOUT'}],passive('C1','C','10u','VIN','GND'),passive('C2','C','10u','VOUT','GND')],
14:[['U1','UCC27211','UCC27211',{'1':'VCC','2':'VB','3':'HO_INTERNAL','4':'VS','5':'PWM_H','6':'PWM_L','7':'GND','8':'LO_INTERNAL'}],passive('C1','C','100n','VCC','GND'),passive('C2','C','100n','VB','VS'),passive('R1','R','10','HO_INTERNAL','HO'),passive('R2','R','10','LO_INTERNAL','LO')],
37:[['U1','SN65HVD230','SN65HVD230',{'1':'TXD','2':'GND','3':'VCC','4':'RXD','6':'CANL','7':'CANH','8':'GND'}],passive('R1','R','120','CANH','CANL'),passive('C1','C','100n','VCC','GND')],
42:[['U1','W25Q64JV','W25Q64JV',{'1':'CS','2':'MISO','3':'VDD','4':'GND','5':'MOSI','6':'SCLK','7':'VDD','8':'VDD'}],passive('R1','R','10k','CS','VDD'),passive('C1','C','100n','VDD','GND')]
}

def main():
    import copy
    out=ROOT/'fixtures';out.mkdir(exist_ok=True)
    cases=[]
    def add(t,name,s,expected,reason):
        p=out/f'p{t}-{name}.py';p.write_text(code(s),encoding='utf-8')
        cases.append(dict(task_id=t,name=name,file='fixtures/'+p.name,expected_gate=expected,reason=reason,source='handwritten_verifier_fixture_not_training_data'))
    for t,s in specs.items():
        add(t,'positive',s,True,'declared canonical supported solution')
        alt=copy.deepcopy(s)
        for i,c in enumerate(alt):c[0]='X'+str(i)
        alt.reverse()
        for c in alt:
            if c[1] in {'R','C'}:c[3]={'1':c[3]['2'],'2':c[3]['1']}
        add(t,'equivalent',alt,True,'reference renaming, component order and passive-pin reversal')
        add(t,'empty',[],False,'empty schematic')
        missing=[c for i,c in enumerate(s) if i!=1] if t==3 else s[:-1]
        add(t,'missing-component',missing,False,'remove required passive branch')
        bad=copy.deepcopy(s)
        if t==1:bad[0][3]['1']='WRONG_INPUT'
        else:bad[0][3][{3:'3',5:'3',14:'5',37:'7',42:'5'}[t]]='WRONG_PORT'
        add(t,'wrong-port',bad,False,'required interface disconnected')
        bad=copy.deepcopy(s)
        for c in bad:
            for n,v in c[3].items():
                if v in {'VIN','VDD','VCC'}:c[3][n]='GND'
        add(t,'power-short',bad,False,'power input shorted to ground')
        bad=copy.deepcopy(s)
        if t==1:bad[0][2]='33k'
        elif t==3:bad[2][2]='20k';bad[4][2]='20k'
        elif t==5:bad[2][2]='1n'
        elif t==14:bad[2][3]['2']='GND'
        elif t==37:bad[1][2]='12k'
        elif t==42:bad[0][3]['7']='GND'
        add(t,'task-specific',bad,False,'wrong ratio/gain/capacitance/bootstrap/termination/HOLD')
        unrelated=specs[37] if t!=37 else specs[5]
        add(t,'unrelated',unrelated,False,'valid different task circuit')
    (ROOT/'cases.json').write_text(json.dumps(cases,indent=2)+'\n',encoding='utf-8')
    print(len(cases),'fixtures generated')

if __name__=='__main__':main()

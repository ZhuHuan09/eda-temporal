"""Task-consistency v0.1. Rules supplement, never replace, official reward."""
import math,re

def value(s):
    s=str(s).strip().replace('Ω','').replace('ohm','').replace('Ohm','')
    m=re.fullmatch(r'((?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)([pnumkKM]?)(?:[FVH])?',s)
    if not m:return None
    v=float(m[1])*{'':1,'p':1e-12,'n':1e-9,'u':1e-6,'m':1e-3,'k':1e3,'K':1e3,'M':1e6}[m[2]]
    return v if math.isfinite(v) and v>0 else None

def check(task,s):
    errors=[];checks=[];cs=s.get('components',[])
    def require(ok,msg):
        checks.append({'name':msg,'passed':bool(ok)})
        if not ok:errors.append(msg)
    def parts(pid):return [c for c in cs if c['part_id']==pid]
    def pin(c,n):
        nets={p.get('net') for p in c.get('pins',[]) if str(p['pin_id'])==str(n)}- {None,'','__NOCONNECT','N/C','NC'}
        return next(iter(nets)) if len(nets)==1 else None
    def edges(pid,a,b):
        if a is None or b is None or a==b:return []
        return [c for c in parts(pid) if {pin(c,1),pin(c,2)}=={a,b}]
    def has(pid,a,b,target=None):
        return any(value(c.get('value')) is not None and (target is None or math.isclose(value(c['value']),target,rel_tol=1e-6)) for c in edges(pid,a,b))
    def device(pid):
        ps=parts(pid);require(len(ps)==1,'exactly one '+pid)
        return ps[0] if len(ps)==1 else None
    def links(c,m):
        for n,net in m.items():require(pin(c,n)==net,f'{c["part_id"]} pin {n} connects {net}')
    require(bool(cs),'nonempty circuit')
    allowed={1:{'R'},3:{'R','C','OPA328'},5:{'R','C','TLV1117-33'},14:{'R','C','UCC27211'},37:{'R','C','SN65HVD230'},42:{'R','C','W25Q64JV'}}
    if task not in allowed:return {'passed':False,'errors':['Unsupported task']}
    require(all(c['part_id'] in allowed[task] for c in cs),'supported task component set (bounded acceptance scope)')
    # Unknown values fail closed; no NaN or arbitrary expressions are accepted.
    for c in cs:
        if c['part_id'] in {'R','C'}:require(value(c.get('value')) is not None,'positive numeric value '+c['ref'])
    if task==1:
        top=edges('R','VIN','VSENSE');bottom=edges('R','VSENSE','GND')
        require(len(parts('R'))==2 and len(top)==1 and len(bottom)==1,'two-resistor divider connectivity')
        if len(top)==len(bottom)==1:
            a,b=value(top[0]['value']),value(bottom[0]['value'])
            require(a is not None and b is not None and abs(60*b/(a+b)-3.3)<=0.033,'divider 60V to 3.3V within declared 1% acceptance tolerance')
    elif task==3:
        c=device('OPA328')
        if c:
            links(c,{1:'VOUT',2:'GND',5:'VDD'})
            minus,plus=pin(c,4),pin(c,3)
            require(minus is not None and plus is not None and minus!=plus,'distinct amplifier inputs')
            rs=[edges('R','VINN',minus),edges('R',minus,'VOUT'),edges('R','VINP',plus),edges('R',plus,'VREF')]
            require(len(parts('R'))==4 and all(len(x)==1 for x in rs),'four-resistor differential amplifier')
            if all(len(x)==1 for x in rs):
                vals=[value(x[0]['value']) for x in rs]
                if all(v is not None for v in vals):
                    a,b,c0,d=vals
                    require(math.isclose(a,c0,rel_tol=1e-6) and math.isclose(b,d,rel_tol=1e-6),'matched resistor pairs')
                    gain=b/a
                    require(gain>0 and 1.65-2*gain>=-1e-9 and 1.65+2*gain<=3+1e-9,'ideal gain output range 0..3V at VREF1.65')
    elif task==5:
        c=device('TLV1117-33')
        if c:links(c,{1:'GND',2:'VOUT',3:'VIN',4:'VOUT'})
        require(has('C','VIN','GND'),'input decoupling')
        require(any((value(x['value']) or 0)>=10e-6*(1-1e-12) for x in edges('C','VOUT','GND')),'output capacitance >=10uF (datasheet)')
    elif task==14:
        c=device('UCC27211')
        if c:
            links(c,{1:'VCC',2:'VB',4:'VS',5:'PWM_H',6:'PWM_L',7:'GND'})
            require(has('C','VB','VS'),'bootstrap capacitor VB-VS')
            require(has('C','VCC','GND'),'driver supply decoupling')
            require(has('R',pin(c,3),'HO') and has('R',pin(c,8),'LO'),'separate series HO/LO gate resistors')
            require(pin(c,3)!=pin(c,8),'separate gate drive outputs')
    elif task==37:
        c=device('SN65HVD230')
        if c:links(c,{1:'TXD',2:'GND',3:'VCC',4:'RXD',6:'CANL',7:'CANH',8:'GND'})
        require(has('R','CANH','CANL',120),'120ohm CAN termination')
        require(has('C','VCC','GND',100e-9),'100nF VCC decoupling')
    elif task==42:
        c=device('W25Q64JV')
        if c:
            links(c,{1:'CS',2:'MISO',4:'GND',5:'MOSI',6:'SCLK',8:'VDD'})
            for n in (3,7):
                net=pin(c,n)
                require(net=='VDD' or has('R',net,'VDD'),f'pin {n} inactive-high via rail or pullup')
        require(has('R','CS','VDD'),'CS pullup')
        require(has('C','VDD','GND'),'flash supply decoupling')
    return {'version':'pcbbench-consistency-0.1','passed':not errors,'errors':errors,'checks':checks,'scope':'bounded structural and ideal-value acceptance; not full electrical signoff'}

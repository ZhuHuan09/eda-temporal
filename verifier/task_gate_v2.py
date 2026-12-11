"""Explicit necessary task constraints. Never equate partial coverage to correctness."""
import collections
import json
from pathlib import Path
import re
from gate import check as pilot_check, value

ROOT=Path(__file__).resolve().parent
TASKS={int(t['Id']):t for t in json.loads((ROOT/'tasks.json').read_text(encoding='utf-8'))}
CATALOG={c['id']:c for c in json.loads((ROOT/'component.json').read_text(encoding='utf-8'))['components']}
NC={None,'','NC','N/C','__NOCONNECT','NOCONNECT'}
PILOT={1,3,5,14,37,42}
# Only these bounded topology contracts have a positive/negative acceptance suite.
# All other tasks receive necessary checks, but passing those is NOT full acceptance.
QUALIFIED=PILOT|{28,33,41,43}
MANUAL={7:'module output ratings versus requested bipolar rails require review',
        13:'input/output voltage fields need interpretation',
        39:'requested crystal versus supplied CP2102N symbol requires review',
        45:'3.3V fixed LDO after 3.3V buck lacks specified dropout headroom',
        58:'watchdog requirement is not established by supplied supervisor symbol',
        65:'MCU SDRAM capability and interface specification require review'}
MINIMUM={8:{'IMW65R015M2H':2},9:{'IMZA65R015M2H':2},10:{'IMT65R033M2H':2},
 11:{'IMLT65R015M2H':2},12:{'BSC052N08NS5':2},17:{'IMZA65R015M2H':2},
 18:{'IMZA65R015M2H':2},19:{'IMZA65R015M2H':4},20:{'IMZA65R015M2H':8},
 21:{'IMZA65R015M2H':2},22:{'IMZA65R015M2H':6},23:{'IMZA65R015M2H':4},
 50:{'UCC5390E':3,'IMZA65R015M2H':6,'INA240A1':2},51:{'ADS7042':4},
 55:{'IMZA65R015M2H':8},62:{'UCC5390E':2,'IMZA65R015M2H':2},
 64:{'UCC5390E':6,'IMZA65R015M2H':6,'INA240A1':3,'MGJ2D121505SC':3}}
# Declared ports must touch a real terminal, not merely a Net(...) declaration.
# Abstract bundled ports are expanded only for tasks which actually declare a bus.
BUS={34:{'TIM','CAN','SPI','GPIO'},35:{'SPI','UART','GPIO'},59:{'ADDR','DATA','DQM'},65:{'GPIO','ADDR','DATA'}}
DIRECT={
 2:('AMC1350',{'7':'OUTP','6':'OUTN'}),4:('ACS37010',{'1':'LINE_IN','7':'ISNS_ISO'}),
 6:('TPS54302',{'3':'VIN'}),13:('UCC27511',{'6':'PWM','1':'VCC'}),
 15:('UCC5390E',{'2':'PWM','1':'VCC1','5':'VCC2','8':'VEE2'}),
 16:('UCC21710',{'10':'PWM','15':'VCC','5':'VDD','8':'VEE','13':'FLT','7':'CLAMP'}),
 28:('INA333',{'3':'VINP','2':'VINN','5':'VREF','6':'VOUT','7':'VDD','4':'GND'}),
 29:('MAX31865',{'12':'SCLK','11':'MOSI','13':'CS','14':'MISO'}),
 30:('AD8495',{'7':'VDD','3':'GND'}),31:('ADS7042',{'2':'SCLK','4':'CS','3':'MISO'}),
 32:('MCP4921',{'2':'CS','3':'SCLK','4':'MOSI','6':'VREF'}),
 33:('REF3033',{'2':'VREF','3':'GND'}),
 38:('SP3485',{'4':'TXD','1':'RXD','2':'DE_RE','3':'DE_RE','6':'A','7':'B','8':'VDD3V3','5':'GND'}),
 39:('CP2102N',{'4':'D+','5':'D-','25':'RXD','26':'TXD'}),
 41:('ADUM1250',{'1':'VDD1','4':'GND1','8':'VDD2','5':'GND2','2':'SDA1','3':'SCL1','7':'SDA2','6':'SCL2'}),
 43:('AT24C256',{'8':'VDD','4':'GND','5':'SDA','6':'SCL','7':'WP'}),
 44:('INA226',{'5':'VDD','6':'GND','3':'SDA','4':'SCL'}),
 54:('BQ25895',{'1':'VBUS','2':'D+','3':'D-','13':'BAT','15':'SYS'}),
 56:('W5500',{'1':'TXN','2':'TXP','5':'RXN','6':'RXP','32':'CS','33':'SCLK','34':'MISO','35':'MOSI'}),
 57:('DRV8825',{'15':'STEP','16':'DIR','8':'VMOT','4':'A1','3':'A2','5':'B1','6':'B2'}),
 58:('TPS3808',{'1':'RESET','5':'SENSE','6':'VDD','2':'GND'})}

def norm(s):return str(s).upper().replace(' ','').replace('~{','').replace('}','')
def net(c,p):
    found={x.get('net') for x in c.get('pins',[]) if str(x.get('pin_id'))==str(p)}-NC
    return next(iter(found)) if len(found)==1 else None
def named(c,n):
    found={x.get('net') for x in c.get('pins',[]) if x.get('pin_name')==n}-NC
    return next(iter(found)) if len(found)==1 else None

def check(task,s):
    if task not in TASKS:return dict(passed=False,status='unknown_task',errors=['unknown original task'])
    t=TASKS[task];cs=(s or {}).get('components',[]);checks=[]
    def req(ok,name,source='original Task / Components / interface fields'):
        checks.append(dict(name=name,passed=bool(ok),source=source))
    def parts(pid):return [c for c in cs if c.get('part_id')==pid]
    def count(pids):return sum(len(parts(p)) for p in pids)
    def edge(c):
        ns={p.get('net') for p in c.get('pins',[])}-NC
        return ns if len(ns)==2 else set()
    def between(pids,a,b):
        return [c for c in cs if c.get('part_id') in pids and a and b and a!=b and edge(c)=={a,b}]
    def resist(a,b):return bool(between({'R'},a,b))
    def cap(a,b):return bool(between({'C','C_film'},a,b))
    def path(a,b,pids={'R'},max_edges=2):
        if a is None or b is None:return False
        seen={a};front={a}
        for _ in range(max_edges):
            nxt=set()
            for c in cs:
                e=edge(c)
                if c.get('part_id') in pids and e & front:nxt|=e
            if b in nxt:return True
            front=nxt-seen;seen|=nxt
        return a==b
    req(bool(cs),'nonempty circuit','execution integrity')
    req(len({c.get('ref') for c in cs})==len(cs),'unique component references','execution integrity')
    required={p.strip():1 for p in t['Components'].split(',')}
    required.update(MINIMUM.get(task,{}))
    # Generic labels not present in the public symbol catalog cannot be certified.
    unresolved=[]
    for pid,n in required.items():
        if pid not in CATALOG:
            unresolved.append('unspecified/missing catalog device '+pid);continue
        req(len(parts(pid))>=n,f'at least {n} required {pid}')
    for c in cs:
        if c.get('part_id') in {'R','C','C_film','L','Inductor_power'}:
            req(value(c.get('value')) is not None,'positive parseable passive value '+str(c.get('ref')),'local finite-value acceptance contract')
    attached={norm(p.get('net')) for c in cs for p in c.get('pins',[]) if p.get('net') not in NC}
    for port in sorted(set(x.strip().strip('"') for field in ['InputNodes','OutputNodes'] for x in t[field].split(','))):
        if port=='EN/FLT':unresolved.append('ambiguous EN/FLT combined interface');continue
        n=norm(port)
        if port in BUS.get(task,set()):
            req(any(a.startswith(n) or (port=='DATA' and a.startswith('DQ')) or (port=='ADDR' and re.fullmatch('A[0-9]+',a)) for a in attached),'connected abstract bus '+port)
        else:req(n in attached,'connected declared port '+port)
    if task in DIRECT:
        pid,mapping=DIRECT[task]
        for pin,port in mapping.items():req(any(norm(net(c,pin))==norm(port) for c in parts(pid)),pid+' pin '+pin+' to '+port)
    # Small validated contracts retained separately; no 56-task whitelist bypass.
    if task in PILOT:
        pilot=pilot_check(task,s or {})
        for x in pilot.get('checks',[]):req(x['passed'],x['name'],'pilot bounded topology/value contract')
    if task in {8,9,10,11,12}:
        req(count({'C','C_film'})>=8,'at least eight decoupling capacitors')
    if task in {13,14,15,16}:
        req(not any(c.get('part_id','').startswith(('IMW','IMZA','IMT','IMLT','BSC','LMG')) for c in cs),'no power MOSFET in driver-only task')
    # Correctly connected half-bridges, not just device counts. Kelvin source is
    # intentionally not merged with power source by this check.
    bridge_count={8:1,9:1,10:1,11:1,12:1,17:1,18:1,19:2,20:4,21:1,22:3,23:2,50:3,55:4,62:1,64:3}
    bridges=[]
    fets=[c for c in cs if c.get('part_id','').startswith(('IMW','IMZA','IMT','IMLT','BSC'))]
    for hi in fets:
        for lo in fets:
            d,sw,g=named(hi,'D'),named(hi,'S'),named(lo,'S')
            if hi is not lo and all([d,sw,g]) and len({d,sw,g})==3 and sw==named(lo,'D'):
                bridges.append((hi,lo,sw,d,g))
    if task in bridge_count:
        req(len({b[2] for b in bridges})>=bridge_count[task],'required distinct half-bridge switching nodes')
        for c in fets:req(named(c,'G') is not None,'connected MOSFET gate '+c['ref'])
    if task in {17,18,19,20,21,22,23,55}:
        drivers=[c for c in cs if c.get('part_id') in {'UCC5390E','UCC21710','UCC27211','UCC27511'}]
        req(bool(drivers),'gate driver present')
        req(bool(parts('MGJ2D121505SC')),'isolated gate supply present (supported topology contract)')
        for f in fets:
            g=named(f,'G')
            branches=[c for c in cs if c.get('part_id')=='R' and g in edge(c)]
            req(len(branches)>=2,'separate turn-on/off resistor branches '+f['ref'])
            outputs=[net(c,p) for c in drivers for p in ({'UCC21710':['4','6'],'UCC5390E':['6'],'UCC27211':['3','8'],'UCC27511':['2','3']}[c['part_id']])]
            req(any(path(o,g,{'R'},2) for o in outputs),'driver to MOSFET gate resistor path '+f['ref'])
    if task in {17,18,62}:
        req(any(between({'L','Inductor_power'},b[2],'VOUT' if task!=18 else 'VIN') for b in bridges),'buck/boost inductor connected to switching node and declared rail')
    if task==19:req(any(between({'L','Inductor_power'},a[2],b[2]) for a in bridges for b in bridges if a[2]!=b[2]),'inductor between distinct bridge switch nodes')
    if task in {20,21,55}:
        req(count({'C_film','C'})>=1 and count({'L','Inductor_power'})>=1,'blocking/resonant capacitor and series inductor present')
        unresolved.append('resonant/DAB primary series path and transformer port semantics need full topology review')
    if task==24:
        req(bool(between({'Inductor_power','L'},'VBUS_IN','VBUS_FILT')),'pi filter series inductor')
        req(cap('VBUS_IN','PGND') and cap('VBUS_FILT','PGND'),'pi filter input/output shunt capacitors')
        req(bool(parts('R')),'damping resistor present')
    if task==26:
        req(bool(parts('NTC')) and bool(parts('R')) and bool(parts('C')),'NTC pullup and RC components')
        req(path('VDD','TEMP_ADC',{'R'}) and path('TEMP_ADC','GND',{'NTC','R'}) and cap('TEMP_ADC','GND'),'NTC divider/filter connectivity')
    if task==28:
        req(any(resist(net(c,1),net(c,8)) for c in parts('INA333')),'instrumentation gain-setting resistor')
    if task==29:
        req(any(resist(net(c,2),net(c,3)) for c in parts('MAX31865')),'RTD reference resistor between reference pins')
        req(bool(parts('C')),'RTD filter capacitor present')
    if task==31:
        req(any(path('AIN',net(c,6),{'R'}) and cap(net(c,6),'GND') for c in parts('ADS7042')),'ADC input RC path')
    if task==33:
        req(any(path('VIN',net(c,1),{'R'},2) and cap(net(c,1),'GND') for c in parts('REF3033')),'reference input rail or RC filter with local decoupling')
        req(cap('VREF','GND'),'reference output decoupling')
    if task==36:
        req(bool(parts('Crystal')) and count({'C'})>=2 and bool(parts('R')),'crystal, two load capacitors and series resistor')
    if task==38:
        req(resist('A','B'),'RS485 differential termination')
        req(resist('A','VDD3V3') or resist('B','VDD3V3'),'RS485 high bus bias')
        req(resist('A','GND') or resist('B','GND'),'RS485 low bus bias')
    if task in {40,41,46,51}:
        for c in cs:
            if c.get('part_id') in {'ISO7741','ADUM1250'}:
                m={'ISO7741':(1,8,16,9),'ADUM1250':(1,4,8,5)}[c['part_id']]
                v1,g1,v2,g2=[net(c,p) for p in m]
                req(all([v1,g1,v2,g2]) and g1!=g2,'distinct powered isolation domains '+c['ref'])
                req(cap(v1,g1) and cap(v2,g2),'both-side isolation decoupling '+c['ref'])
    if task==41:
        for signal,rail in [('SDA1','VDD1'),('SCL1','VDD1'),('SDA2','VDD2'),('SCL2','VDD2')]:req(resist(signal,rail),'I2C pullup '+signal)
    if task==43:
        req(resist('SDA','VDD') and resist('SCL','VDD'),'EEPROM I2C pullups')
        for c in parts('AT24C256'):
            for p in (1,2,3):req(net(c,p) is not None,'EEPROM address configuration '+str(p))
    if task==44:req(resist('VBUS+','VBUS-'),'high-side shunt between declared sense ports')
    if task in {34,35,50,52,55,62,64,65}:
        for c in parts('STM32F103C8T6'):
            for p in (8,9,23,24,35,36,47,48):req(net(c,p) is not None,'MCU supply terminal '+str(p))
            for p in (7,44):req(net(c,p) is not None,'MCU reset/BOOT terminal '+str(p))
    if task in {59,65}:
        for c in parts('W9825G6KH'):
            dq=[p for p in c.get('pins',[]) if re.fullmatch('DQ[0-9]+',p.get('pin_name',''))]
            req(len(dq)==16 and all(p.get('net') not in NC for p in dq),'16 SDRAM data terminals connected')
            req(len({p.get('net') for p in dq})==16,'SDRAM data terminals not shorted together')
    if task in MANUAL:unresolved.append(MANUAL[task])
    if task not in QUALIFIED:unresolved.append('necessary checks only: full per-task functional acceptance not validated by independent positive/negative designs')
    errors=[c['name'] for c in checks if not c['passed']]
    status='fail' if errors else ('unverified' if unresolved else 'pass')
    return dict(version='pcbbench-task-consistency-0.2.1',status=status,passed=status=='pass',
                necessary_checks_passed=not errors,errors=errors,checks=checks,unverified_requirements=unresolved,
                scope='bounded schematic/static task checks; no transient/PVT or physical signoff')

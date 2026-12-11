"""Handwritten static acceptance probes; never teacher or training data."""
specs={
28:[['U1','INA333','INA333',{'1':'RG1','2':'VINN','3':'VINP','4':'GND','5':'VREF','6':'VOUT','7':'VDD','8':'RG2'}],
    ['R1','R','10k',{'1':'RG1','2':'RG2'}],['C1','C','100n',{'1':'VDD','2':'GND'}]],
33:[['U1','REF3033','REF3033',{'1':'VIN','2':'VREF','3':'GND'}],
    ['C1','C','100n',{'1':'VIN','2':'GND'}],['C2','C','1u',{'1':'VREF','2':'GND'}]],
41:[['U1','ADUM1250','ADUM1250',{'1':'VDD1','2':'SDA1','3':'SCL1','4':'GND1','5':'GND2','6':'SCL2','7':'SDA2','8':'VDD2'}],
    ['C1','C','100n',{'1':'VDD1','2':'GND1'}],['C2','C','100n',{'1':'VDD2','2':'GND2'}],
    ['R1','R','4.7k',{'1':'SDA1','2':'VDD1'}],['R2','R','4.7k',{'1':'SCL1','2':'VDD1'}],
    ['R3','R','4.7k',{'1':'SDA2','2':'VDD2'}],['R4','R','4.7k',{'1':'SCL2','2':'VDD2'}]],
43:[['U1','AT24C256','AT24C256',{'1':'GND','2':'GND','3':'GND','4':'GND','5':'SDA','6':'SCL','7':'WP','8':'VDD'}],
    ['C1','C','100n',{'1':'VDD','2':'GND'}],['R1','R','4.7k',{'1':'SDA','2':'VDD'}],['R2','R','4.7k',{'1':'SCL','2':'VDD'}]]}

def code(spec):
    names=sorted({n for row in spec for n in row[3].values()});lines=['from skidl import *']
    for i,n in enumerate(names):lines.append(f'n{i}=Net({n!r})')
    for i,(ref,pid,v,pins) in enumerate(spec):
        lines.append(f'p{i}=Part("test",{pid!r},ref={ref!r},value={v!r})')
        for pin,n in pins.items():lines.append(f'p{i}[{pin!r}]+=n{names.index(n)}')
    return '\n'.join(lines)+'\n'

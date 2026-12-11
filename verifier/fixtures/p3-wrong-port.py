from skidl import *
n0 = Net('GND')
n1 = Net('NM')
n2 = Net('NP')
n3 = Net('VDD')
n4 = Net('VINN')
n5 = Net('VINP')
n6 = Net('VOUT')
n7 = Net('VREF')
n8 = Net('WRONG_PORT')
p0 = Part("test", 'OPA328', ref='U1', value='OPA328')
p0['1'] += n6
p0['2'] += n0
p0['3'] += n8
p0['4'] += n1
p0['5'] += n3
p1 = Part("test", 'R', ref='R1', value='10k')
p1['1'] += n4
p1['2'] += n1
p2 = Part("test", 'R', ref='R2', value='5k')
p2['1'] += n1
p2['2'] += n6
p3 = Part("test", 'R', ref='R3', value='10k')
p3['1'] += n5
p3['2'] += n2
p4 = Part("test", 'R', ref='R4', value='5k')
p4['1'] += n2
p4['2'] += n7
p5 = Part("test", 'C', ref='C1', value='100n')
p5['1'] += n3
p5['2'] += n0

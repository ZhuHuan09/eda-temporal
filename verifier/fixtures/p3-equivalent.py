from skidl import *
n0 = Net('GND')
n1 = Net('NM')
n2 = Net('NP')
n3 = Net('VDD')
n4 = Net('VINN')
n5 = Net('VINP')
n6 = Net('VOUT')
n7 = Net('VREF')
p0 = Part("test", 'C', ref='X5', value='100n')
p0['1'] += n0
p0['2'] += n3
p1 = Part("test", 'R', ref='X4', value='5k')
p1['1'] += n7
p1['2'] += n2
p2 = Part("test", 'R', ref='X3', value='10k')
p2['1'] += n2
p2['2'] += n5
p3 = Part("test", 'R', ref='X2', value='5k')
p3['1'] += n6
p3['2'] += n1
p4 = Part("test", 'R', ref='X1', value='10k')
p4['1'] += n1
p4['2'] += n4
p5 = Part("test", 'OPA328', ref='X0', value='OPA328')
p5['1'] += n6
p5['2'] += n0
p5['3'] += n2
p5['4'] += n1
p5['5'] += n3

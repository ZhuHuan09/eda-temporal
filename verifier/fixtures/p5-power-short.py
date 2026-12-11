from skidl import *
n0 = Net('GND')
n1 = Net('VOUT')
p0 = Part("test", 'TLV1117-33', ref='U1', value='TLV1117-33')
p0['1'] += n0
p0['2'] += n1
p0['3'] += n0
p0['4'] += n1
p1 = Part("test", 'C', ref='C1', value='10u')
p1['1'] += n0
p1['2'] += n0
p2 = Part("test", 'C', ref='C2', value='10u')
p2['1'] += n1
p2['2'] += n0

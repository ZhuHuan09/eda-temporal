from skidl import *
n0 = Net('GND')
n1 = Net('VIN')
n2 = Net('VOUT')
n3 = Net('WRONG_PORT')
p0 = Part("test", 'TLV1117-33', ref='U1', value='TLV1117-33')
p0['1'] += n0
p0['2'] += n2
p0['3'] += n3
p0['4'] += n2
p1 = Part("test", 'C', ref='C1', value='10u')
p1['1'] += n1
p1['2'] += n0
p2 = Part("test", 'C', ref='C2', value='10u')
p2['1'] += n2
p2['2'] += n0

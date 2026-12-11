from skidl import *
n0 = Net('GND')
n1 = Net('VIN')
n2 = Net('VOUT')
p0 = Part("test", 'C', ref='X2', value='10u')
p0['1'] += n0
p0['2'] += n2
p1 = Part("test", 'C', ref='X1', value='10u')
p1['1'] += n0
p1['2'] += n1
p2 = Part("test", 'TLV1117-33', ref='X0', value='TLV1117-33')
p2['1'] += n0
p2['2'] += n2
p2['3'] += n1
p2['4'] += n2

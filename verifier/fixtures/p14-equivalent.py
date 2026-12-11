from skidl import *
n0 = Net('GND')
n1 = Net('HO')
n2 = Net('HO_INTERNAL')
n3 = Net('LO')
n4 = Net('LO_INTERNAL')
n5 = Net('PWM_H')
n6 = Net('PWM_L')
n7 = Net('VB')
n8 = Net('VCC')
n9 = Net('VS')
p0 = Part("test", 'R', ref='X4', value='10')
p0['1'] += n3
p0['2'] += n4
p1 = Part("test", 'R', ref='X3', value='10')
p1['1'] += n1
p1['2'] += n2
p2 = Part("test", 'C', ref='X2', value='100n')
p2['1'] += n9
p2['2'] += n7
p3 = Part("test", 'C', ref='X1', value='100n')
p3['1'] += n0
p3['2'] += n8
p4 = Part("test", 'UCC27211', ref='X0', value='UCC27211')
p4['1'] += n8
p4['2'] += n7
p4['3'] += n2
p4['4'] += n9
p4['5'] += n5
p4['6'] += n6
p4['7'] += n0
p4['8'] += n4

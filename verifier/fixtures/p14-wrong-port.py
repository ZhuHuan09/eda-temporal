from skidl import *
n0 = Net('GND')
n1 = Net('HO')
n2 = Net('HO_INTERNAL')
n3 = Net('LO')
n4 = Net('LO_INTERNAL')
n5 = Net('PWM_L')
n6 = Net('VB')
n7 = Net('VCC')
n8 = Net('VS')
n9 = Net('WRONG_PORT')
p0 = Part("test", 'UCC27211', ref='U1', value='UCC27211')
p0['1'] += n7
p0['2'] += n6
p0['3'] += n2
p0['4'] += n8
p0['5'] += n9
p0['6'] += n5
p0['7'] += n0
p0['8'] += n4
p1 = Part("test", 'C', ref='C1', value='100n')
p1['1'] += n7
p1['2'] += n0
p2 = Part("test", 'C', ref='C2', value='100n')
p2['1'] += n6
p2['2'] += n8
p3 = Part("test", 'R', ref='R1', value='10')
p3['1'] += n2
p3['2'] += n1
p4 = Part("test", 'R', ref='R2', value='10')
p4['1'] += n4
p4['2'] += n3

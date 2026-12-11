from skidl import *
n0 = Net('CANH')
n1 = Net('CANL')
n2 = Net('GND')
n3 = Net('RXD')
n4 = Net('TXD')
n5 = Net('VCC')
p0 = Part("test", 'C', ref='X2', value='100n')
p0['1'] += n2
p0['2'] += n5
p1 = Part("test", 'R', ref='X1', value='120')
p1['1'] += n1
p1['2'] += n0
p2 = Part("test", 'SN65HVD230', ref='X0', value='SN65HVD230')
p2['1'] += n4
p2['2'] += n2
p2['3'] += n5
p2['4'] += n3
p2['6'] += n1
p2['7'] += n0
p2['8'] += n2

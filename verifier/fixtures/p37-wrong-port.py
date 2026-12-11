from skidl import *
n0 = Net('CANH')
n1 = Net('CANL')
n2 = Net('GND')
n3 = Net('RXD')
n4 = Net('TXD')
n5 = Net('VCC')
n6 = Net('WRONG_PORT')
p0 = Part("test", 'SN65HVD230', ref='U1', value='SN65HVD230')
p0['1'] += n4
p0['2'] += n2
p0['3'] += n5
p0['4'] += n3
p0['6'] += n1
p0['7'] += n6
p0['8'] += n2
p1 = Part("test", 'R', ref='R1', value='120')
p1['1'] += n0
p1['2'] += n1
p2 = Part("test", 'C', ref='C1', value='100n')
p2['1'] += n5
p2['2'] += n2

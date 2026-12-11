from skidl import *
n0 = Net('GND')
n1 = Net('VIN')
n2 = Net('VSENSE')
p0 = Part("test", 'R', ref='R1', value='567k')
p0['1'] += n1
p0['2'] += n2
p1 = Part("test", 'R', ref='R2', value='33k')
p1['1'] += n2
p1['2'] += n0

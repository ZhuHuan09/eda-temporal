from skidl import *
n0 = Net('VIN')
n1 = Net('VSENSE')
p0 = Part("test", 'R', ref='R1', value='567k')
p0['1'] += n0
p0['2'] += n1

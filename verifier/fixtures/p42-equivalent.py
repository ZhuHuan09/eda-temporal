from skidl import *
n0 = Net('CS')
n1 = Net('GND')
n2 = Net('MISO')
n3 = Net('MOSI')
n4 = Net('SCLK')
n5 = Net('VDD')
p0 = Part("test", 'C', ref='X2', value='100n')
p0['1'] += n1
p0['2'] += n5
p1 = Part("test", 'R', ref='X1', value='10k')
p1['1'] += n5
p1['2'] += n0
p2 = Part("test", 'W25Q64JV', ref='X0', value='W25Q64JV')
p2['1'] += n0
p2['2'] += n2
p2['3'] += n5
p2['4'] += n1
p2['5'] += n3
p2['6'] += n4
p2['7'] += n5
p2['8'] += n5

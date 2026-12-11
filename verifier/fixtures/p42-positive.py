from skidl import *
n0 = Net('CS')
n1 = Net('GND')
n2 = Net('MISO')
n3 = Net('MOSI')
n4 = Net('SCLK')
n5 = Net('VDD')
p0 = Part("test", 'W25Q64JV', ref='U1', value='W25Q64JV')
p0['1'] += n0
p0['2'] += n2
p0['3'] += n5
p0['4'] += n1
p0['5'] += n3
p0['6'] += n4
p0['7'] += n5
p0['8'] += n5
p1 = Part("test", 'R', ref='R1', value='10k')
p1['1'] += n0
p1['2'] += n5
p2 = Part("test", 'C', ref='C1', value='100n')
p2['1'] += n5
p2['2'] += n1

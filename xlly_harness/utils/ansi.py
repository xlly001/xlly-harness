"""ANSI 颜色常量。"""
ESC = chr(27)
RST = ESC + "[0m"
BOLD = ESC + "[1m"
DIM = ESC + "[2m"

def c256(n):
    return f"{ESC}[38;5;{n}m"

def rgb(r, g, b):
    return f"{ESC}[38;2;{r};{g};{b}m"

# 常用色
RED = c256(196)
GRN = c256(46)
YEL = c256(226)
ORG = c256(208)
PUR = c256(135)
CYA = c256(51)
GREY = c256(244)
WHITE = c256(231)

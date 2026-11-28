# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared Bulge / Taper / Shear math for nodes, guides and layer evaluation.
Strength is signed: Bulge +1 doubles the middle cross-section; Taper +1
closes the top; Shear +1 shifts the top by one cage length. Fillet smooths
profile transitions; it is not a topology bevel. Source geometry stays intact.
"""
import math

class Numeric:
    def math(self,op,a,b=None):
        if op=='ADD':return a+b
        if op=='SUBTRACT':return a-b
        if op=='MULTIPLY':return a*b
        if op=='DIVIDE':return a/b if abs(b)>1e-12 else 0.0
        if op=='MAXIMUM':return max(a,b)
        if op=='MINIMUM':return min(a,b)
        if op=='ABSOLUTE':return abs(a)
        if op=='COSINE':return math.cos(a)
        if op=='SINE':return math.sin(a)
        raise ValueError(op)

def mix(g,a,b,f):
    return g.math('ADD',a,g.math('MULTIPLY',g.math('SUBTRACT',b,a),f))

def smooth(g,t):
    return g.math('MULTIPLY',g.math('MULTIPLY',t,t),g.math('SUBTRACT',3,g.math('MULTIPLY',2,t)))

def deform(g,kind,x,y,z,length,strength,curvature,fillet,direction,limited):
    t=g.math('DIVIDE',z,length)
    bounded=g.math('MINIMUM',g.math('MAXIMUM',t,0),1)
    t=mix(g,t,bounded,limited)
    if kind=='BULGE':
        linear=g.math('SUBTRACT',1,g.math('ABSOLUTE',g.math('SUBTRACT',g.math('MULTIPLY',2,t),1)))
        curved=g.math('MULTIPLY',4,g.math('MULTIPLY',t,g.math('SUBTRACT',1,t)))
        profile=mix(g,linear,curved,curvature)
        profile=mix(g,profile,smooth(g,profile),fillet)
        factor=g.math('ADD',1,g.math('MULTIPLY',strength,profile))
        return g.math('MULTIPLY',x,factor),g.math('MULTIPLY',y,factor),z
    progress=g.math('ADD',t,g.math('MULTIPLY',curvature,g.math('MULTIPLY',t,g.math('SUBTRACT',1,t))))
    progress=mix(g,progress,smooth(g,progress),fillet)
    if kind=='TAPER':
        factor=g.math('SUBTRACT',1,g.math('MULTIPLY',strength,progress))
        return g.math('MULTIPLY',x,factor),g.math('MULTIPLY',y,factor),z
    offset=g.math('MULTIPLY',g.math('MULTIPLY',strength,length),progress)
    return (g.math('ADD',x,g.math('MULTIPLY',offset,g.math('COSINE',direction))),
            g.math('ADD',y,g.math('MULTIPLY',offset,g.math('SINE',direction))),z)

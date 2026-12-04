# SPDX-License-Identifier: GPL-3.0-or-later
"""Studio Fields icon set - single source of truth for the launcher and menu PNGs.
Drawn on a 24-unit grid (y-down, like SVG), 2-unit padding, 1.75 stroke, round caps.
Primitives: P polyline, C circle, E ellipse, D filled dot, A arc (degrees), B cubic bezier,
S spiral, W twisted strand. Mirrors the 'Studio Fields Icons' design canvas.
"""
import math

def P(*pts, closed=False): return ('p', list(pts), closed)
def C(cx, cy, r): return ('c', cx, cy, r)
def E(cx, cy, rx, ry): return ('e', cx, cy, rx, ry)
def D(cx, cy): return ('d', cx, cy)
def A(cx, cy, r, a0, a1): return ('a', cx, cy, r, a0, a1)
def B(p0, p1, p2, p3): return ('b', p0, p1, p2, p3)
def L(a, b): return B(a, a, b, b)

def rrect(x, y, w, h, r):
    return [L((x+r, y), (x+w-r, y)), A(x+w-r, y+r, r, -90, 0), L((x+w, y+r), (x+w, y+h-r)), A(x+w-r, y+h-r, r, 0, 90),
            L((x+w-r, y+h), (x+r, y+h)), A(x+r, y+h-r, r, 90, 180), L((x, y+h-r), (x, y+r)), A(x+r, y+r, r, 180, 270)]

def hexagon(cx, cy, r):
    return P(*[(cx+r*math.cos(math.radians(60*i+30)), cy+r*math.sin(math.radians(60*i+30))) for i in range(6)], closed=True)

def head(x, y, ang, s=2.6):
    a = math.radians(ang)
    return P((x-s*math.cos(a-.7), y-s*math.sin(a-.7)), (x, y), (x-s*math.cos(a+.7), y-s*math.sin(a+.7)))

ICONS = {
    # groups
    'CLONER': rrect(3, 3, 7.5, 7.5, 1.5)+rrect(13.5, 3, 7.5, 7.5, 1.5)+rrect(3, 13.5, 7.5, 7.5, 1.5)+rrect(13.5, 13.5, 7.5, 7.5, 1.5),
    'FIELDS': [C(12, 12, 9), C(12, 12, 5), D(12, 12)],
    'DEFORMERS': rrect(3, 3, 18, 18, 2.5)+[B((3, 12), (8, 7), (16, 17), (21, 12)), B((12, 3), (7, 8), (17, 16), (12, 21))],
    'EFFECTS': [P((10, 3), (11.6, 8.4), (17, 10), (11.6, 11.6), (10, 17), (8.4, 11.6), (3, 10), (8.4, 8.4), closed=True),
                P((18, 14), (18.8, 16.2), (21, 17), (18.8, 17.8), (18, 20), (17.2, 17.8), (15, 17), (17.2, 16.2), closed=True)],
    'CURVES': [B((3.5, 19), (5, 6), (19, 18), (20.5, 5)), P((3.5, 19), (8.5, 19)), P((20.5, 5), (15.5, 5)), C(9.5, 19, 1.4), C(14.5, 5, 1.4)],
    # fields
    'BOX': [P((12, 2.8), (20, 7.2), (20, 16.8), (12, 21.2), (4, 16.8), (4, 7.2), closed=True), P((4, 7.2), (12, 11.6), (20, 7.2)), P((12, 11.6), (12, 21.2))],
    'SPHERE': [C(12, 12, 9), E(12, 12, 9, 3.2), E(12, 12, 3.6, 9)],
    'LINEAR': [P((4, 20.5), (20, 20.5)), P((5.5, 17.5), (5.5, 4)), P((10, 17.5), (10, 8)), P((14.5, 17.5), (14.5, 12)), P((19, 17.5), (19, 15.5))],
    'PLANE': [P((2.5, 15), (12, 10.5), (21.5, 15), (12, 19.5), closed=True), P((12, 15), (12, 3.5)), head(12, 3.5, -90)],
    'NOISE': [B((3, y), (7, y-4), (9, y+4), (12, y)) for y in (7, 12, 17)]+[B((12, y), (15, y-4), (17, y+4), (21, y)) for y in (7, 12, 17)],
    'RANDOM': rrect(3.5, 3.5, 17, 17, 3.5)+[D(8.25, 8.25), D(15.75, 8.25), D(12, 12), D(8.25, 15.75), D(15.75, 15.75)],
    'ATTRIBUTE': [P((3, 4.5), (11.5, 4.5), (20.5, 13.5), (13.5, 20.5), (3, 10), closed=True), C(7.8, 9.3, 1.5)],
    # cloners
    'C_LINEAR': [C(5, 12, 2.6), C(12, 12, 2.6), C(19, 12, 2.6)],
    'C_RADIAL': [C(12+7.5*math.cos(math.radians(60*i-90)), 12+7.5*math.sin(math.radians(60*i-90)), 2) for i in range(6)]+[D(12, 12)],
    'C_GRID': [C(5+7*i, 5+7*j, 1.9) for j in range(3) for i in range(3)],
    'C_HONEYCOMB': [hexagon(7.4, 8.6, 4.4), hexagon(15, 8.6, 4.4), hexagon(11.2, 15.2, 4.4)],
    'C_FRACTURE': [P((3, 3), (12.5, 3), (10, 10.5), (3, 9), closed=True), P((14.5, 3), (21, 3), (21, 11.5), (12.2, 10.2), closed=True),
                   P((3, 11), (9.4, 12.4), (11, 21), (3, 21), closed=True), P((11.6, 12.2), (21, 13.6), (21, 21), (13, 21), closed=True)],
    'C_CURVE': [B((3, 19), (6, 4), (18, 20), (21, 5)), C(4.6, 15.2, 1.9), C(9.4, 11.6, 1.9), C(14.6, 12.4, 1.9), C(19.4, 8.8, 1.9)],
    # curves
    'DYNACURVE': [B((3, 20), (10, 20), (7, 4.5), (13, 4.5)), B((13, 4.5), (19, 4.5), (19, 14), (13.5, 14)), B((13.5, 14), (9, 14), (11, 19.5), (18.5, 19.5)), C(20.5, 19.5, 1.4)],
    # effects + forces
    'E_DISSOLVE': [P((12, 3.5), (5, 3.5)), A(5, 5, 1.5, 270, 180), P((3.5, 5), (3.5, 19)), A(5, 19, 1.5, 180, 90), P((5, 20.5), (12, 20.5)), P((12, 3.5), (12, 20.5)),
                   D(15.5, 6), D(15.5, 12), D(15.5, 18), D(19, 9), D(19, 15), D(21.5, 4.5), D(21.5, 19.5)],
    'E_PARTICLES': [C(6, 18, 2.5), C(13, 11, 1.8), C(18.5, 5.5, 1.2), P((3, 11), (6.5, 7.5)), P((9.5, 20.5), (13.5, 16.5)), P((15, 18), (19, 14)), P((10, 4), (12.5, 1.5))],
    'E_WEIGHTMAP': [B((12, 3), (12, 3), (5, 10.5), (5, 14.5)), B((5, 14.5), (5, 18.5), (8.2, 21), (12, 21)), B((12, 21), (15.8, 21), (19, 18.5), (19, 14.5)),
                    B((19, 14.5), (19, 10.5), (12, 3), (12, 3)), A(12, 14.5, 3.7, 180, 90)],
    'F_WIND': [P((3, 9), (15, 9)), A(15, 6, 3, 90, -180), P((3, 14), (17.5, 14)), A(17.5, 17.2, 3.2, -90, 180), P((5, 19), (10, 19))],
    'F_PUSH': [D(12, 12), C(12, 12, 3.5), P((12, 6), (12, 2.5)), head(12, 2.5, -90, 2.2), P((12, 18), (12, 21.5)), head(12, 21.5, 90, 2.2),
               P((6, 12), (2.5, 12)), head(2.5, 12, 180, 2.2), P((18, 12), (21.5, 12)), head(21.5, 12, 0, 2.2)],
    'F_TURBULENCE': [('s', 12, 12, .9, 9.2, 2.3)],
    # deformers
    'D_BEND': [P((10, 21), (4, 21), (4, 13)), A(13, 13, 9, 180, 270), P((13, 4), (21, 4), (21, 10), (13, 10)), A(13, 13, 3, 270, 180), P((10, 13), (10, 21))],
    'D_TWIST': [('w', 12, 3, 21, 6, 0), ('w', 12, 3, 21, 6, 180), P((6, 3), (18, 3)), P((6, 21), (18, 21))],
    'D_BULGE': [B((7, 3), (2, 8), (2, 16), (7, 21)), B((17, 3), (22, 8), (22, 16), (17, 21)), P((7, 3), (17, 3)), P((7, 21), (17, 21)),
                P((9, 12), (15, 12)), head(9, 12, 180, 2), head(15, 12, 0, 2)],
    'D_TAPER': [P((9, 3), (15, 3), (20.5, 21), (3.5, 21), closed=True), P((12, 3), (12, 21))],
    'D_SHEAR': [P((3, 21), (9, 7), (21, 7), (15, 21), closed=True), P((10, 3), (20, 3)), head(20, 3, 0, 2.2)],
    'CONFORM': [C(12, 15, 5), P((3.5, 21), (3.5, 15)), A(12, 15, 8.5, 180, 360), P((20.5, 15), (20.5, 21))],
    # physics
    'PHYSICS': [C(12, 9.5, 5.5), P((3.5, 20.5), (20.5, 20.5)), P((4.5, 6), (7, 7.5)), P((3.5, 10.5), (6, 10.5))],
    'P_DYNAMICS': [C(7.8, 15.6, 4.2), C(16.2, 15.6, 4.2), C(12, 7.6, 4.2)],
    'P_SOFTBODY': [E(12, 15.5, 8.5, 4.6), P((2.5, 20.6), (21.5, 20.6)), P((12, 3), (12, 7)), head(12, 7, 90, 2.2)],
    'P_CLOTH': [P((4, 4.5), (20, 4.5)), B((4, 4.5), (5.5, 10), (3, 15), (5, 20)), B((20, 4.5), (18.5, 10), (21, 15), (19, 20)), B((5, 20), (9, 17.5), (15, 22.5), (19, 20))],
    'P_POP': [C(12, 12, 3.6)]+[P((12+6*math.cos(math.radians(a)), 12+6*math.sin(math.radians(a))), (12+9*math.cos(math.radians(a)), 12+9*math.sin(math.radians(a)))) for a in range(0, 360, 45)],
    # effectors
    'EFFECTORS': [C(12, 12, 3.2), P((12, 2.5), (12, 6.5)), P((12, 17.5), (12, 21.5)), P((2.5, 12), (6.5, 12)), P((17.5, 12), (21.5, 12)),
                  P((5.3, 5.3), (8, 8)), P((16, 16), (18.7, 18.7)), P((5.3, 18.7), (8, 16)), P((16, 8), (18.7, 5.3))],
    'X_PLAIN': rrect(4, 4, 16, 16, 2.5)+[P((12, 16), (12, 7.5)), head(12, 7.5, -90, 2.6)],
    'X_RANDOM': rrect(3.5, 3.5, 17, 17, 3.5)+[D(8, 8), D(16, 8), D(12, 12), D(8, 16), D(16, 16)],
    'X_STEP': [P((3, 20.5), (7.5, 20.5), (7.5, 16), (12, 16), (12, 11.5), (16.5, 11.5), (16.5, 7), (21, 7), (21, 3.5))],
    'X_TARGET': [C(12, 12, 9), C(12, 12, 5), D(12, 12), P((12, 1.5), (12, 5)), P((12, 19), (12, 22.5)), P((1.5, 12), (5, 12)), P((19, 12), (22.5, 12))],
    'X_FORMULA': [B((2.5, 12), (6, 2), (9, 2), (12, 12)), B((12, 12), (15, 22), (18, 22), (21.5, 12)), P((2.5, 20.5), (21.5, 20.5))],
    # tools (cloner layers)
    'TOOLS': [P((3, 6), (7, 6)), C(9, 6, 2), P((11, 6), (21, 6)), P((3, 12), (13, 12)), C(15, 12, 2), P((17, 12), (21, 12)),
              P((3, 18), (5, 18)), C(7, 18, 2), P((9, 18), (21, 18))],
    'T_TRANSFORM': rrect(9, 9, 6, 6, 1.2)+[P((12, 6.5), (12, 2.5)), head(12, 2.5, -90, 2.2), P((12, 17.5), (12, 21.5)), head(12, 21.5, 90, 2.2),
                   P((6.5, 12), (2.5, 12)), head(2.5, 12, 180, 2.2), P((17.5, 12), (21.5, 12)), head(21.5, 12, 0, 2.2)],
    'T_MORPH': rrect(3, 3, 8, 8, 1.5)+[C(17, 7, 4), B((7, 13.5), (7, 20.5), (17, 20.5), (17, 13.5)), head(17, 13.5, -90, 2.2)],
    'T_COLOR': [C(12, 12, 9), P((12, 3), (12, 21)), D(15.5, 7.5), D(17.5, 12), D(15.5, 16.5)],
    'T_TRACK': [C(16, 8, 4.5), D(16, 8), P((3.5, 20.5), (11, 13)), head(11, 13, -45, 3.6)],
    'T_GROW': rrect(2.5, 16.5, 4, 4, .8)+rrect(8, 10.5, 6.5, 6.5, 1.2)+rrect(14, 3, 7.5, 7.5, 1.5),
    'T_POSEMORPH': [P((3, 19.5), (21, 19.5)), B((3, 19.5), (8, 19.5), (9, 5), (12, 5)), B((12, 5), (15, 5), (16, 19.5), (21, 19.5)),
                    B((5.5, 19.5), (9, 19.5), (10, 13), (12, 13)), B((12, 13), (14, 13), (15, 19.5), (18.5, 19.5))],
    # particles: emitters (pink) and modifiers (amber for motion, pink for contact and look)
    'EM_OBJECT': rrect(3, 11, 10, 10, 1.5)+[D(16.5, 8.5), D(19.5, 4.5), D(17.5, 13.5), D(21, 9.5), D(13.5, 4.5)],
    'EM_POINT': [C(6, 18, 1.8), P((8, 16), (13.5, 10.5)), P((7, 15.2), (9, 8)), P((9, 17), (16.5, 14)), D(15.5, 8.5), D(9.6, 5.6), D(19, 13)],
    'EM_DISC': [E(12, 17.5, 9, 3.2), D(7.5, 11.5), D(12, 9), D(16.5, 11.5), D(9.5, 4.5), D(14.5, 4.5)],
    'EM_SPHERE': [C(12, 12, 5)]+[D(12+8.8*math.cos(math.radians(a)), 12+8.8*math.sin(math.radians(a))) for a in range(15, 360, 60)],
    'EM_BOX': [P((12, 2.8), (20, 7.2), (20, 16.8), (12, 21.2), (4, 16.8), (4, 7.2), closed=True), P((4, 7.2), (12, 11.6), (20, 7.2)), P((12, 11.6), (12, 21.2)), D(7.2, 12.2), D(9.2, 17), D(15.6, 13.5), D(17.2, 17.8), D(14.6, 6.6)],
    'PM_GRAVITY': [P((12, 3), (12, 16.5)), head(12, 16.5, 90), P((5, 21), (19, 21)), D(12, 3)],
    'PM_DRAG': [A(12, 11, 8.5, 180, 360), P((3.5, 11), (20.5, 11)), P((3.5, 11), (12, 20.5)), P((20.5, 11), (12, 20.5)), P((12, 11), (12, 20.5))],
    'PM_LIMIT': [A(12, 16, 8.5, 180, 360), P((3.5, 16), (6, 16)), P((18, 16), (20.5, 16)), P((12, 7.5), (12, 9.5)), P((12, 16), (16.8, 10.2)), D(12, 16)],
    'PM_VORTEX': [E(12, 5, 8.5, 2.2), E(12, 10.8, 6, 1.7), E(12, 16, 3.4, 1.2), P((12, 17.5), (12, 21.5))],
    'PM_ATTRACT': [C(12, 12, 2.6), P((12, 2.5), (12, 7)), head(12, 7, 90, 2.2), P((12, 21.5), (12, 17)), head(12, 17, -90, 2.2),
                   P((2.5, 12), (7, 12)), head(7, 12, 0, 2.2), P((21.5, 12), (17, 12)), head(17, 12, 180, 2.2)],
    'PM_CURVE': [B((3, 19), (6, 4), (18, 20), (20.5, 6)), head(20.5, 6, -70, 2.6), D(6.4, 12.6), D(11.6, 13), D(16.2, 14)],
    'PM_COLLIDE': [P((3, 20.5), (21, 20.5)), P((4.5, 4), (12, 18.5), (19, 6.5)), head(19, 6.5, -58, 2.6), D(12, 18.5)],
    'PM_FOLLOW': [B((3, 17), (8, 9), (16, 9), (21, 17)), D(7, 10.8), D(12, 8.8), D(17, 10.8), P((12, 4), (12, 7)), head(12, 7, -90, 2.2)],
    'PM_STICKY': [P((3, 20.5), (21, 20.5)), C(12, 15.5, 3.2), P((12, 3), (12, 10)), head(12, 10, -90, 2.4), D(7, 20.5), D(17, 20.5)],
    'PM_KILL': [C(12, 12, 8.5), P((8.2, 8.2), (15.8, 15.8)), P((8.2, 15.8), (15.8, 8.2))],
    'PM_FREEZE': [P((12+9*math.cos(math.radians(a)), 12+9*math.sin(math.radians(a))), (12-9*math.cos(math.radians(a)), 12-9*math.sin(math.radians(a)))) for a in (90, 30, 150)]
                 +[P((12+6*math.cos(math.radians(a))+3*math.cos(math.radians(a+45)), 12+6*math.sin(math.radians(a))+3*math.sin(math.radians(a+45))), (12+6*math.cos(math.radians(a)), 12+6*math.sin(math.radians(a))),
                     (12+6*math.cos(math.radians(a))+3*math.cos(math.radians(a-45)), 12+6*math.sin(math.radians(a))+3*math.sin(math.radians(a-45)))) for a in range(30, 360, 60)],
    'PM_COLOR': rrect(3, 7, 18, 7, 2)+[P((9, 7), (9, 14)), P((15, 7), (15, 14)), P((6, 17.5), (6, 21)), P((12, 17.5), (12, 21)), P((18, 17.5), (18, 21))],
    'PM_SCALE': rrect(3, 13, 8, 8, 1.5)+[P((3, 9.5), (3, 3), (21, 3), (21, 21), (14.5, 21)), P((11.5, 12.5), (18, 6)), head(18, 6, -45, 2.4)],
    'PM_SPIN': [A(12, 12, 8, -60, 240), head(8, 5.07, -30, 3.2), D(12, 12)],
    'PMODIFIER': [C(12, 12, 9), D(8.5, 10), D(13.5, 7.5), D(12, 13.5), D(16, 14.5), D(9, 16)],
    # chrome
    'CLOSE': [P((7, 7), (17, 17)), P((7, 17), (17, 7))],
    'PREV': [P((14.5, 6), (8.5, 12), (14.5, 18))],
    'NEXT': [P((9.5, 6), (15.5, 12), (9.5, 18))],
}

ICONS['PARTICLES'] = ICONS['E_PARTICLES']
ICONS['PM_WIND'] = ICONS['F_WIND']
ICONS['PM_TURBULENCE'] = ICONS['F_TURBULENCE']


def _sample(prim):
    t = prim[0]
    if t == 'p':
        pts = list(prim[1]); return [pts+[pts[0]] if prim[2] else pts]
    if t == 'c':
        _, cx, cy, r = prim; n = max(20, int(r*8)); return [[(cx+r*math.cos(i*math.tau/n), cy+r*math.sin(i*math.tau/n)) for i in range(n+1)]]
    if t == 'e':
        _, cx, cy, rx, ry = prim; n = 48; return [[(cx+rx*math.cos(i*math.tau/n), cy+ry*math.sin(i*math.tau/n)) for i in range(n+1)]]
    if t == 'a':
        _, cx, cy, r, a0, a1 = prim; n = max(6, int(abs(a1-a0)/7))
        return [[(cx+r*math.cos(math.radians(a0+(a1-a0)*i/n)), cy+r*math.sin(math.radians(a0+(a1-a0)*i/n))) for i in range(n+1)]]
    if t == 'b':
        _, p0, p1, p2, p3 = prim
        if p0 == p1 and p2 == p3: return [[p0, p3]]
        out = []
        for i in range(25):
            u = i/24; v = 1-u
            out.append((v**3*p0[0]+3*v*v*u*p1[0]+3*v*u*u*p2[0]+u**3*p3[0], v**3*p0[1]+3*v*v*u*p1[1]+3*v*u*u*p2[1]+u**3*p3[1]))
        return [out]
    if t == 's':
        _, cx, cy, r0, r1, turns = prim; n = 96
        return [[(cx+(r0+(r1-r0)*i/n)*math.cos(i/n*turns*math.tau), cy+(r0+(r1-r0)*i/n)*math.sin(i/n*turns*math.tau)) for i in range(n+1)]]
    if t == 'w':
        _, cx, y0, y1, amp, ph = prim; n = 40
        return [[(cx+amp*math.sin(math.radians(ph)+i/n*math.tau), y0+(y1-y0)*i/n) for i in range(n+1)]]
    return []

_CACHE = {}

def get(name):
    """(lines, dots) normalized to 0..1 with y up, ready for GPU drawing. Unknown names -> empty."""
    if name not in _CACHE:
        lines, dots = [], []
        for prim in ICONS.get(name, []):
            if prim[0] == 'd': dots.append((prim[1]/24, 1-prim[2]/24)); continue
            for pl in _sample(prim): lines.append([(x/24, 1-y/24) for x, y in pl])
        _CACHE[name] = (lines, dots)
    return _CACHE[name]

DOT_RADIUS = 1.25/24

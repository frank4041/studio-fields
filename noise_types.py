# SPDX-License-Identifier: GPL-3.0-or-later
"""Turbulence noise types.

A force or particle modifier asks for a vector flow; the type decides how the
noise is shaped. Simplex/Turbulence/fBm use Blender's Noise Texture, Voronoise
uses its cellular Voronoi, Cubic interpolates a white-noise lattice (value cubic),
and Curl takes the curl of a Simplex potential so it never clumps. Wavy is a
Simplex whose sample position rolls with a sine wave.

`scale` is 1 / pattern size, so a larger Size gives broader swirls. Every number
is a socket when the caller wants it driven, so sliders stay live.
"""
# (identifier, label, description, icon, index)
TYPES = [
    ('SIMPLEX', 'Simplex', 'Smooth noise: even, soft swirls', 'FORCE_TURBULENCE', 0),
    ('CURL', 'Curl', 'Divergence-free curl noise: smooth swirls that never clump', 'FORCE_VORTEX', 1),
    ('TURBULENCE', 'Turbulence', 'Ridged fractal noise: ragged, energetic swirls', 'FORCE_TURBULENCE', 2),
    ('WAVY_TURBULENCE', 'Wavy Turbulence', 'Noise warped by a moving sine wave: rolling flow', 'FORCE_HARMONIC', 3),
    ('VORONOISE', 'Voronoise', 'Smooth cellular noise: rounded cells and eddies', 'MESH_ICOSPHERE', 4),
    ('FBM', 'fBm', 'Fractal Brownian motion: detailed, self-similar swirls', 'MOD_NOISE', 5),
    ('CUBIC', 'Cubic', 'Smooth cubic value noise: broad, blocky swirls', 'MESH_CUBE', 6),
]


def _noise(g, label, coord, w, detail, noise_type='FBM', roughness=0.5, lacunarity=2.0):
    n = g.node('ShaderNodeTexNoise', label, noise_dimensions='4D', noise_type=noise_type)
    g.feed(n.inputs['Vector'], coord)
    g.feed(n.inputs['W'], w)
    g.feed(n.inputs['Detail'], detail)
    n.inputs['Scale'].default_value = 1.0
    n.inputs['Roughness'].default_value = roughness
    n.inputs['Lacunarity'].default_value = lacunarity
    n.inputs['Distortion'].default_value = 0.0
    return n


def _centered(g, color, scale=4.0):
    """A 0..1 colour noise turned into a zero-mean vector."""
    return g.vector('SCALE', g.vector('SUBTRACT', color, (0.5, 0.5, 0.5)), scale)


def _combine(g, x=0.0, y=0.0, z=0.0):
    n = g.node('ShaderNodeCombineXYZ')
    for socket, value in zip(n.inputs, (x, y, z)):
        g.feed(socket, value)
    return n.outputs[0]


def _separate(g, vector):
    n = g.node('ShaderNodeSeparateXYZ')
    g.feed(n.inputs[0], vector)
    return n.outputs[0], n.outputs[1], n.outputs[2]


def _clock(g, seconds, speed):
    if isinstance(speed, (int, float)) and speed == 1.0:
        return seconds
    return g.math('MULTIPLY', seconds, speed)


def _seeded(g, coord, seed):
    if isinstance(seed, (int, float)) and not seed:
        return coord
    return g.vector('ADD', coord, g.vector('SCALE', (0.618, 0.382, 0.257), seed))


def flow(g, kind, position, seconds, scale, detail=1.0, speed=1.0, seed=0.0):
    """Build one of TYPES at `position`. Returns a vector socket.

    `position` is in the force's local space (or the particle system's world
    space), `scale` is 1 / noise size, and `seconds` is the simulation clock.
    All of them may be sockets or plain numbers.
    """
    coord = _seeded(g, g.vector('SCALE', position, scale), seed)
    w = _clock(g, seconds, speed)

    if kind == 'CURL':
        # Curl of a vector potential. Forward differences keep it to four noise
        # samples instead of six, matching the curl mode Studio Fields already
        # used for particle turbulence.
        h = 0.05

        def potential(offset, label):
            n = _noise(g, label, g.vector('ADD', coord, offset), w, detail, 'FBM', 0.5)
            return _separate(g, n.outputs['Color'])

        p0 = potential((0.0, 0.0, 0.0), 'Curl centre')
        px = potential((h, 0.0, 0.0), 'Curl +X')
        py = potential((0.0, h, 0.0), 'Curl +Y')
        pz = potential((0.0, 0.0, h), 'Curl +Z')

        def d(a, b):
            return g.math('SUBTRACT', a, b)

        cx = d(d(py[2], p0[2]), d(pz[1], p0[1]))
        cy = d(d(pz[0], p0[0]), d(px[2], p0[2]))
        cz = d(d(px[1], p0[1]), d(py[0], p0[0]))
        return g.vector('SCALE', _combine(g, cx, cy, cz), 2.0 / h)

    if kind == 'TURBULENCE':
        n = _noise(g, 'Turbulence', coord, w, g.math('ADD', detail, 1.0),
                   'RIDGED_MULTIFRACTAL', 0.6)
        return _centered(g, n.outputs['Color'], 4.0)

    if kind == 'WAVY_TURBULENCE':
        x, y, z = _separate(g, coord)

        def wave(value):
            phase = g.math('ADD', g.math('MULTIPLY', value, 2.0), w)
            return g.math('MULTIPLY', g.math('SINE', phase), 0.35)

        warp = _combine(g, wave(y), wave(z), wave(x))
        n = _noise(g, 'Wavy turbulence', g.vector('ADD', coord, warp), w,
                   g.math('ADD', detail, 1.0), 'FBM', 0.55)
        return _centered(g, n.outputs['Color'], 4.0)

    if kind == 'VORONOISE':
        def cells(offset, label):
            n = g.node('ShaderNodeTexVoronoi', label, voronoi_dimensions='4D',
                       feature='SMOOTH_F1', distance='EUCLIDEAN')
            g.feed(n.inputs['Vector'], g.vector('ADD', coord, offset))
            g.feed(n.inputs['W'], w)
            g.feed(n.inputs['Detail'], detail)
            n.inputs['Scale'].default_value = 1.0
            n.inputs['Smoothness'].default_value = 1.0
            n.inputs['Randomness'].default_value = 1.0
            return n.outputs['Distance']

        d0 = cells((0.0, 0.0, 0.0), 'Voronoise A')
        d1 = cells((13.7, 4.1, 8.3), 'Voronoise B')
        d2 = cells((-7.9, 19.3, -5.2), 'Voronoise C')
        d3 = cells((3.3, -11.1, 17.7), 'Voronoise D')
        # Differences of four smooth distance fields: zero mean, unlike a raw
        # distance, so the force does not push everything one way.
        d = _combine(g, g.math('SUBTRACT', d1, d0),
                     g.math('SUBTRACT', d2, d0),
                     g.math('SUBTRACT', d3, d0))
        return g.vector('SCALE', d, 4.0)

    if kind == 'CUBIC':
        # Value cubic noise: a random vector at each integer lattice corner,
        # interpolated with the cubic smoothstep curve. The lattice drifts with
        # time, which gives the flow its evolution without 4D white noise.
        drift = g.vector('SCALE', (0.35, 0.17, 0.11), w)
        p = g.vector('ADD', coord, drift)
        cell = g.vector('FLOOR', p)
        frac = g.vector('FRACTION', p)
        smooth = g.vector('MULTIPLY', g.vector('MULTIPLY', frac, frac),
                          g.vector('SUBTRACT', (3.0, 3.0, 3.0),
                                   g.vector('SCALE', frac, 2.0)))

        def corner(i, j, k):
            base = g.vector('ADD', cell, (float(i), float(j), float(k)))
            n = g.node('ShaderNodeTexWhiteNoise', f'Cubic {i}{j}{k}', noise_dimensions='3D')
            g.feed(n.inputs['Vector'], base)
            return n.outputs['Color']

        def lerp(a, b, t):
            return g.vector('ADD', a, g.vector('SCALE', g.vector('SUBTRACT', b, a), t))

        tx, ty, tz = _separate(g, smooth)
        x00 = lerp(corner(0, 0, 0), corner(1, 0, 0), tx)
        x10 = lerp(corner(0, 1, 0), corner(1, 1, 0), tx)
        x01 = lerp(corner(0, 0, 1), corner(1, 0, 1), tx)
        x11 = lerp(corner(0, 1, 1), corner(1, 1, 1), tx)
        y0 = lerp(x00, x10, ty)
        y1 = lerp(x01, x11, ty)
        return _centered(g, lerp(y0, y1, tz), 4.0)

    if kind == 'FBM':
        n = _noise(g, 'fBm', coord, w, g.math('ADD', detail, 2.0), 'FBM', 0.55)
        return _centered(g, n.outputs['Color'], 4.0)

    # SIMPLEX (and any unknown id, so a stale file still gets a usable force).
    n = _noise(g, 'Simplex', coord, w, detail, 'FBM', 0.5)
    return _centered(g, n.outputs['Color'], 4.0)

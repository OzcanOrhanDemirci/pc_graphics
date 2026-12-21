"""Scene "motor": what the motor stands on, in the hall's own space (world millimetres, y up): a slim plinth of polished
black granite, the stone a measuring room sets its parts on."""
import numpy as np
from pmesh import GRANITE, AL_WROUGHT, Part, POLISHED, FACE_MILLED

TOP = 1000.0          # the motor's feet stand here: its axis is 150 higher
W, D = 430.0, 330.0   # along x and z
CH = 2.5              # broken edges


def block(p, lo, hi, ch, face, bevel):
    """An upright box with its edges broken at 45 degrees."""
    lo, hi = np.array(lo, float), np.array(hi, float)
    c, h = (lo + hi) / 2, (hi - lo) / 2
    for a in range(3):
        for s in (-1, 1):
            u, v = (a + 1) % 3, (a + 2) % 3
            n = np.zeros(3); n[a] = s
            q = []
            for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                x = c.copy(); x[a] += s * h[a]; x[u] += su * (h[u] - ch); x[v] += sv * (h[v] - ch)
                q.append(x)
            t = [(0, 1, 2), (0, 2, 3)] if s > 0 else [(0, 2, 1), (0, 3, 2)]
            p.add(q, [n] * 4, t, face)
    for a in range(3):                                   # the twelve bevels
        u, v = (a + 1) % 3, (a + 2) % 3
        for su in (-1, 1):
            for sv in (-1, 1):
                n = np.zeros(3); n[u] = su; n[v] = sv; n /= np.sqrt(2)
                q = []
                for sa in (-1, 1):
                    x = c.copy(); x[a] += sa * (h[a] - ch); x[u] += su * h[u]; x[v] += sv * (h[v] - ch); q.append(x)
                    x = c.copy(); x[a] += sa * (h[a] - ch); x[u] += su * (h[u] - ch); x[v] += sv * h[v]; q.append(x)
                q = np.array(q)
                t = np.array([(0, 1, 3), (0, 3, 2)])
                if np.dot(np.cross(q[1] - q[0], q[3] - q[0]), n) < 0:
                    t = t[:, ::-1]
                p.add(q, [n] * 4, t, bevel)
    for sx in (-1, 1):                                   # the eight corners
        for sy in (-1, 1):
            for sz in (-1, 1):
                s = np.array([sx, sy, sz], float)
                q = []
                for a in range(3):
                    x = c + s * (h - ch); x[a] += s[a] * ch; q.append(x)
                q = np.array(q)
                n = s / np.sqrt(3)
                t = [(0, 1, 2)] if np.dot(np.cross(q[1] - q[0], q[2] - q[0]), n) > 0 else [(0, 2, 1)]
                p.add(q, [n] * 3, t, bevel)


if __name__ == "__main__":
    p = Part("stage_plinth", "Granit kaide", "Granite plinth")
    g = p.face(GRANITE, POLISHED)
    block(p, (-W / 2, 60, -D / 2), (W / 2, TOP, D / 2), CH, g, g)
    m = p.face(AL_WROUGHT, FACE_MILLED, axis=(0, 1, 0), xdir=(1, 0, 0), params=(40, 0.8, 50, 1.6))
    block(p, (-W / 2 + 25, 0, -D / 2 + 25), (W / 2 - 25, 60, D / 2 - 25), 1.5, m, m)
    print(p.save(space="world", group="stage", material=dict(tr="Siyah granit, parlatılmış", en="Black granite, polished")))

import math
from array import array
from PIL import Image, ImageChops
from .body import EDGE
from .camera import NEAR_CM
from .skeleton import add, cross, dot, ellipsoid, mul

def hull(points):
    pts = sorted(set(points))
    if len(pts) < 3: return pts
    def cross(o, a, b): return (a[0]-o[0])*(b[1]-o[1])-(a[1]-o[1])*(b[0]-o[0])
    lower, upper_ = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0: lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper_) >= 2 and cross(upper_[-2], upper_[-1], p) <= 0: upper_.pop()
        upper_.append(p)
    return lower[:-1] + upper_[:-1]

def surface_mesh(balls):
    points = list(dict.fromkeys(q for p, radius in balls for q in
        ([p] if not radius else [add(p, v) for v, _ in ellipsoid(((1, 0, 0), (0, 1, 0), (0, 0, 1)),
            (0, 0, 0), radius, radius, radius)])))
    a = 0
    b = max(range(len(points)), key=lambda i: dot(add(points[i], mul(points[a], -1)), add(points[i], mul(points[a], -1))))
    axis = add(points[b], mul(points[a], -1))
    c = max(range(len(points)), key=lambda i: dot(cross(axis, add(points[i], mul(points[a], -1))), cross(axis, add(points[i], mul(points[a], -1)))))
    normal = cross(axis, add(points[c], mul(points[a], -1)))
    d = max(range(len(points)), key=lambda i: abs(dot(normal, add(points[i], mul(points[a], -1)))))
    if abs(dot(normal, add(points[d], mul(points[a], -1)))) < 1e-8: return points, []
    inside = mul(add(*(points[i] for i in (a, b, c, d))), .25)
    def face(a, b, c):
        n = cross(add(points[b], mul(points[a], -1)), add(points[c], mul(points[a], -1)))
        return (a, c, b) if dot(n, add(inside, mul(points[a], -1))) > 0 else (a, b, c)
    faces = [face(a, b, c), face(a, b, d), face(a, c, d), face(b, c, d)]
    for i, p in enumerate(points):
        visible = [f for f in faces if dot(cross(add(points[f[1]], mul(points[f[0]], -1)),
            add(points[f[2]], mul(points[f[0]], -1))), add(p, mul(points[f[0]], -1))) > 1e-7]
        if not visible: continue
        edges = set()
        for x, y, z in visible:
            for u, v in ((x, y), (y, z), (z, x)):
                if (v, u) in edges: edges.remove((v, u))
                else: edges.add((u, v))
        gone = set(visible)
        faces = [f for f in faces if f not in gone] + [face(u, v, i) for u, v in sorted(edges)]
    return points, faces

def raster_surfaces(surfaces, width, height):
    depths, labels = array('f', [0])*(width*height), bytearray(width*height)
    palette = [0, 0, 0]
    for label, (points, faces, fill) in enumerate(surfaces, 1):
        palette.extend(Image.new('RGB', (1, 1), fill).getpixel((0, 0)))
        for face in faces:
            triangle = [points[i] for i in face]
            for y in range(max(0, math.ceil(min(p[1] for p in triangle)-.5)), min(height, math.ceil(max(p[1] for p in triangle)-.5))):
                ends = []
                for a, b in zip(triangle, triangle[1:]+triangle[:1]):
                    if min(a[1], b[1]) <= y+.5 < max(a[1], b[1]):
                        t = (y+.5-a[1])/(b[1]-a[1])
                        ends.append((a[0]+t*(b[0]-a[0]), a[2]+t*(b[2]-a[2])))
                if len(ends) != 2: continue
                (left, z0), (right, z1) = sorted(ends)
                if right-left < 1e-9: continue
                start, stop = max(0, math.ceil(left-.5)), min(width, math.ceil(right-.5))
                dz = (z1-z0)/(right-left)
                z = z0+(start+.5-left)*dz
                for index in range(y*width+start, y*width+stop):
                    if z > depths[index]*(1+1e-5)+1e-10: depths[index], labels[index] = z, label
                    z += dz
    ids = Image.frombytes('L', (width, height), bytes(labels))
    image = ids.copy(); image.putpalette(palette+[0]*(768-len(palette)))
    image = image.convert('RGBA'); image.putalpha(ids.point(lambda v: 255 if v else 0))
    edges = Image.new('L', (width, height))
    for offset in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        edges = ImageChops.lighter(edges, ImageChops.difference(ids, ImageChops.offset(ids, *offset)))
    edges = ImageChops.multiply(edges.point(lambda v: 255 if v else 0), image.getchannel('A'))
    image.paste(EDGE, (0, 0, width, height), edges)
    return image

def clip_depth(points):
    out = []
    for a, b in zip(points, points[1:]+points[:1]):
        if a[2] >= NEAR_CM: out.append(a)
        if (a[2] < NEAR_CM) != (b[2] < NEAR_CM):
            t = (NEAR_CM-a[2])/(b[2]-a[2])
            out.append(tuple(x+t*(y-x) for x, y in zip(a, b)))
    return out

def clip_screen(a, b, width, height):
    dx, dy = b[0]-a[0], b[1]-a[1]
    low, high = 0., 1.
    for p, q in ((-dx, a[0]), (dx, width-1-a[0]), (-dy, a[1]), (dy, height-1-a[1])):
        if abs(p) < 1e-12:
            if q < 0: return None
        elif p < 0: low = max(low, q/p)
        else: high = min(high, q/p)
        if low > high: return None
    return [(a[0]+t*dx, a[1]+t*dy) for t in (low, high)]

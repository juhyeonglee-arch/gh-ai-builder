# -*- coding: utf-8 -*-
"""그래스호퍼 흉내 검사기 (Rhino 없이 예시 JSON을 실제로 계산해 보고 그림으로 그린다).

- 데이터 트리(경로·가지 짝짓기·가장 긴 목록·Graft/Flatten)를 그래스호퍼 규칙에 가깝게 따른다.
- 형상은 점·벡터·평면·폴리선·면(다각형 면 모음)으로 근사한다. 곡선은 꺾은선으로 근사.
- 입력 기본값은 실제 그래스호퍼 기본값을 따르려 했다 (예: Evaluate Length의 Normalized = True).
- 결과: 노드별 출력 트리, 경고/오류, Bake 대상과 블록 배치 → render()로 PNG.
사용: python3 ghsim.py ../examples/07_....json out.png
"""
import json, math, sys, os, re
from collections import OrderedDict
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import GH_AI_builder as B  # noqa


# ------------------------------------------------------------------ 형상
class Vec(object):
    __slots__ = ("v",)
    def __init__(s, v): s.v = np.asarray(v, float)
    def xf(s, M): return Vec(M[:3, :3] @ s.v)
    def __repr__(s): return "Vec(%.1f,%.1f,%.1f)" % tuple(s.v)


class Plane(object):
    __slots__ = ("o", "x", "y", "z")
    def __init__(s, o, x, y):
        s.o = np.asarray(o, float)
        x = np.asarray(x, float); x = x / np.linalg.norm(x)
        y = np.asarray(y, float); y = y - x * (x @ y); y = y / np.linalg.norm(y)
        s.x, s.y, s.z = x, y, np.cross(x, y)
    @staticmethod
    def world(o=(0, 0, 0)): return Plane(o, (1, 0, 0), (0, 1, 0))
    def to_world(s, p): p = np.asarray(p, float); return s.o + p[..., 0:1] * s.x + p[..., 1:2] * s.y + p[..., 2:3] * s.z
    def matrix(s):  # 평면 좌표 → 월드
        M = np.eye(4); M[:3, 0], M[:3, 1], M[:3, 2], M[:3, 3] = s.x, s.y, s.z, s.o; return M
    def xf(s, M):
        o = M[:3, :3] @ s.o + M[:3, 3]
        return Plane(o, M[:3, :3] @ s.x, M[:3, :3] @ s.y)


class Curve(object):
    """꺾은선. 매개변수 영역 = [0, 선분 수] (Rhino 폴리선과 같음)."""
    __slots__ = ("p", "closed")
    def __init__(s, pts, closed=False):
        p = np.asarray(pts, float)
        if closed and len(p) > 1 and np.allclose(p[0], p[-1]):
            p = p[:-1]
        s.p, s.closed = p, closed
    def verts(s): return np.vstack([s.p, s.p[:1]]) if s.closed else s.p
    def segs(s):
        v = s.verts(); return [Curve(v[i:i + 2]) for i in range(len(v) - 1)]
    def lengths(s):
        v = s.verts(); return np.linalg.norm(np.diff(v, axis=0), axis=1)
    def length(s): return float(s.lengths().sum())
    def at_param(s, t):
        v = s.verts(); n = len(v) - 1
        t = min(max(t, 0.0), n)
        i = min(int(math.floor(t)), n - 1); f = t - i
        d = v[i + 1] - v[i]; L = np.linalg.norm(d)
        return v[i] + f * d, (d / L if L > 0 else np.zeros(3))
    def param_at_length(s, L):
        ls = s.lengths(); acc = 0.0
        for i, l in enumerate(ls):
            if L <= acc + l + 1e-9:
                return i + ((L - acc) / l if l > 0 else 0.0)
            acc += l
        return float(len(ls))
    def xf(s, M): return Curve((M[:3, :3] @ s.p.T).T + M[:3, 3], s.closed)
    def planar_plane(s):
        c = s.p.mean(0); u, sv, vt = np.linalg.svd(s.p - c); n = vt[2]
        x = s.p[0] - c
        if np.linalg.norm(x) < 1e-9: x = vt[0]
        return Plane(c, x - n * (x @ n), np.cross(n, x - n * (x @ n)))


class Mesh(object):
    """면 모음: faces = [ (k×3 꼭짓점 배열) ... ]. solid/surface 모두 이걸로."""
    __slots__ = ("faces", "kind")
    def __init__(s, faces, kind="brep"): s.faces, s.kind = [np.asarray(f, float) for f in faces], kind
    def xf(s, M): return Mesh([(M[:3, :3] @ f.T).T + M[:3, 3] for f in s.faces], s.kind)
    def bbox(s):
        a = np.vstack(s.faces); return a.min(0), a.max(0)


class Region(object):
    """평면 영역 (Boundary Surfaces 결과): 바깥 고리 + 구멍 고리."""
    __slots__ = ("outer", "holes")
    def __init__(s, outer, holes): s.outer, s.holes = outer, holes
    def xf(s, M): return Region(s.outer.xf(M), [h.xf(M) for h in s.holes])
    def faces(s): return [s.outer.p]


def xform(g, M):
    if isinstance(g, np.ndarray): return M[:3, :3] @ g + M[:3, 3]
    if hasattr(g, "xf"): return g.xf(M)
    return g


def rot_matrix(axis, ang, center):
    a = np.asarray(axis, float); a = a / np.linalg.norm(a)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    R = np.eye(3) + math.sin(ang) * K + (1 - math.cos(ang)) * K @ K
    M = np.eye(4); M[:3, :3] = R; M[:3, 3] = center - R @ center; return M


def box_faces(P, x0, x1, y0, y1, z0, z1):
    c = np.array([[x, y, z] for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)], float)
    c = P.to_world(c)
    idx = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return Mesh([c[list(i)] for i in idx])


def loop_faces(loop_pts, vec):
    v = np.asarray(vec, float); faces = []
    n = len(loop_pts)
    for i in range(n):
        a, b = loop_pts[i], loop_pts[(i + 1) % n]
        faces.append(np.array([a, b, b + v, a + v]))
    return faces


def cyl_faces(P, r, h, seg=16, z0=0.0):
    ang = np.linspace(0, 2 * math.pi, seg, endpoint=False)
    ring = np.c_[r * np.cos(ang), r * np.sin(ang), np.full(seg, z0)]
    base = P.to_world(ring)
    top = base + P.z * h
    f = loop_faces(base, P.z * h) + [base[::-1], top]
    return Mesh(f)


# ------------------------------------------------------------------ 변환 (형 맞추기)
class Err(Exception):
    pass


def as_num(x):
    if isinstance(x, (bool, np.bool_)): return 1.0 if x else 0.0
    if isinstance(x, (int, float, np.floating, np.integer)): return float(x)
    if isinstance(x, str):
        try: return float(x)
        except ValueError: raise Err("'%s' → 숫자 불가" % x)
    if isinstance(x, tuple) and len(x) == 2 and x[0] == "dom": raise Err("구간 → 숫자 불가")
    raise Err("%s → 숫자 불가" % type(x).__name__)


def as_int(x): return int(round(as_num(x)))


def as_bool(x):
    if isinstance(x, str):
        if x.strip().lower() in ("true", "1"): return True
        if x.strip().lower() in ("false", "0"): return False
    return bool(as_num(x))


_N = r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*"


def text_xyz(x):
    """패널 글 "0,0,5"·"{0,0,5}" → 좌표. 그래스호퍼는 이 글을 점·벡터로 읽는다. 아니면 None."""
    m = re.match(r"^\s*(\{)?%s,%s,%s(?(1)\})\s*$" % (_N, _N, _N), x) if isinstance(x, str) else None
    return np.array([float(v) for v in m.groups()[1:]]) if m else None


def text_dom(x):
    """패널 글 "0 to 10"·"{0 to 10}" → (0, 10). 아니면 None."""
    m = re.match(r"^\s*(\{)?%sto%s(?(1)\})\s*$" % (_N, _N), x, re.I) if isinstance(x, str) else None
    return (float(m.group(2)), float(m.group(3))) if m else None


def no_text(x, kind, example):
    return "%s → %s 불가" % ("'%s'" % x if isinstance(x, str) else type(x).__name__, kind) + (" (글로 적으려면 %s처럼)" % example if isinstance(x, str) else "")


def as_pt(x):
    if text_xyz(x) is not None: return text_xyz(x)
    if isinstance(x, np.ndarray) and x.shape == (3,): return x
    if isinstance(x, Plane): return x.o
    if isinstance(x, Vec): return x.v.copy()
    raise Err(no_text(x, "점", "0,0,5"))


def as_vec(x):
    if text_xyz(x) is not None: return text_xyz(x)
    if isinstance(x, Vec): return x.v
    if isinstance(x, np.ndarray) and x.shape == (3,): return x
    if isinstance(x, Plane): return x.z
    if isinstance(x, Curve) and len(x.p) == 2 and not x.closed: return x.p[1] - x.p[0]
    raise Err(no_text(x, "벡터", "0,0,5"))


def as_plane(x):
    if isinstance(x, Plane): return x
    if isinstance(x, np.ndarray) and x.shape == (3,): return Plane.world(x)
    if isinstance(x, Curve): return x.planar_plane()
    raise Err("%s → 평면 불가" % type(x).__name__)


def as_dom(x):
    if isinstance(x, tuple) and x[0] == "dom": return x[1], x[2]
    if text_dom(x) is not None: return text_dom(x)
    if isinstance(x, str):
        try: float(x)
        except ValueError: raise Err(no_text(x, "구간", "0 to 10"))
    v = as_num(x); return (0.0, v) if v >= 0 else (v, 0.0)


def as_curve(x):
    if isinstance(x, Curve): return x
    if isinstance(x, Region): return x.outer
    raise Err("%s → 곡선 불가" % type(x).__name__)


# ------------------------------------------------------------------ 컴포넌트
COMPS = {}


def comp(key, ins, outs):
    """ins: [(name, access, default)]  access: item/list/tree"""
    def deco(f):
        COMPS[key] = (ins, outs, f); return f
    return deco


NODEF = object()
ABR = [("A", "item", NODEF), ("B", "item", NODEF)]


def _arith(op):
    def f(A, B):
        if isinstance(A, (Vec, np.ndarray)) or isinstance(B, (Vec, np.ndarray)):
            a = as_vec(A) if isinstance(A, (Vec, np.ndarray)) else as_num(A)
            b = as_vec(B) if isinstance(B, (Vec, np.ndarray)) else as_num(B)
            r = op(a, b)
            return {"Result": Vec(r) if isinstance(A, Vec) or isinstance(B, Vec) else r}
        a, b = as_num(A), as_num(B)
        return {"Result": op(a, b)}
    return f


comp("Maths/Operators/Addition", ABR, ["Result"])(_arith(lambda a, b: a + b))
comp("Maths/Operators/Subtraction", ABR, ["Result"])(_arith(lambda a, b: a - b))
comp("Maths/Operators/Multiplication", ABR, ["Result"])(_arith(lambda a, b: a * b))


@comp("Maths/Operators/Division", ABR, ["Result"])
def _div(A, B):
    b = as_num(B)
    if b == 0: raise Err("0으로 나눔")
    return {"Result": as_num(A) / b}


@comp("Maths/Operators/Modulus", ABR, ["Result"])
def _mod(A, B): return {"Result": math.fmod(as_num(A), as_num(B)) % as_num(B)}


@comp("Maths/Trig/Radians", [("Degrees", "item", NODEF)], ["Radians"])
def _rad(Degrees): return {"Radians": math.radians(as_num(Degrees))}


@comp("Maths/Domain/Construct Domain", [("Domain start", "item", 0.0), ("Domain end", "item", 1.0)], ["Domain"])
def _cdom(**k): return {"Domain": ("dom", as_num(k["Domain start"]), as_num(k["Domain end"]))}


@comp("Sets/Sequence/Series", [("Start", "item", 0.0), ("Step", "item", 1.0), ("Count", "item", 10)], ["Series"])
def _series(Start, Step, Count):
    s, d, c = as_num(Start), as_num(Step), as_int(Count)
    return {"Series": [s + d * i for i in range(max(c, 0))]}


@comp("Sets/Sequence/Range", [("Domain", "item", ("dom", 0.0, 1.0)), ("Steps", "item", 10)], ["Range"])
def _range(Domain, Steps):
    a, b = as_dom(Domain); n = as_int(Steps)
    return {"Range": [a + (b - a) * i / n for i in range(n + 1)] if n > 0 else [a]}


@comp("Sets/List/List Length", [("List", "list", NODEF)], ["Length"])
def _llen(List): return {"Length": len(List)}


@comp("Sets/List/Shift List", [("List", "list", NODEF), ("Shift", "item", 1), ("Wrap", "item", True)], ["List"])
def _shift(List, Shift, Wrap):
    s = as_int(Shift); n = len(List)
    if as_bool(Wrap): return {"List": [List[(i + s) % n] for i in range(n)]}
    return {"List": [List[i + s] for i in range(n) if 0 <= i + s < n]}


@comp("Sets/List/Dispatch", [("List", "list", NODEF), ("Dispatch pattern", "list", [True, False])], ["List A", "List B"])
def _dispatch(**k):
    L, P = k["List"], [as_bool(p) for p in k["Dispatch pattern"]]
    A = [x for i, x in enumerate(L) if P[i % len(P)]]
    Bl = [x for i, x in enumerate(L) if not P[i % len(P)]]
    return {"List A": A, "List B": Bl}


@comp("Vector/Point/Construct Point", [("X coordinate", "item", 0.0), ("Y coordinate", "item", 0.0), ("Z coordinate", "item", 0.0)], ["Point"])
def _cpt(**k): return {"Point": np.array([as_num(k["X coordinate"]), as_num(k["Y coordinate"]), as_num(k["Z coordinate"])])}


@comp("Vector/Point/Deconstruct", [("Point", "item", NODEF)], ["X component", "Y component", "Z component"])
def _dpt(Point):
    p = as_pt(Point); return {"X component": p[0], "Y component": p[1], "Z component": p[2]}


@comp("Vector/Plane/XY Plane", [("Origin", "item", np.zeros(3))], ["Plane"])
def _xy(Origin): return {"Plane": Plane.world(as_pt(Origin))}


@comp("Vector/Plane/Construct Plane", [("Origin", "item", np.zeros(3)), ("X-Axis", "item", Vec((1, 0, 0))), ("Y-Axis", "item", Vec((0, 1, 0)))], ["Plane"])
def _cpl(**k):
    x, y = as_vec(k["X-Axis"]), as_vec(k["Y-Axis"])
    if np.linalg.norm(np.cross(x, y)) < 1e-9: raise Err("X·Y축 평행")
    return {"Plane": Plane(as_pt(k["Origin"]), x, y)}


def perp_to(z):
    z = z / np.linalg.norm(z)
    # RhinoCommon Vector3d.PerpendicularTo 와 같은 규칙
    if abs(z[0]) <= abs(z[1]) and abs(z[0]) <= abs(z[2]) and False: pass
    x, y, zz = z
    if abs(x) > abs(y) * 0 and (abs(zz) >= abs(x) or abs(zz) >= abs(y)) and False: pass
    if (x != 0 and y != 0) or (x != 0 and zz != 0) or (y != 0 and zz != 0):
        if abs(x) <= abs(y) and abs(x) <= abs(zz): p = np.array([0, zz, -y])
        elif abs(y) <= abs(x) and abs(y) <= abs(zz): p = np.array([zz, 0, -x])
        else: p = np.array([y, -x, 0])
    else:
        p = np.array([1.0, 0, 0]) if abs(x) < 1e-12 else np.array([0, 1.0, 0])
    return p / np.linalg.norm(p)


@comp("Vector/Plane/Plane Normal", [("Origin", "item", np.zeros(3)), ("Z-Axis", "item", Vec((0, 0, 1)))], ["Plane"])
def _pn(**k):
    z = as_vec(k["Z-Axis"])
    if np.linalg.norm(z) < 1e-9: raise Err("Z축 길이 0")
    z = z / np.linalg.norm(z); x = perp_to(z)
    return {"Plane": Plane(as_pt(k["Origin"]), x, np.cross(z, x))}


@comp("Vector/Plane/Align Plane", [("Plane", "item", NODEF), ("Direction", "item", NODEF)], ["Plane", "Angle"])
def _al(Plane_=None, **k):
    P = as_plane(k["Plane"]); d = as_vec(k["Direction"])
    dp = d - P.z * (d @ P.z)
    if np.linalg.norm(dp) < 1e-9: return {"Plane": P, "Angle": 0.0}
    x = dp / np.linalg.norm(dp)
    ang = math.atan2(np.cross(P.x, x) @ P.z, P.x @ x)
    return {"Plane": Plane(P.o, x, np.cross(P.z, x)), "Angle": ang}


for _a, _v in (("X", (1, 0, 0)), ("Y", (0, 1, 0)), ("Z", (0, 0, 1))):
    def _mk(v):
        return lambda Factor: {"Unit vector": Vec(np.array(v, float) * as_num(Factor))}
    comp("Vector/Vector/Unit " + _a, [("Factor", "item", 1.0)], ["Unit vector"])(_mk(_v))


@comp("Vector/Vector/Vector 2Pt", [("Point A", "item", NODEF), ("Point B", "item", NODEF), ("Unitize", "item", False)], ["Vector", "Length"])
def _v2(**k):
    v = as_pt(k["Point B"]) - as_pt(k["Point A"]); L = float(np.linalg.norm(v))
    if as_bool(k["Unitize"]) and L > 0: v = v / L
    return {"Vector": Vec(v), "Length": L}


@comp("Vector/Vector/Vector XYZ", [("X component", "item", 0.0), ("Y component", "item", 0.0), ("Z component", "item", 0.0)], ["Vector", "Length"])
def _vxyz(**k):
    v = np.array([as_num(k["X component"]), as_num(k["Y component"]), as_num(k["Z component"])])
    return {"Vector": Vec(v), "Length": float(np.linalg.norm(v))}


@comp("Vector/Vector/Reverse", [("Vector", "item", NODEF)], ["Vector"])
def _rev(Vector): return {"Vector": Vec(-as_vec(Vector))}


def _geo_xf(G, M):
    if isinstance(G, (int, float, str)): raise Err("숫자는 변형 불가")
    return xform(G, M)


@comp("Transform/Euclidean/Move", [("Geometry", "item", NODEF), ("Motion", "item", Vec((0, 0, 10)))], ["Geometry", "Transform"])
def _move(Geometry, Motion):
    M = np.eye(4); M[:3, 3] = as_vec(Motion); return {"Geometry": _geo_xf(Geometry, M), "Transform": M}


@comp("Transform/Euclidean/Rotate", [("Geometry", "item", NODEF), ("Angle", "item", 0.5 * math.pi), ("Plane", "item", Plane.world())], ["Geometry", "Transform"])
def _rot(Geometry, Angle, Plane_=None, **k):
    P = as_plane(k["Plane"]); M = rot_matrix(P.z, as_num(Angle), P.o)
    return {"Geometry": _geo_xf(Geometry, M), "Transform": M}


@comp("Transform/Affine/Scale", [("Geometry", "item", NODEF), ("Center", "item", np.zeros(3)), ("Factor", "item", 0.5)], ["Geometry", "Transform"])
def _scale(Geometry, Center, Factor):
    c = as_pt(Center); f = as_num(Factor); M = np.eye(4) * f; M[3, 3] = 1; M[:3, 3] = c - f * c
    return {"Geometry": _geo_xf(Geometry, M), "Transform": M}


@comp("Transform/Euclidean/Orient", [("Geometry", "item", NODEF), ("Source", "item", NODEF), ("Target", "item", NODEF)], ["Geometry", "Transform"])
def _orient(Geometry, Source, Target):
    M = as_plane(Target).matrix() @ np.linalg.inv(as_plane(Source).matrix())
    return {"Geometry": _geo_xf(Geometry, M), "Transform": M}


@comp("Curve/Primitive/Polygon", [("Plane", "item", Plane.world()), ("Radius", "item", 1.0), ("Segments", "item", 6), ("Fillet Radius", "item", 0.0)], ["Polygon", "Length"])
def _poly(**k):
    P = as_plane(k["Plane"]); r = as_num(k["Radius"]); n = as_int(k["Segments"])
    if n < 3: raise Err("Segments < 3")
    a = np.arange(n) * 2 * math.pi / n
    c = Curve(P.to_world(np.c_[r * np.cos(a), r * np.sin(a), np.zeros(n)]), True)
    return {"Polygon": c, "Length": c.length()}


@comp("Curve/Primitive/Rectangle", [("Plane", "item", Plane.world()), ("X Size", "item", ("dom", 0.0, 10.0)), ("Y Size", "item", ("dom", 0.0, 5.0)), ("Radius", "item", 0.0)], ["Rectangle", "Length"])
def _rect(**k):
    P = as_plane(k["Plane"]); x0, x1 = as_dom(k["X Size"]); y0, y1 = as_dom(k["Y Size"])
    c = Curve(P.to_world(np.array([[x0, y0, 0], [x1, y0, 0], [x1, y1, 0], [x0, y1, 0]], float)), True)
    return {"Rectangle": c, "Length": c.length()}


@comp("Curve/Primitive/Line", [("Start Point", "item", NODEF), ("End Point", "item", NODEF)], ["Line"])
def _line(**k): return {"Line": Curve([as_pt(k["Start Point"]), as_pt(k["End Point"])])}


@comp("Curve/Primitive/Line SDL", [("Start", "item", np.zeros(3)), ("Direction", "item", Vec((0, 0, 1))), ("Length", "item", 1.0)], ["Line"])
def _lsdl(Start, Direction, Length):
    d = as_vec(Direction); d = d / np.linalg.norm(d); s = as_pt(Start)
    return {"Line": Curve([s, s + d * as_num(Length)])}


@comp("Curve/Primitive/Arc 3Pt", [("Point A", "item", NODEF), ("Point B", "item", NODEF), ("Point C", "item", NODEF)], ["Arc", "Plane", "Radius"])
def _arc3(**k):
    a, b, c = as_pt(k["Point A"]), as_pt(k["Point B"]), as_pt(k["Point C"])
    ab, ac = b - a, c - a; n = np.cross(ab, ac)
    if np.linalg.norm(n) < 1e-9: raise Err("세 점이 일직선")
    cc = a + (np.cross(n, ab) * (ac @ ac) + np.cross(ac, n) * (ab @ ab)) / (2 * (n @ n))
    r = float(np.linalg.norm(a - cc)); P = Plane(cc, a - cc, np.cross(n, a - cc))
    def ang(p):
        q = p - cc; return math.atan2(q @ P.y, q @ P.x) % (2 * math.pi)
    tb, tc = ang(b), ang(c)
    end = tc if tb < tc else tc  # a→b→c 방향
    if not tb < tc: P = Plane(cc, a - cc, -np.cross(n, a - cc)); tc = ang(c)
    t = np.linspace(0, tc, 32)
    return {"Arc": Curve(P.to_world(np.c_[r * np.cos(t), r * np.sin(t), np.zeros(32)])), "Plane": P, "Radius": r}


@comp("Curve/Spline/PolyLine", [("Vertices", "list", NODEF), ("Closed", "item", False)], ["Polyline"])
def _pl(Vertices, Closed):
    pts = [as_pt(v) for v in Vertices]
    if len(pts) < 2: raise Err("점 2개 미만")
    return {"Polyline": Curve(pts, as_bool(Closed))}


@comp("Curve/Util/Explode", [("Curve", "item", NODEF), ("Recursive", "item", True)], ["Segments", "Vertices"])
def _explode(Curve_=None, **k):
    c = as_curve(k["Curve"]); v = c.verts()
    return {"Segments": c.segs(), "Vertices": [p for p in (c.p if c.closed else v)]}


@comp("Curve/Analysis/Length", [("Curve", "item", NODEF)], ["Length"])
def _len(**k): return {"Length": as_curve(k["Curve"]).length()}


@comp("Curve/Analysis/End Points", [("Curve", "item", NODEF)], ["Start", "End"])
def _ends(**k):
    v = as_curve(k["Curve"]).verts(); return {"Start": v[0], "End": v[-1]}


@comp("Curve/Analysis/Evaluate Length", [("Curve", "item", NODEF), ("Length", "item", 0.5), ("Normalized", "item", True)], ["Point", "Tangent", "Parameter"])
def _evl(**k):
    c = as_curve(k["Curve"]); L = as_num(k["Length"]); tot = c.length()
    if as_bool(k["Normalized"]): L = L * tot
    if L < -1e-6 or L > tot + 1e-6:
        raise Err("길이 %.0f 가 곡선 길이 %.0f 밖" % (L, tot))
    t = c.param_at_length(L); p, d = c.at_param(t)
    return {"Point": p, "Tangent": Vec(d), "Parameter": t}


@comp("Curve/Analysis/Curve Closest Point", [("Point", "item", NODEF), ("Curve", "item", NODEF)], ["Point", "Parameter", "Distance"])
def _ccp(**k):
    p = as_pt(k["Point"]); c = as_curve(k["Curve"]); v = c.verts(); best = None
    for i in range(len(v) - 1):
        a, b = v[i], v[i + 1]; d = b - a; L2 = d @ d
        f = 0.0 if L2 == 0 else min(max((p - a) @ d / L2, 0), 1)
        q = a + f * d; dist = np.linalg.norm(p - q)
        if best is None or dist < best[0]: best = (dist, q, i + f)
    return {"Point": best[1], "Parameter": best[2], "Distance": best[0]}


@comp("Curve/Division/Divide Curve", [("Curve", "item", NODEF), ("Count", "item", 10), ("Kinks", "item", False)], ["Points", "Tangents", "Parameters"])
def _divc(**k):
    c = as_curve(k["Curve"]); n = as_int(k["Count"]); tot = c.length()
    m = n if c.closed else n + 1
    P, T, Pa = [], [], []
    for i in range(m):
        t = c.param_at_length(tot * i / n); p, d = c.at_param(t); P.append(p); T.append(Vec(d)); Pa.append(t)
    return {"Points": P, "Tangents": T, "Parameters": Pa}


@comp("Curve/Division/Divide Length", [("Curve", "item", NODEF), ("Length", "item", 1.0)], ["Points", "Tangents", "Parameters"])
def _divl(**k):
    c = as_curve(k["Curve"]); L = as_num(k["Length"]); tot = c.length()
    if L <= 0: raise Err("길이 0")
    P, T, Pa = [], [], []
    x = 0.0
    while x <= tot + 1e-6:
        t = c.param_at_length(x); p, d = c.at_param(t); P.append(p); T.append(Vec(d)); Pa.append(t); x += L
    return {"Points": P, "Tangents": T, "Parameters": Pa}


@comp("Curve/Division/Shatter", [("Curve", "item", NODEF), ("Parameters", "list", NODEF)], ["Segments"])
def _shatter(Parameters, **k):
    c = as_curve(k["Curve"]); ts = sorted(set(round(as_num(t), 9) for t in Parameters))
    v = c.verts(); n = len(v) - 1
    def sub(t0, t1):
        pts = [c.at_param(t0)[0]]
        for i in range(int(math.floor(t0)) + 1, int(math.ceil(t1))):
            if t0 < i < t1: pts.append(v[i])
        pts.append(c.at_param(t1)[0]); return Curve(pts)
    if c.closed:
        if not ts: return {"Segments": [c]}
        out = []
        for i in range(len(ts)):
            a, b = ts[i], (ts[i + 1] if i + 1 < len(ts) else ts[0] + n)
            if b <= n: out.append(sub(a, b))
            else:
                p1 = sub(a, n); p2 = sub(0, b - n); out.append(Curve(np.vstack([p1.p, p2.p[1:]])))
        return {"Segments": out}
    cuts = [0.0] + [t for t in ts if 0 < t < n] + [float(n)]
    return {"Segments": [sub(cuts[i], cuts[i + 1]) for i in range(len(cuts) - 1)]}


@comp("Intersect/Shape/Region Union", [("Curves", "list", NODEF), ("Plane", "item", None)], ["Result"])
def _runion(Curves, **k):
    from shapely.geometry import Polygon as SP
    from shapely.ops import unary_union
    cs = [as_curve(c) for c in Curves]
    P = as_plane(k.get("Plane")) if k.get("Plane") is not None else cs[0].planar_plane()
    M = np.linalg.inv(P.matrix())
    polys = []
    for c in cs:
        q = (M[:3, :3] @ c.p.T).T + M[:3, 3]; polys.append(SP(q[:, :2]).buffer(0))
    u = unary_union(polys); out = []
    for g in (u.geoms if hasattr(u, "geoms") else [u]):
        xy = np.array(g.exterior.coords)[:-1]
        out.append(Curve(P.to_world(np.c_[xy, np.zeros(len(xy))]), True))
    return {"Result": out}


@comp("Surface/Freeform/Boundary Surfaces", [("Edges", "list", NODEF)], ["Surfaces"])
def _bsrf(Edges):
    from shapely.geometry import Polygon as SP
    cs = [as_curve(c) for c in Edges]
    for c in cs:
        if not c.closed: raise Err("열린 곡선")
    P = cs[0].planar_plane(); M = np.linalg.inv(P.matrix())
    sp = [SP(((M[:3, :3] @ c.p.T).T + M[:3, 3])[:, :2]) for c in cs]
    order = sorted(range(len(cs)), key=lambda i: -sp[i].area); used = set(); out = []
    for i in order:
        if i in used: continue
        used.add(i); holes = []
        for j in order:
            if j not in used and sp[i].contains(sp[j]): holes.append(cs[j]); used.add(j)
        out.append(Region(cs[i], holes))
    return {"Surfaces": out}


@comp("Surface/Freeform/Extrude", [("Base", "item", NODEF), ("Direction", "item", Vec((0, 0, 1)))], ["Extrusion"])
def _extrude(Base, Direction):
    v = as_vec(Direction)
    if isinstance(Base, Region):
        f = []
        for loop in [Base.outer] + Base.holes: f += loop_faces(loop.p, v)
        f += [Base.outer.p, Base.outer.p + v]
        return {"Extrusion": Mesh(f, "holed" if Base.holes else "brep")}
    c = as_curve(Base)
    f = loop_faces(c.p, v) if c.closed else [np.array([c.p[i], c.p[i + 1], c.p[i + 1] + v, c.p[i] + v]) for i in range(len(c.p) - 1)]
    if c.closed: f += [c.p, c.p + v]
    return {"Extrusion": Mesh(f)}


@comp("Surface/Freeform/Pipe", [("Curve", "item", NODEF), ("Radius", "item", 1.0), ("Caps", "item", 0), ("Fit Rail", "item", True)], ["Pipe"])
def _pipe(**k):
    c = as_curve(k["Curve"]); r = as_num(k["Radius"]); f = []
    for s in c.segs():
        a, b = s.p; d = b - a
        if np.linalg.norm(d) < 1e-9: continue
        x = perp_to(d / np.linalg.norm(d)); P = Plane(a, x, np.cross(d / np.linalg.norm(d), x))
        f += cyl_faces(P, r, float(np.linalg.norm(d)), 10).faces
    return {"Pipe": [Mesh(f)]}


@comp("Surface/Primitive/Box 2Pt", [("Point A", "item", np.zeros(3)), ("Point B", "item", np.ones(3)), ("Plane", "item", Plane.world())], ["Box"])
def _box2(**k):
    P = as_plane(k["Plane"]); M = np.linalg.inv(P.matrix())
    a = M[:3, :3] @ as_pt(k["Point A"]) + M[:3, 3]; b = M[:3, :3] @ as_pt(k["Point B"]) + M[:3, 3]
    lo, hi = np.minimum(a, b), np.maximum(a, b)
    if np.any(hi - lo < 1e-9): raise Err("두께 0인 상자")
    return {"Box": box_faces(P, lo[0], hi[0], lo[1], hi[1], lo[2], hi[2])}


@comp("Surface/Primitive/Center Box", [("Base", "item", Plane.world()), ("X", "item", 1.0), ("Y", "item", 1.0), ("Z", "item", 1.0)], ["Box"])
def _cbox(**k):
    P = as_plane(k["Base"]); x, y, z = as_num(k["X"]), as_num(k["Y"]), as_num(k["Z"])
    return {"Box": box_faces(P, -x, x, -y, y, -z, z)}


@comp("Surface/Primitive/Cylinder", [("Base", "item", Plane.world()), ("Radius", "item", 1.0), ("Length", "item", 1.0)], ["Cylinder"])
def _cyl(**k): return {"Cylinder": cyl_faces(as_plane(k["Base"]), as_num(k["Radius"]), as_num(k["Length"]))}


@comp("Surface/Primitive/Sphere", [("Base", "item", Plane.world()), ("Radius", "item", 1.0)], ["Sphere"])
def _sph(**k):
    P = as_plane(k["Base"]); r = as_num(k["Radius"]); f = []
    la = np.linspace(-math.pi / 2, math.pi / 2, 7); lo = np.linspace(0, 2 * math.pi, 13)
    for i in range(6):
        for j in range(12):
            q = [(la[i], lo[j]), (la[i], lo[j + 1]), (la[i + 1], lo[j + 1]), (la[i + 1], lo[j])]
            f.append(P.to_world(np.array([[r * math.cos(a) * math.cos(b), r * math.cos(a) * math.sin(b), r * math.sin(a)] for a, b in q])))
    return {"Sphere": Mesh(f)}


@comp("Surface/Util/Cap Holes", [("Brep", "item", NODEF)], ["Brep"])
def _cap(Brep): return {"Brep": Brep}


# ------------------------------------------------------------------ 자주 쓰는 컴포넌트 (이름은 real_catalog_rhino8.txt와 test_ghsim.py가 대조)
# 실제 기본값을 확신할 수 없는 입력은 NODEF로 두어 "비어 있음" 경고가 나게 한다.
class Branches(list):
    """목록 하나에서 가지 여러 개가 나오는 출력 (Partition List)."""


def _num1(op):
    def f(Value): return {"Result": op(as_num(Value))}
    return f


def _sqrt(x):
    if x < 0: raise Err("음수의 제곱근")
    return math.sqrt(x)


def _power(a, b):
    try: r = a ** b
    except (ZeroDivisionError, OverflowError): raise Err("%g의 %g제곱을 계산할 수 없음" % (a, b))
    if isinstance(r, complex): raise Err("음수의 분수 제곱")
    return r


_VAL = [("Value", "item", NODEF)]
comp("Maths/Trig/Sine", _VAL, ["Result"])(_num1(math.sin))
comp("Maths/Trig/Cosine", _VAL, ["Result"])(_num1(math.cos))
comp("Maths/Trig/Tangent", _VAL, ["Result"])(_num1(math.tan))
comp("Maths/Operators/Absolute", _VAL, ["Result"])(_num1(abs))
comp("Maths/Polynomials/Square", _VAL, ["Result"])(_num1(lambda x: x * x))
comp("Maths/Polynomials/Square Root", _VAL, ["Result"])(_num1(_sqrt))
comp("Maths/Operators/Power", ABR, ["Result"])(lambda A, B: {"Result": _power(as_num(A), as_num(B))})
comp("Maths/Util/Minimum", ABR, ["Result"])(lambda A, B: {"Result": min(as_num(A), as_num(B))})
comp("Maths/Util/Maximum", ABR, ["Result"])(lambda A, B: {"Result": max(as_num(A), as_num(B))})
comp("Maths/Operators/Gate And", ABR, ["Result"])(lambda A, B: {"Result": as_bool(A) and as_bool(B)})
comp("Maths/Operators/Gate Not", [("A", "item", NODEF)], ["Result"])(lambda A: {"Result": not as_bool(A)})


@comp("Maths/Operators/Negative", _VAL, ["Result"])
def _neg(Value): return {"Result": Vec(-Value.v) if isinstance(Value, Vec) else -Value if isinstance(Value, np.ndarray) else -as_num(Value)}


@comp("Maths/Operators/Integer Division", ABR, ["Result"])
def _idiv(A, B):
    a, b = as_int(A), as_int(B)
    if b == 0: raise Err("0으로 나눔")
    q = abs(a) // abs(b)
    return {"Result": q if (a < 0) == (b < 0) else -q}


_TWO = [("First Number", "item", NODEF), ("Second Number", "item", NODEF)]


def _cmp(o1, f1, o2, f2):
    def f(**k):
        a, b = as_num(k["First Number"]), as_num(k["Second Number"]); return {o1: f1(a, b), o2: f2(a, b)}
    return f


for _k, _o1, _f1, _o2, _f2 in (
        ("Larger Than", "Larger than", lambda a, b: a > b, "… or Equal to", lambda a, b: a >= b),
        ("Smaller Than", "Smaller than", lambda a, b: a < b, "… or Equal to", lambda a, b: a <= b),
        ("Equality", "Equality", lambda a, b: a == b, "Inequality", lambda a, b: a != b)):
    comp("Maths/Operators/" + _k, _TWO, [_o1, _o2])(_cmp(_o1, _f1, _o2, _f2))


@comp("Maths/Operators/Mass Addition", [("Input", "list", NODEF)], ["Result", "Partial Results"])
def _mass(Input):
    vec = any(isinstance(x, (Vec, np.ndarray)) for x in Input)
    xs = [as_vec(x) if vec else as_num(x) for x in Input]; acc, out = xs[0], [xs[0]]
    for x in xs[1:]: acc = acc + x; out.append(acc)
    wrap = Vec if vec and isinstance(Input[0], Vec) else (lambda x: x)
    return {"Result": wrap(acc), "Partial Results": [wrap(x) for x in out]}


@comp("Maths/Trig/Degrees", [("Radians", "item", NODEF)], ["Degrees"])
def _deg(Radians): return {"Degrees": math.degrees(as_num(Radians))}


@comp("Maths/Util/Pi", [("Factor", "item", 1.0)], ["Output"])
def _pi(Factor): return {"Output": math.pi * as_num(Factor)}


@comp("Maths/Util/Round", [("Number", "item", NODEF)], ["Nearest", "Floor", "Ceiling"])
def _round(Number):
    x = as_num(Number); return {"Nearest": int(round(x)), "Floor": int(math.floor(x)), "Ceiling": int(math.ceil(x))}


def raw_dom(x): return (x[1], x[2]) if isinstance(x, tuple) and x[0] == "dom" else as_dom(x)


@comp("Maths/Domain/Bounds", [("Numbers", "list", NODEF)], ["Domain"])
def _bounds(Numbers):
    v = [as_num(x) for x in Numbers]; return {"Domain": ("dom", min(v), max(v))}


@comp("Maths/Domain/Deconstruct Domain", [("Domain", "item", NODEF)], ["Start", "End"])
def _ddom(Domain):
    a, b = raw_dom(Domain); return {"Start": a, "End": b}


@comp("Maths/Domain/Divide Domain", [("Domain", "item", ("dom", 0.0, 1.0)), ("Count", "item", 10)], ["Segments"])
def _divdom(Domain, Count):
    a, b = raw_dom(Domain); n = as_int(Count)
    if n < 1: raise Err("Count < 1")
    t = [a + (b - a) * i / n for i in range(n + 1)]
    return {"Segments": [("dom", t[i], t[i + 1]) for i in range(n)]}


@comp("Maths/Domain/Remap Numbers", [("Value", "item", NODEF), ("Source", "item", ("dom", 0.0, 1.0)), ("Target", "item", ("dom", 0.0, 1.0))], ["Mapped", "Clipped"])
def _remap(Value, Source, Target):
    a, b = raw_dom(Source); c, d = raw_dom(Target)
    if a == b: raise Err("Source 구간 길이 0")
    r = c + (as_num(Value) - a) / (b - a) * (d - c)
    return {"Mapped": r, "Clipped": min(max(r, min(c, d)), max(c, d))}


# ---- 목록
_LST = ("List", "list", NODEF)


def _at(i, n, wrap):
    if n and as_bool(wrap): return i % n
    if not 0 <= i < n: raise Err("순번 %d 가 목록(%d개) 밖" % (i, n))
    return i


@comp("Sets/List/List Item", [_LST, ("Index", "item", 0), ("Wrap", "item", True)], ["Item"])
def _litem(List, Index, Wrap): return {"Item": List[_at(as_int(Index), len(List), Wrap)]}


@comp("Sets/List/Reverse List", [_LST], ["List"])
def _lrev(List): return {"List": List[::-1]}


@comp("Sets/List/Split List", [_LST, ("Index", "item", NODEF)], ["List A", "List B"])
def _lsplit(List, Index):
    i = max(as_int(Index), 0); return {"List A": List[:i], "List B": List[i:]}


@comp("Sets/List/Sub List", [_LST, ("Domain", "item", NODEF), ("Wrap", "item", True)], ["List", "Index"])
def _lsub(List, Domain, Wrap):
    a, b = (as_int(x) for x in raw_dom(Domain)); n = len(List); st = 1 if b >= a else -1
    ix = [_at(i, n, True) if as_bool(Wrap) else i for i in range(a, b + st, st) if as_bool(Wrap) or 0 <= i < n]
    return {"List": [List[i] for i in ix], "Index": ix}


@comp("Sets/List/Sort List", [("Keys", "list", NODEF), ("Values A", "list", None)], ["Keys", "Values A"])
def _lsort(**k):
    K = [as_num(x) for x in k["Keys"]]; V = k["Values A"]; novals = len(V) == 1 and V[0] is None; o = sorted(range(len(K)), key=lambda i: K[i])
    if not novals and len(V) != len(K): raise Err("Keys %d개와 Values %d개의 수가 다름" % (len(K), len(V)))
    return {"Keys": [K[i] for i in o], "Values A": [] if novals else [V[i] for i in o]}


@comp("Sets/List/Partition List", [_LST, ("Size", "list", NODEF)], ["Chunks"])
def _lpart(List, Size):
    z = [as_int(x) for x in Size]; out, i, j = Branches(), 0, 0
    if min(z) < 1: raise Err("Size < 1")
    while i < len(List): n = z[j % len(z)]; out.append(List[i:i + n]); i += n; j += 1
    return {"Chunks": out}


@comp("Sets/Sequence/Cull Pattern", [_LST, ("Cull Pattern", "list", NODEF)], ["List"])
def _cullp(**k):
    P = [as_bool(p) for p in k["Cull Pattern"]]; return {"List": [x for i, x in enumerate(k["List"]) if P[i % len(P)]]}


@comp("Sets/Sequence/Cull Index", [_LST, ("Indices", "list", NODEF), ("Wrap", "item", True)], ["List"])
def _culli(List, Indices, Wrap):
    bad = {_at(as_int(i), len(List), Wrap) for i in Indices}; return {"List": [x for i, x in enumerate(List) if i not in bad]}


@comp("Sets/Sequence/Cull Nth", [_LST, ("Cull frequency", "item", NODEF)], ["List"])
def _culln(**k):
    n = as_int(k["Cull frequency"])
    if n < 1: raise Err("Cull frequency < 1")
    return {"List": [x for i, x in enumerate(k["List"]) if (i + 1) % n]}


@comp("Sets/Sequence/Repeat Data", [("Data", "list", NODEF), ("Length", "item", NODEF)], ["Data"])
def _repeat(Data, Length): return {"Data": [Data[i % len(Data)] for i in range(as_int(Length))]}


@comp("Sets/Sequence/Duplicate Data", [("Data", "list", NODEF), ("Number", "item", 2), ("Order", "item", True)], ["Data"])
def _dup(Data, Number, Order):
    n = as_int(Number); return {"Data": Data * n if as_bool(Order) else [x for x in Data for _ in range(n)]}


# ---- 점·벡터·평면
@comp("Vector/Point/Distance", [("Point A", "item", NODEF), ("Point B", "item", NODEF)], ["Distance"])
def _dist(**k): return {"Distance": float(np.linalg.norm(as_pt(k["Point A"]) - as_pt(k["Point B"])))}


def _unit(v):
    L = np.linalg.norm(v)
    if L < 1e-12: raise Err("벡터 길이 0")
    return v / L


comp("Vector/Vector/Unit Vector", [("Vector", "item", NODEF)], ["Vector"])(lambda Vector: {"Vector": Vec(_unit(as_vec(Vector)))})
comp("Vector/Vector/Amplitude", [("Vector", "item", NODEF), ("Amplitude", "item", NODEF)], ["Vector"])(
    lambda Vector, Amplitude: {"Vector": Vec(_unit(as_vec(Vector)) * as_num(Amplitude))})
comp("Vector/Vector/Vector Length", [("Vector", "item", NODEF)], ["Length"])(lambda Vector: {"Length": float(np.linalg.norm(as_vec(Vector)))})
_V2 = [("Vector A", "item", NODEF), ("Vector B", "item", NODEF), ("Unitize", "item", False)]


def _vv(op):
    def f(**k):
        v = op(as_vec(k["Vector A"]), as_vec(k["Vector B"]))
        if as_bool(k["Unitize"]): v = _unit(v)
        return {"Vector": Vec(v), "Length": float(np.linalg.norm(v))}
    return f


comp("Vector/Vector/Addition", _V2, ["Vector", "Length"])(_vv(lambda a, b: a + b))
comp("Vector/Vector/Cross Product", _V2, ["Vector", "Length"])(_vv(np.cross))


@comp("Vector/Vector/Dot Product", _V2, ["Dot product"])
def _dot(**k):
    a, b = as_vec(k["Vector A"]), as_vec(k["Vector B"])
    if as_bool(k["Unitize"]): a, b = _unit(a), _unit(b)
    return {"Dot product": float(a @ b)}


comp("Vector/Plane/XZ Plane", [("Origin", "item", np.zeros(3))], ["Plane"])(lambda Origin: {"Plane": Plane(as_pt(Origin), (1, 0, 0), (0, 0, 1))})
comp("Vector/Plane/YZ Plane", [("Origin", "item", np.zeros(3))], ["Plane"])(lambda Origin: {"Plane": Plane(as_pt(Origin), (0, 1, 0), (0, 0, 1))})


@comp("Vector/Plane/Deconstruct Plane", [("Plane", "item", NODEF)], ["Origin", "X-Axis", "Y-Axis", "Z-Axis"])
def _dpl(**k):
    P = as_plane(k["Plane"]); return {"Origin": P.o, "X-Axis": Vec(P.x), "Y-Axis": Vec(P.y), "Z-Axis": Vec(P.z)}


@comp("Vector/Plane/Plane Offset", [("Base Plane", "item", NODEF), ("Offset", "item", NODEF)], ["Plane"])
def _ploff(**k):
    P = as_plane(k["Base Plane"]); return {"Plane": Plane(P.o + P.z * as_num(k["Offset"]), P.x, P.y)}


@comp("Vector/Plane/Rotate Plane", [("Plane", "item", NODEF), ("Angle", "item", NODEF)], ["Plane"])
def _plrot(**k):
    P = as_plane(k["Plane"]); return {"Plane": P.xf(rot_matrix(P.z, as_num(k["Angle"]), P.o))}


# ---- 곡선
def _circle(P, r):
    if r <= 0: raise Err("반지름이 0 이하")
    a = np.arange(72) * 2 * math.pi / 72
    return Curve(P.to_world(np.c_[r * np.cos(a), r * np.sin(a), np.zeros(72)]), True)


@comp("Curve/Primitive/Circle", [("Plane", "item", Plane.world()), ("Radius", "item", 1.0)], ["Circle"])
def _circ(**k): return {"Circle": _circle(as_plane(k["Plane"]), as_num(k["Radius"]))}


@comp("Curve/Primitive/Circle CNR", [("Center", "item", np.zeros(3)), ("Normal", "item", Vec((0, 0, 1))), ("Radius", "item", 1.0)], ["Circle"])
def _circn(Center, Normal, Radius):
    z = _unit(as_vec(Normal)); x = perp_to(z); return {"Circle": _circle(Plane(as_pt(Center), x, np.cross(z, x)), as_num(Radius))}


def _spline_out(p, closed):
    c = Curve(p, closed); return {"Curve": c, "Length": c.length(), "Domain": ("dom", 0.0, float(len(c.verts()) - 1))}


@comp("Curve/Spline/Interpolate", [("Vertices", "list", NODEF), ("Degree", "item", 3), ("Periodic", "item", False), ("KnotStyle", "item", 0)], ["Curve", "Length", "Domain"])
def _interp(Vertices, Degree, Periodic, KnotStyle):
    """점을 모두 지나는 매끈한 3차 곡선 (매듭 간격은 균일, 끝은 자연 조건으로 근사)."""
    q = np.array([as_pt(v) for v in Vertices]); per = as_bool(Periodic)
    if len(q) > 2 and np.allclose(q[0], q[-1]): q = q[:-1]; per = True
    n = len(q)
    if n < 2: raise Err("점 2개 미만")
    if n == 2 or as_int(Degree) == 1: return _spline_out(q, per and n > 2)
    A = np.zeros((n, n)); R = np.zeros((n, 3))
    for i in range(n):
        if not per and i in (0, n - 1): A[i, i] = 1; continue
        A[i, i] += 4; A[i, (i - 1) % n] += 1; A[i, (i + 1) % n] += 1
        R[i] = 6 * (q[(i + 1) % n] - 2 * q[i] + q[i - 1])
    m = np.linalg.solve(A, R); out = []; t = np.arange(8)[:, None] / 8.0; u = 1 - t
    for i in range(n if per else n - 1):
        j = (i + 1) % n
        out.append(u * q[i] + t * q[j] + ((u ** 3 - u) * m[i] + (t ** 3 - t) * m[j]) / 6)
    if not per: out.append(q[-1:])
    return _spline_out(np.vstack(out), per)


@comp("Curve/Spline/Nurbs Curve", [("Vertices", "list", NODEF), ("Degree", "item", 3), ("Periodic", "item", False)], ["Curve", "Length", "Domain"])
def _nurbs(Vertices, Degree, Periodic):
    """균일 B-스플라인. 조절점이 모자라면 차수를 낮춘다."""
    q = np.array([as_pt(v) for v in Vertices]); n = len(q); per = as_bool(Periodic)
    if n < 2: raise Err("점 2개 미만")
    d = max(1, min(as_int(Degree), n - 1))
    if per:
        q = np.vstack([q, q[:d]]); kn = np.arange(len(q) + d + 1, dtype=float)
    else:
        kn = np.r_[np.zeros(d), np.arange(n - d + 1), np.full(d, n - d)].astype(float)
    a, b = kn[d], kn[len(q)]; out = []
    for x in np.linspace(a, b, int(b - a) * 8 + 1):
        s = min(int(np.searchsorted(kn, x, "right")) - 1, len(q) - 1); c = [q[j + s - d].copy() for j in range(d + 1)]
        for r in range(1, d + 1):
            for j in range(d, r - 1, -1):
                lo, hi = kn[j + s - d], kn[j + 1 + s - r]; w = (x - lo) / (hi - lo); c[j] = (1 - w) * c[j - 1] + w * c[j]
        out.append(c[d])
    return _spline_out(np.array(out), per)


@comp("Curve/Analysis/Curve Middle", [("Curve", "item", NODEF)], ["Midpoint"])
def _cmid(**k):
    c = as_curve(k["Curve"]); return {"Midpoint": c.at_param(c.param_at_length(c.length() / 2))[0]}


# ---- 면
def _resample(c, n):
    L = c.length(); return np.array([c.at_param(c.param_at_length(L * i / n))[0] for i in range(n if c.closed else n + 1)])


def _strip(curves):
    """단면 곡선 사이를 곧은 띠로 잇는다 (실제 Loft의 Normal은 단면 사이도 매끈하게 휜다)."""
    if len(curves) < 2: raise Err("곡선 2개 미만")
    if len({c.closed for c in curves}) > 1: raise Err("열린 곡선과 닫힌 곡선이 섞임")
    if len({len(c.p) for c in curves}) == 1: rows = [c.p for c in curves]
    else:
        n = max(len(c.p) for c in curves); rows = [_resample(c, n) for c in curves]
    m = len(rows[0]); f = []
    for a, b in zip(rows, rows[1:]):
        for i in range(m if curves[0].closed else m - 1):
            j = (i + 1) % m; f.append(np.array([a[i], a[j], b[j], b[i]]))
    return Mesh(f, "surface")


@comp("Surface/Freeform/Loft", [("Curves", "list", NODEF), ("Options", "item", None)], ["Loft"])
def _loft(Curves, Options): return {"Loft": _strip([as_curve(c) for c in Curves])}


@comp("Surface/Freeform/Ruled Surface", [("Curve A", "item", NODEF), ("Curve B", "item", NODEF)], ["Surface"])
def _ruled(**k): return {"Surface": _strip([as_curve(k["Curve A"]), as_curve(k["Curve B"])])}


@comp("Surface/Freeform/4Point Surface", [("Corner A", "item", NODEF), ("Corner B", "item", NODEF), ("Corner C", "item", NODEF), ("Corner D", "item", None)], ["Surface"])
def _srf4(**k): return {"Surface": Mesh([np.array([as_pt(k["Corner " + c]) for c in "ABCD" if k["Corner " + c] is not None])], "surface")}


@comp("Surface/Primitive/Domain Box", [("Base", "item", Plane.world()), ("X", "item", NODEF), ("Y", "item", NODEF), ("Z", "item", NODEF)], ["Box"])
def _dbox(**k):
    d = [as_dom(k[a]) for a in "XYZ"]
    if any(abs(b - a) < 1e-9 for a, b in d): raise Err("두께 0인 상자")
    return {"Box": box_faces(as_plane(k["Base"]), *(v for q in d for v in q))}


@comp("Surface/Analysis/Area", [("Geometry", "item", NODEF)], ["Area", "Centroid"])
def _area(Geometry):
    g = Geometry
    if isinstance(g, Curve):
        if not g.closed: raise Err("열린 곡선은 넓이가 없음")
        loops = [(g.p, 1)]
    elif isinstance(g, Region): loops = [(g.outer.p, 1)] + [(h.p, -1) for h in g.holes]
    elif isinstance(g, Mesh):
        if g.kind == "holed": raise Err("구멍 난 입체의 넓이는 검사기가 아직 계산하지 못함")
        loops = [(f, 1) for f in g.faces]
    else: raise Err("%s → 넓이 불가" % type(g).__name__)
    A, C = 0.0, np.zeros(3)
    for p, s in loops:
        cr = np.cross(p[1:-1] - p[0], p[2:] - p[0]) / 2; n = cr.sum(0); L = np.linalg.norm(n)
        if L < 1e-12: continue
        a = cr @ (n / L); A += s * a.sum(); C += s * (a[:, None] * (p[0] + p[1:-1] + p[2:]) / 3).sum(0)
    if A < 1e-12: raise Err("넓이 0")
    return {"Area": float(A), "Centroid": C / A}


# ---- 변형
@comp("Transform/Array/Linear Array", [("Geometry", "item", NODEF), ("Direction", "item", NODEF), ("Count", "item", NODEF)], ["Geometry", "Transform"])
def _larr(Geometry, Direction, Count):
    d = as_vec(Direction); Ms = []
    for i in range(as_int(Count)): M = np.eye(4); M[:3, 3] = d * i; Ms.append(M)
    return {"Geometry": [_geo_xf(Geometry, M) for M in Ms], "Transform": Ms}


@comp("Transform/Euclidean/Mirror", [("Geometry", "item", NODEF), ("Plane", "item", NODEF)], ["Geometry", "Transform"])
def _mirror(**k):
    P = as_plane(k["Plane"]); M = np.eye(4); M[:3, :3] -= 2 * np.outer(P.z, P.z); M[:3, 3] = 2 * P.z * (P.z @ P.o)
    return {"Geometry": _geo_xf(k["Geometry"], M), "Transform": M}


@comp("Transform/Euclidean/Rotate Axis", [("Geometry", "item", NODEF), ("Angle", "item", NODEF), ("Axis", "item", NODEF)], ["Geometry", "Transform"])
def _rotax(Geometry, Angle, Axis):
    v = as_curve(Axis).verts(); M = rot_matrix(_unit(v[-1] - v[0]), as_num(Angle), v[0]); return {"Geometry": _geo_xf(Geometry, M), "Transform": M}


@comp("Transform/Euclidean/Rotate 3D", [("Geometry", "item", NODEF), ("Angle", "item", NODEF), ("Center", "item", np.zeros(3)), ("Axis", "item", Vec((0, 0, 1)))], ["Geometry", "Transform"])
def _rot3(Geometry, Angle, Center, Axis):
    M = rot_matrix(_unit(as_vec(Axis)), as_num(Angle), as_pt(Center)); return {"Geometry": _geo_xf(Geometry, M), "Transform": M}


@comp("Transform/Affine/Scale NU", [("Geometry", "item", NODEF), ("Plane", "item", Plane.world()), ("Scale X", "item", 1.0), ("Scale Y", "item", 1.0), ("Scale Z", "item", 1.0)], ["Geometry", "Transform"])
def _snu(**k):
    W = as_plane(k["Plane"]).matrix(); M = W @ np.diag([as_num(k["Scale " + a]) for a in "XYZ"] + [1.0]) @ np.linalg.inv(W)
    return {"Geometry": _geo_xf(k["Geometry"], M), "Transform": M}


# 트리 접근 컴포넌트 (특별 처리): 이름 → 입력 이름들
TREE_COMPS = {"Sets/Tree/Merge": ["Data 1", "Data 2"], "Sets/Tree/Flip Matrix": ["Data"], "Sets/Tree/Graft Tree": ["Tree"], "Sets/Tree/Flatten Tree": ["Tree"]}


# ------------------------------------------------------------------ 데이터 트리 실행
def graft(tree):
    out = OrderedDict()
    for p, items in tree.items():
        for i, x in enumerate(items): out[p + (i,)] = [x]
    return out


def flatten(tree):
    return OrderedDict([((0,), [x for items in tree.values() for x in items])])


def merge_trees(trees):
    """여러 트리를 같은 가지끼리 차례로 이어 새 트리로 만든다(받은 트리는 바꾸지 않는다). 가지는 번호순."""
    out = {}
    for t in trees:
        for p, items in t.items(): out.setdefault(p, []).extend(items)
    return OrderedDict((p, out[p]) for p in sorted(out))


def run_tree_comp(key, ins):
    if key == "Sets/Tree/Graft Tree": return {"Tree": graft(ins.get("Tree", {}))}
    if key == "Sets/Tree/Flatten Tree": return {"Tree": flatten(ins.get("Tree", {}))}
    if key == "Sets/Tree/Merge":
        return {"Result": merge_trees([ins.get(name, {}) for name in ("Data 1", "Data 2")])}
    if key == "Sets/Tree/Flip Matrix":
        t = ins["Data"]; br = list(t.values()); paths = list(t.keys())
        if not br: return {"Data": OrderedDict()}
        n = max(len(b) for b in br)
        pre = paths[0][:-1] if len(paths[0]) > 1 else ()
        out = OrderedDict()
        for j in range(n): out[pre + (j,)] = [b[j] for b in br if j < len(b)]
        return {"Data": out}


# 목록(가지)으로 나가는 출력. 나머지는 한 번 계산에 값 하나 (test_ghsim.py가 실제 목록과 대조).
LIST_OUTS = {
    "Sets/Sequence/Series": ["Series"], "Sets/Sequence/Range": ["Range"], "Sets/Sequence/Cull Pattern": ["List"], "Sets/Sequence/Cull Index": ["List"],
    "Sets/Sequence/Cull Nth": ["List"], "Sets/Sequence/Repeat Data": ["Data"], "Sets/Sequence/Duplicate Data": ["Data"],
    "Sets/List/Shift List": ["List"], "Sets/List/Dispatch": ["List A", "List B"], "Sets/List/Reverse List": ["List"], "Sets/List/Split List": ["List A", "List B"],
    "Sets/List/Sub List": ["List", "Index"], "Sets/List/Sort List": ["Keys", "Values A"], "Sets/List/Partition List": ["Chunks"],
    "Maths/Operators/Mass Addition": ["Partial Results"], "Maths/Domain/Divide Domain": ["Segments"],
    "Curve/Util/Explode": ["Segments", "Vertices"], "Curve/Division/Divide Curve": ["Points", "Tangents", "Parameters"],
    "Curve/Division/Divide Length": ["Points", "Tangents", "Parameters"], "Curve/Division/Shatter": ["Segments"],
    "Intersect/Shape/Region Union": ["Result"], "Surface/Freeform/Boundary Surfaces": ["Surfaces"], "Surface/Freeform/Pipe": ["Pipe"],
    "Transform/Array/Linear Array": ["Geometry", "Transform"]}


def path_text(p): return "{%s}" % ";".join(map(str, p))


def run_comp(key, ins_spec, outs, f, trees, msgs):
    """trees: name → OrderedDict(path → list).
    계산에 실패한 자리는 그래스호퍼처럼 빈 값(None)으로 남겨 뒤 항목의 순번이 밀리지 않게 한다."""
    tr = {}; given = {n for n, t in trees.items() if t and any(len(v) for v in t.values())}
    for name, acc, default in ins_spec:
        t = trees.get(name)
        if not t or all(len(v) == 0 for v in t.values()):
            if default is NODEF:
                msgs.append(("warning", "입력 '%s' 비어 있음" % name)); return {o: OrderedDict() for o in outs}
            if default is None:
                t = OrderedDict([((0,), [None])])
            else:
                t = OrderedDict([((0,), list(default) if acc == "list" and isinstance(default, list) else [default])])
        tr[name] = t
    nb = max(len(t) for t in tr.values())
    master = next(n for n, a, d in ins_spec if len(tr[n]) == nb)
    mpaths = list(tr[master].keys())
    out = {o: OrderedDict() for o in outs}
    nerr = nskip = 0
    for b in range(nb):
        path = mpaths[b]
        br = {}
        for name, acc, d in ins_spec:
            vals = list(tr[name].values()); br[name] = vals[min(b, len(vals) - 1)]
        items = [n for n, a, d in ins_spec if a == "item"]
        if any(len(br[n]) == 0 for n in br):  # 빈 가지도 자리는 남긴다
            for o in outs: out[o].setdefault(path, [])
            continue
        for name, acc, d in ins_spec:
            # 목록을 옮기기만 하는 Sets 컴포넌트는 빈 값도 그대로 옮긴다. 계산에 쓰는 목록에서는 빼고 알린다.
            if acc == "list" and name in given and not (key.startswith("Sets/") and name in ("List", "Data", "Values A")):
                keep = [x for x in br[name] if x is not None]; nskip += len(br[name]) - len(keep); br[name] = keep
        n_it = max([len(br[n]) for n in items] or [1])
        res = []
        for i in range(n_it):
            kw = {}
            for name, acc, d in ins_spec:
                kw[name] = br[name] if acc == "list" else br[name][min(i, len(br[name]) - 1)]
            if any(name in given and (kw[name] is None if acc == "item" else not kw[name]) for name, acc, d in ins_spec):
                res.append(None); continue
            try:
                res.append(call(f, kw))
            except Err as ex:
                nerr += 1
                if nerr <= 3: msgs.append(("error", str(ex) + (" [가지 %s의 %d번 항목]" % (path_text(path), i) if nb > 1 or n_it > 1 else "")))
                res.append(None)
        for o in outs:
            for i, r in enumerate(res):
                if r is None: v = [] if o in LIST_OUTS.get(key, ()) else None
                else: v = r.get(o)
                if isinstance(v, Branches):
                    for j, sub in enumerate(v): out[o][path + ((i,) if n_it > 1 else ()) + (j,)] = list(sub)
                elif isinstance(v, list):
                    p = path + (i,) if n_it > 1 else path
                    out[o].setdefault(p, []).extend(v)
                else:
                    out[o].setdefault(path, []).append(v)
    if nerr > 3: msgs.append(("error", "… 외 %d건 더" % (nerr - 3)))
    if nskip: msgs.append(("warning", "목록 입력의 빈 값 %d개를 빼고 계산함 (앞 단계에서 계산에 실패한 자리)" % nskip))
    return out


def call(f, kw):
    return f(**kw)


# ------------------------------------------------------------------ 그래프 실행
class Sim(object):
    def __init__(self, graph, catalog=None):
        self.g = B.normalize_graph(graph)
        self.nodes = OrderedDict((n["id"], n) for n in self.g["nodes"])
        self.out = {}
        self.msgs = {}
        self.cat = catalog

    def param_value(self, n):
        c = n["component"]
        if c.endswith("Number Slider"):
            v = n.get("slider_value", 0); return [int(round(v)) if n.get("slider_integer") else float(v)]
        if c.endswith("Boolean Toggle"): return [bool(n.get("toggle"))]
        if c.endswith("Panel"):
            vals = []
            for line in (n.get("text") or "").splitlines():
                s = line.strip()
                if not s: continue
                try: vals.append(float(s))
                except ValueError: vals.append(s)
            return vals
        return []

    def resolve_key(self, c):
        if c in COMPS or c in TREE_COMPS or c.startswith("Params/"): return c
        name = c.split("/")[-1]
        cands = [k for k in list(COMPS) + list(TREE_COMPS) if k.split("/")[-1] == name]
        return cands[0] if len(cands) == 1 else c

    def run(self):
        incoming = {}
        for w in self.g["wires"]: incoming.setdefault(w["to_node"], []).append(w)
        done = set(); order = []
        ids = list(self.nodes)
        while len(done) < len(ids):
            prog = False
            for i in ids:
                if i in done: continue
                if all(w["from_node"] in done or w["from_node"] not in self.nodes for w in incoming.get(i, [])):
                    order.append(i); done.add(i); prog = True
            if not prog: raise RuntimeError("순환 연결")
        for nid in order:
            n = self.nodes[nid]; key = self.resolve_key(n["component"]); msgs = self.msgs.setdefault(nid, [])
            if key.startswith("Params/"):
                ws = incoming.get(nid)
                self.out[nid] = {"": self.gather(ws, "", msgs) if ws else OrderedDict([((0,), self.param_value(n))])}; continue
            by_input = OrderedDict()
            for w in incoming.get(nid, []): by_input.setdefault(self.in_name(key, w["to_input"]), []).append(w)
            trees = {name: self.gather(ws, name, msgs) for name, ws in by_input.items()}
            if key in TREE_COMPS:
                self.out[nid] = run_tree_comp(key, trees)
            elif key in COMPS:
                ins, outs, f = COMPS[key]
                self.out[nid] = run_comp(key, ins, outs, f, trees, msgs)
            else:
                msgs.append(("error", "검사기가 아직 계산하지 못하는 컴포넌트예요: %s (정의가 틀렸다는 뜻은 아니에요)" % key)); self.out[nid] = {}
        return self

    def in_name(self, key, ref):
        names = [i[0] for i in COMPS[key][0]] if key in COMPS else TREE_COMPS.get(key, [])
        i = B.match_param([(n, n) for n in names], ref)
        return names[i] if i is not None else ref

    def gather(self, ws, name, msgs):
        """한 입력에 꽂힌 선들의 값. 그래스호퍼는 먼저 모두 합친 뒤 입력에 걸린 Graft/Flatten을 한 번 적용한다."""
        t = self.fetch(ws[0]) if len(ws) == 1 else merge_trees([self.fetch(w) for w in ws])
        kinds = [w.get("mapping") or "none" for w in ws]
        m = ([k for k in kinds if k != "none"] or ["none"])[-1]  # 빌더와 같이 마지막에 정한 것이 남는다
        if len(set(kinds)) > 1:
            msgs.append(("warning", "입력 '%s'에 모인 선 %d개의 mapping이 서로 달라요. 그래스호퍼는 입력 하나에 하나만 적용해서 모두 %s로 계산함 (따로 하려면 Graft Tree·Flatten Tree를 앞에 두세요)" % (name, len(ws), m)))
        return graft(t) if m == "graft" else flatten(t) if m == "flatten" else t

    def fetch(self, w):
        o = self.out.get(w["from_node"], {})
        n = self.nodes[w["from_node"]]; key = self.resolve_key(n["component"])
        if key.startswith("Params/"): t = o.get("", OrderedDict())
        else:
            names = list(o.keys())
            i = B.match_param([(x, x) for x in names], w.get("from_output"))
            t = o[names[i]] if i is not None else OrderedDict()
        return t

    def items(self, nid, out=None):
        o = self.out.get(nid, {})
        if not o: return []
        t = o[out] if out else next(iter(o.values()))
        return [x for v in t.values() for x in v if x is not None]

    def problems(self):
        r = []
        for nid, ms in self.msgs.items():
            for lv, m in ms:
                r.append("%s %s (%s): %s" % (lv.upper(), nid, self.nodes[nid].get("nickname") or self.nodes[nid]["component"].split("/")[-1], m))
        return r

    # ---- Bake 흉내: (면 목록, 재료) ----
    def baked(self):
        geo = []
        for nid in B.bake_targets(self.g):
            mat = self.nodes[nid].get("material", "")
            for x in self.items(nid): geo.append((x, mat, nid))
        for bl in self.g.get("blocks", []):
            parts = []
            for pid in bl["parts"]:
                for x in self.items(pid): parts.append((x, self.nodes[pid].get("material", ""), pid))
            planes = [p if isinstance(p, Plane) else Plane.world(p) for p in self.items(bl["at"])
                      if isinstance(p, Plane) or (isinstance(p, np.ndarray) and p.shape == (3,))]
            for P in planes:
                M = P.matrix()
                for x, mat, pid in parts: geo.append((xform(x, M), mat, bl["name"]))
        return geo


# ------------------------------------------------------------------ 그리기
MATCOL = {"steel": (95, 100, 110), "concrete": (200, 198, 192), "glass": (150, 185, 215), "aluminum": (175, 178, 182),
          "spandrel": (70, 75, 82), "wood": (170, 130, 90), "stone": (190, 180, 165), "": (160, 160, 160)}


def faces_of(x):
    if isinstance(x, Mesh): return x.faces
    if isinstance(x, Region): return x.faces()
    return []


def lines_of(x):
    if isinstance(x, Curve): return [x.verts()]
    return []


def render(geo, path, size=(1600, 1600), eye_dir=(1.0, -1.3, 0.55), fov=1.0, target=None, dist=None, clip_box=None, title=""):
    from PIL import Image, ImageDraw
    F, C, L = [], [], []
    for x, mat, _ in geo:
        for f in faces_of(x):
            if clip_box is not None and not (np.all(f.min(0) >= clip_box[0]) and np.all(f.max(0) <= clip_box[1])): continue
            F.append(f); C.append(MATCOL.get(mat, MATCOL[""]))
        for l in lines_of(x): L.append(l)
    if not F and not L: return 0
    allp = np.vstack(F + L)
    lo, hi = allp.min(0), allp.max(0)
    tgt = np.asarray(target, float) if target is not None else (lo + hi) / 2
    ed = np.asarray(eye_dir, float); ed /= np.linalg.norm(ed)
    R = np.linalg.norm(hi - lo) / 2
    d = dist if dist else R / math.tan(fov / 2) * 1.05
    eye = tgt + ed * d
    fw = -ed; up = np.array([0, 0, 1.0]); rt = np.cross(fw, up); rt /= np.linalg.norm(rt); up2 = np.cross(rt, fw)
    W, H = size; foc = (W / 2) / math.tan(fov / 2)
    light = np.array([0.5, -0.8, 0.9]); light /= np.linalg.norm(light)
    items = []
    for f, c in zip(F, C):
        q = f - eye; z = q @ fw
        if np.any(z <= 1): continue
        sx = W / 2 + foc * (q @ rt) / z; sy = H / 2 - foc * (q @ up2) / z
        n = np.cross(f[1] - f[0], f[2] - f[0]) if len(f) >= 3 else np.zeros(3)
        if len(f) > 3:
            n = np.zeros(3)
            for i in range(len(f)):
                a, b = f[i], f[(i + 1) % len(f)]
                n += np.array([(a[1] - b[1]) * (a[2] + b[2]), (a[2] - b[2]) * (a[0] + b[0]), (a[0] - b[0]) * (a[1] + b[1])])
        nn = np.linalg.norm(n)
        sh = 0.55 + 0.45 * abs(n @ light) / nn if nn > 0 else 0.7
        col = tuple(int(min(255, ch * sh)) for ch in c)
        items.append((float(z.mean()), list(zip(sx.tolist(), sy.tolist())), col))
    items.sort(key=lambda t: -t[0])
    im = Image.new("RGB", (W, H), (250, 250, 250)); dr = ImageDraw.Draw(im)
    for _, pts, col in items:
        if len(pts) >= 3: dr.polygon(pts, fill=col, outline=tuple(max(0, v - 35) for v in col))
    for l in L:
        q = l - eye; z = q @ fw
        if np.any(z <= 1): continue
        sx = W / 2 + foc * (q @ rt) / z; sy = H / 2 - foc * (q @ up2) / z
        dr.line(list(zip(sx.tolist(), sy.tolist())), fill=(40, 90, 200), width=1)
    if title: dr.text((20, 20), title, fill=(0, 0, 0))
    im.save(path)
    return len(items)


if __name__ == "__main__":
    g = json.load(open(sys.argv[1], encoding="utf-8"))
    s = Sim(g).run()
    for p in s.problems(): print(p)
    geo = s.baked()
    print("bake geometry:", len(geo))
    if len(sys.argv) > 2:
        print("faces:", render(geo, sys.argv[2]))

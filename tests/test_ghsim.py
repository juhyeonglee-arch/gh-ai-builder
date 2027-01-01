# -*- coding: utf-8 -*-
"""검사기(ghsim) 컴포넌트 시험: 이름·입출력을 Rhino 8 실제 목록과 대조하고, 값을 손으로 구한 답과 맞춘다."""
import math, os, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_examples_real as CR
import ghsim as S

REAL = {e["key"]: e for e in CR.load(os.path.join(HERE, "real_catalog_rhino8.txt"))}

# 1. 검사기의 모든 컴포넌트가 실제 목록과 같은 이름·순서·목록 여부를 쓴다
for key, (ins, outs, _) in S.COMPS.items():
    assert key in REAL, "실제 목록에 없음: " + key
    assert [(n, a) for n, a, _ in ins] == [(i[0], i[3]) for i in REAL[key]["inputs"]], "입력이 다름: " + key
    assert outs == [o[0] for o in REAL[key]["outputs"]], "출력이 다름: " + key
    assert S.LIST_OUTS.get(key, []) == [o[0] for o in REAL[key]["outputs"] if o[3] != "item"], "목록 출력이 다름: " + key
for key, ins in S.TREE_COMPS.items():
    assert set(ins) <= {i[0] for i in REAL[key]["inputs"]}, "입력이 다름: " + key


def run(key, **kw):
    """컴포넌트 하나 계산. 입력은 이름=목록(가지 1개). 돌려주는 값: ({출력: [가지 목록]}, 메시지)"""
    ins, outs, f = S.COMPS[key]
    names = {n.replace(" ", "_").replace("-", "_"): n for n, _, _ in ins}
    msgs = []
    out = S.run_comp(key, ins, outs, f, {names[k]: {(0,): v} for k, v in kw.items()}, msgs)
    return {o: list(t.values()) for o, t in out.items()}, msgs


def eq(key, out, want, **kw):
    r, msgs = run(key, **kw)
    assert not msgs, (key, msgs)
    got = r[out]
    assert len(got) == len(want) and all(len(a) == len(b) and all(np.allclose(getattr(x, "v", x), y) for x, y in zip(a, b)) for a, b in zip(got, want)), (key, got, want)


def fails(key, **kw):
    assert any(lv == "error" for lv, _ in run(key, **kw)[1]), key + ": 오류가 나야 함"


# 2. 수·구간
eq("Maths/Trig/Sine", "Result", [[0, 1]], Value=[0, math.pi / 2])
eq("Maths/Operators/Power", "Result", [[8]], A=[2], B=[3])
fails("Maths/Operators/Power", A=[0], B=[-1]); fails("Maths/Operators/Power", A=[-8], B=[0.5]); fails("Maths/Polynomials/Square Root", Value=[-1])
eq("Maths/Operators/Integer Division", "Result", [[-3]], A=[-7], B=[2])
eq("Maths/Operators/Larger Than", "… or Equal to", [[False, True, True]], First_Number=[1, 2, 3], Second_Number=[2])
eq("Maths/Operators/Mass Addition", "Partial Results", [[1, 3, 6]], Input=[1, 2, 3])
eq("Maths/Domain/Remap Numbers", "Mapped", [[-1, 0, 3]], Value=[0, 5, 20], Source=[("dom", 0, 10)], Target=[("dom", -1, 1)])
eq("Maths/Domain/Remap Numbers", "Clipped", [[1]], Value=[20], Source=[("dom", 0, 10)], Target=[("dom", -1, 1)])
fails("Maths/Domain/Remap Numbers", Value=[1], Source=[("dom", 2, 2)])
r, _ = run("Maths/Domain/Bounds", Numbers=[3, -1, 2]); assert r["Domain"] == [[("dom", -1, 3)]]
r, _ = run("Maths/Domain/Divide Domain", Domain=[("dom", 0, 4)], Count=[2]); assert r["Segments"] == [[("dom", 0, 2), ("dom", 2, 4)]]

# 3. 목록
L = [10, 11, 12, 13, 14]
eq("Sets/List/List Item", "Item", [[10, 14, 10]], List=L, Index=[0, -1, 5])
fails("Sets/List/List Item", List=L, Index=[5], Wrap=[False])
eq("Sets/List/Partition List", "Chunks", [[10, 11], [12, 13], [14]], List=L, Size=[2])
eq("Sets/List/Split List", "List B", [[13, 14]], List=L, Index=[3])
eq("Sets/List/Sub List", "List", [[11, 12, 13]], List=L, Domain=[("dom", 1, 3)])
eq("Sets/Sequence/Cull Pattern", "List", [[10, 12, 14]], List=L, Cull_Pattern=[True, False])
eq("Sets/Sequence/Cull Index", "List", [[11, 12, 13]], List=L, Indices=[0, -1])
eq("Sets/Sequence/Cull Nth", "List", [[10, 12, 14]], List=L, Cull_frequency=[2])
eq("Sets/Sequence/Repeat Data", "Data", [[1, 2, 1]], Data=[1, 2], Length=[3])
eq("Sets/Sequence/Duplicate Data", "Data", [[1, 2, 1, 2]], Data=[1, 2])
eq("Sets/Sequence/Duplicate Data", "Data", [[1, 1, 2, 2]], Data=[1, 2], Order=[False])
p3 = [np.array([i, 0.0, 0.0]) for i in range(3)]
eq("Sets/List/Sort List", "Values A", [[p3[1], p3[2], p3[0]]], Keys=[9, 1, 5], Values_A=p3)
eq("Sets/List/Sort List", "Values A", [[p3[0]]], Keys=[9], Values_A=p3[:1])
eq("Sets/List/Sort List", "Keys", [[1, 5, 9]], Keys=[9, 1, 5])
assert S.run_tree_comp("Sets/Tree/Graft Tree", {"Tree": {(0,): [1, 2]}})["Tree"] == {(0, 0): [1], (0, 1): [2]}

# 4. 벡터·평면·변형
X, Y, Z = (S.Vec(v) for v in np.eye(3)); o = np.zeros(3); a = np.array([1.0, 2.0, 3.0])
eq("Vector/Vector/Cross Product", "Vector", [[(0, 0, 1)]], Vector_A=[X], Vector_B=[Y])
eq("Vector/Vector/Amplitude", "Vector", [[(0, 5, 0)]], Vector=[Y], Amplitude=[5]); fails("Vector/Vector/Amplitude", Vector=[S.Vec(o)], Amplitude=[5])
r, _ = run("Vector/Plane/XZ Plane"); assert np.allclose(r["Plane"][0][0].z, (0, -1, 0))
eq("Transform/Array/Linear Array", "Geometry", [[(1, 2, 3), (3, 2, 3)]], Geometry=[a], Direction=[S.Vec((2, 0, 0))], Count=[2])
eq("Transform/Euclidean/Mirror", "Geometry", [[(1, 2, -3)]], Geometry=[a], Plane=[S.Plane.world()])
eq("Transform/Euclidean/Rotate 3D", "Geometry", [[(-2, 1, 3)]], Geometry=[a], Angle=[math.pi / 2])
eq("Transform/Affine/Scale NU", "Geometry", [[(1, 4, 9)]], Geometry=[a], Scale_Y=[2], Scale_Z=[3])

# 5. 곡선·면
c = run("Curve/Primitive/Circle", Radius=[1000])[0]["Circle"][0][0]
assert abs(c.length() / (2000 * math.pi) - 1) < 1e-3
A = run("Surface/Analysis/Area", Geometry=[c])[0]; assert abs(A["Area"][0][0] / (1e6 * math.pi) - 1) < 2e-3 and np.allclose(A["Centroid"][0][0], 0, atol=1e-6)
hole = S.Curve([(2, 2, 0), (4, 2, 0), (4, 4, 0), (2, 4, 0)], True); sq = S.Curve([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)], True)
eq("Surface/Analysis/Area", "Area", [[96]], Geometry=[S.Region(sq, [hole])])
eq("Surface/Analysis/Area", "Area", [[3]], Geometry=[S.Curve([(0, 0, 0), (2, 0, 0), (2, 1, 0), (1, 1, 0), (1, 2, 0), (0, 2, 0)], True)])  # 오목한 ㄱ자
P = [np.array(p, float) for p in ((0, 0, 0), (1, 1, 0), (2, 0, 0), (3, 1, 0))]
for per in (False, True):  # 보간 곡선은 모든 점을 지난다
    v = run("Curve/Spline/Interpolate", Vertices=P, Periodic=[per])[0]["Curve"][0][0].verts()
    assert all(np.linalg.norm(v - p, axis=1).min() < 1e-9 for p in P)
v = run("Curve/Spline/Nurbs Curve", Vertices=P)[0]["Curve"][0][0].verts()  # 3차·점 4개 = 베지에
assert np.allclose([v[0], v[len(v) // 2], v[-1]], [P[0], (P[0] + 3 * P[1] + 3 * P[2] + P[3]) / 8, P[3]])
v = run("Curve/Spline/Nurbs Curve", Vertices=P, Periodic=[True])[0]["Curve"][0][0]; assert v.closed
up = sq.xf(S.rot_matrix((0, 0, 1), 0, o)); up.p = up.p + (0, 0, 5)
eq("Surface/Analysis/Area", "Area", [[200]], Geometry=run("Surface/Freeform/Loft", Curves=[sq, up])[0]["Loft"][0])
fails("Surface/Freeform/Loft", Curves=[sq]); fails("Surface/Freeform/Loft", Curves=[sq, S.Curve([(0, 0, 9), (1, 0, 9)])])


# 6. 한 정의로 이어서: 물결 지붕 (구간 → 사인 → 점 → 보간 곡선 → 이동 → 로프트)
def wave_roof():
    n = lambda i, c, **k: dict(id=i, component=c, group="g", nickname=i, **k)
    return {"title": "물결 지붕", "summary": "", "notes": "", "groups": [{"id": "g", "label": "g", "note": ""}], "nodes": [
        n("len", "Params/Input/Number Slider", slider=[5000, 30000, 12000]), n("amp", "Params/Input/Number Slider", slider=[0, 3000, 900]),
        n("two", "Params/Input/Panel", text="2"), n("cnt", "Params/Input/Panel", text="24"), n("rows", "Params/Input/Panel", text="7"), n("gap", "Params/Input/Panel", text="1500"),
        n("t", "Sets/Sequence/Range"), n("pi", "Maths/Util/Pi"), n("rad", "Maths/Operators/Multiplication"), n("sin", "Maths/Trig/Sine"),
        n("x", "Maths/Operators/Multiplication"), n("z", "Maths/Operators/Multiplication"), n("pt", "Vector/Point/Construct Point"),
        n("crv", "Curve/Spline/Interpolate"), n("ser", "Sets/Sequence/Series"), n("uy", "Vector/Vector/Unit Y"), n("mv", "Transform/Euclidean/Move"),
        n("loft", "Surface/Freeform/Loft", bake=True, material="wood")],
        "wires": [["cnt", "", "t", "Steps"], ["two", "", "pi", "Factor"], ["t", "Range", "rad", "A"], ["pi", "Output", "rad", "B"], ["rad", "Result", "sin", "Value"],
                  ["t", "Range", "x", "A"], ["len", "", "x", "B"], ["sin", "Result", "z", "A"], ["amp", "", "z", "B"], ["x", "Result", "pt", "X coordinate"], ["z", "Result", "pt", "Z coordinate"],
                  ["pt", "Point", "crv", "Vertices"], ["rows", "", "ser", "Count"], ["gap", "", "ser", "Step"], ["ser", "Series", "uy", "Factor"],
                  ["crv", "Curve", "mv", "Geometry"], ["uy", "Unit vector", "mv", "Motion"], ["mv", "Geometry", "loft", "Curves"]]}


g = S.B.normalize_graph(wave_roof())
assert S.B.validate_graph(g, S.B.CatalogIndex(list(REAL.values()))) == []
s = S.Sim(g).run(); assert not s.problems(), s.problems()
geo = s.baked(); assert len(geo) == 1
lo, hi = geo[0][0].bbox(); assert np.allclose(lo, (0, 0, -900), atol=5) and np.allclose(hi, (12000, 9000, 900), atol=5), (lo, hi)


# 7. 계산에 실패한 자리는 빈 값으로 남아 뒤 순번이 밀리지 않는다
r, m = run("Maths/Operators/Division", A=[8], B=[1, 0, 4]); assert r["Result"] == [[8, None, 2]] and "{0}의 1번" in m[0][1], (r, m)
r, m = run("Maths/Operators/Addition", A=[8, None, 2], B=[1]); assert r["Result"] == [[9, None, 3]] and not m  # 같은 오류를 되풀이하지 않는다
r, m = run("Sets/List/Reverse List", List=[8, None, 2]); assert r["List"] == [[2, None, 8]] and not m
r, m = run("Sets/List/List Item", List=[8, None, 2], Index=[0, 1, 2]); assert r["Item"] == [[8, None, 2]] and not m
r, m = run("Maths/Domain/Bounds", Numbers=[8, None, 2]); assert r["Domain"] == [[("dom", 2, 8)]] and m[0][0] == "warning"
r, m = run("Maths/Domain/Bounds", Numbers=[None]); assert r["Domain"] == [[None]]
r, m = run("Maths/Domain/Divide Domain", Domain=[("dom", 0, 1)], Count=[1, 0, 2]); assert [len(b) for b in r["Segments"]] == [1, 0, 2]  # 목록 출력은 빈 가지
ins, outs, f = S.COMPS["Maths/Operators/Addition"]
r = S.run_comp("Maths/Operators/Addition", ins, outs, f, {"A": {(0,): [1], (1,): [], (2,): [3]}, "B": {(0,): [0]}}, [])["Result"]
assert list(r.items()) == [((0,), [1]), ((1,), []), ((2,), [3])]  # 빈 가지도 자리를 지킨다


def columns():
    """기둥 5개: 반지름 목록의 가운데가 0이라 그 기둥만 만들 수 없다. 높이는 기둥마다 다르다."""
    n = lambda i, c, **k: dict(id=i, component=c, group="g", nickname=i, **k)
    return {"title": "기둥", "summary": "", "notes": "", "groups": [{"id": "g", "label": "g", "note": ""}], "nodes": [
        n("x", "Params/Input/Panel", text="0\n2000\n4000\n6000\n8000"), n("r", "Params/Input/Panel", text="500\n500\n0\n500\n500"),
        n("h", "Params/Input/Panel", text="1000\n2000\n3000\n4000\n5000"), n("pt", "Vector/Point/Construct Point"), n("cir", "Curve/Primitive/Circle CNR"),
        n("uz", "Vector/Vector/Unit Z"), n("ext", "Surface/Freeform/Extrude", bake=True, material="concrete")],
        "wires": [["x", "", "pt", "X coordinate"], ["pt", "Point", "cir", "Center"], ["r", "", "cir", "Radius"], ["h", "", "uz", "Factor"],
                  ["cir", "Circle", "ext", "Base"], ["uz", "Unit vector", "ext", "Direction"]]}


cs = S.Sim(columns()).run(); tops = [(round(x.bbox()[0][0] + 500), round(x.bbox()[1][2])) for x, _, _ in cs.baked()]
assert tops == [(0, 1000), (2000, 2000), (6000, 4000), (8000, 5000)], tops
assert len([p for p in cs.problems() if p.startswith("ERROR")]) == 1


# 8. 한 입력에 선이 여러 개: 먼저 합치고 나서 입력의 Graft/Flatten을 한 번 적용한다
def two_rows(mapping="graft"):
    """앞줄 3개, 뒷줄 3개의 점을 한 입력에 모아 기둥 6개를 세운다. 높이는 기둥마다 1~6 m."""
    n = lambda i, c, **k: dict(id=i, component=c, group="g", nickname=i, **k)
    return {"title": "두 줄 기둥", "summary": "", "notes": "", "groups": [{"id": "g", "label": "g", "note": ""}], "nodes": [
        n("x", "Params/Input/Panel", text="0\n2000\n4000"), n("y", "Params/Input/Panel", text="3000"), n("r", "Params/Input/Panel", text="500"),
        n("h", "Params/Input/Panel", text="1000\n2000\n3000\n4000\n5000\n6000"), n("front", "Vector/Point/Construct Point"), n("back", "Vector/Point/Construct Point"),
        n("cir", "Curve/Primitive/Circle CNR"), n("uz", "Vector/Vector/Unit Z"), n("ext", "Surface/Freeform/Extrude", bake=True, material="concrete")],
        "wires": [["x", "", "front", "X coordinate"], ["x", "", "back", "X coordinate"], ["y", "", "back", "Y coordinate"],
                  ["front", "Point", "cir", "Center", mapping], ["back", "Point", "cir", "Center", "graft"], ["r", "", "cir", "Radius"],
                  ["h", "", "uz", "Factor", "graft"], ["cir", "Circle", "ext", "Base"], ["uz", "Unit vector", "ext", "Direction"]]}


for mapping, nwarn in (("graft", 0), ("none", 1)):
    ts = S.Sim(two_rows(mapping)).run(); got = [tuple(np.round(x.bbox()[0][:2] + 500).astype(int)) + (round(x.bbox()[1][2]),) for x, _, _ in ts.baked()]
    assert got == [(0, 0, 1000), (2000, 0, 2000), (4000, 0, 3000), (0, 3000, 4000), (2000, 3000, 5000), (4000, 3000, 6000)], got
    assert len(ts.problems()) == nwarn, ts.problems()
    assert len(ts.items("front")) == 3 and len(ts.items("back")) == 3
s = S.Sim(two_rows("none")); s.g["wires"][4]["mapping"] = "none"; s.run()
assert len(s.items("front")) == 3 and len(s.items("cir")) == 6  # 합칠 때 앞 컴포넌트의 결과를 바꾸지 않는다
s = S.Sim({"title": "", "groups": [], "nodes": [dict(id=i, component="Params/Input/Panel", text=t) for i, t in (("a", "1"), ("b", "2"), ("c", ""))],
           "wires": [["a", "", "c", ""], ["b", "", "c", ""]]}).run(); assert s.items("c") == [1, 2]
assert list(S.merge_trees([{(1,): [3]}, {(0,): [1], (1,): [4]}]).items()) == [((0,), [1]), ((1,), [3, 4])]


# 9. 패널에 글로 적은 점·벡터·구간도 그래스호퍼처럼 읽는다
for t in ("0,0,5", "{0, 0, 5}", " 0.0,-0,5e0 "):
    assert np.allclose(S.as_pt(t), (0, 0, 5)) and np.allclose(S.as_vec(t), (0, 0, 5)), t
for t in ("0 to 10", "{0 To 10}", "0.0 TO 1e1"): assert S.as_dom(t) == (0, 10) == S.raw_dom(t), t
assert S.as_dom("3 to -2") == (3, -2) and S.as_dom("4") == (0, 4)
for f, t in ((S.as_pt, "0,5"), (S.as_pt, "{0,0,5"), (S.as_vec, "위로"), (S.as_dom, "0-10"), (S.as_num, "0 to 10")):
    try: f(t)
    except S.Err as ex: assert t in str(ex)
    else: raise AssertionError(t)
eq("Sets/Sequence/Range", "Range", [[0, 5, 10]], Domain=["0 to 10"], Steps=[2])


def text_points():
    """점 목록·이동 벡터·구간을 모두 패널 글로 적은 정의: 지그재그로 선 기둥 6개, 높이 1~6 m."""
    n = lambda i, c, **k: dict(id=i, component=c, group="g", nickname=i, **k)
    return {"title": "글로 적은 점", "summary": "", "notes": "", "groups": [{"id": "g", "label": "g", "note": ""}], "nodes": [
        n("pts", "Params/Input/Panel", text="0,0,0\n2000,1500,0\n4000,0,0\n6000,1500,0\n8000,0,0\n10000,1500,0"), n("r", "Params/Input/Panel", text="500"),
        n("dom", "Params/Input/Panel", text="1000 to 6000"), n("five", "Params/Input/Panel", text="5"), n("up", "Params/Input/Panel", text="{0,0,300}"),
        n("h", "Sets/Sequence/Range"), n("cir", "Curve/Primitive/Circle CNR"), n("mv", "Transform/Euclidean/Move"), n("uz", "Vector/Vector/Unit Z"),
        n("ext", "Surface/Freeform/Extrude", bake=True, material="concrete")],
        "wires": [["pts", "", "cir", "Center"], ["r", "", "cir", "Radius"], ["dom", "", "h", "Domain"], ["five", "", "h", "Steps"], ["cir", "Circle", "mv", "Geometry"],
                  ["up", "", "mv", "Motion"], ["h", "Range", "uz", "Factor"], ["mv", "Geometry", "ext", "Base"], ["uz", "Unit vector", "ext", "Direction"]]}


ts = S.Sim(text_points()).run(); assert not ts.problems(), ts.problems()
assert [round(x.bbox()[1][2]) for x, _, _ in ts.baked()] == [1300, 2300, 3300, 4300, 5300, 6300]
if len(sys.argv) > 1: S.render(geo, sys.argv[1], size=(900, 700))
print("검사기 컴포넌트 %d개" % (len(S.COMPS) + len(S.TREE_COMPS)))
print("ALL OK")

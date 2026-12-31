# Rhino 없이 순수 로직만 시험한다.
import importlib.util, json, sys, os
here = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("ghai", os.path.join(here, "..", "src", "GH_AI_builder.py"))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
assert not m.IN_RHINO

cat = [
 {"key":"Params/Input/Number Slider","guid":"a","desc":"slider","kind":"param","inputs":[],"outputs":[]},
 {"key":"Curve/Primitive/Line SDL","guid":"b","desc":"line","kind":"component",
  "inputs":[["Start","S","Point","item"],["Direction","D","Vector","item"],["Length","L","Number","item"]],
  "outputs":[["Line","L","Line","item"]]},
 {"key":"Curve/Division/Divide Curve","guid":"c","desc":"divide","kind":"component",
  "inputs":[["Curve","C","Curve","item"],["Count","N","Integer","item"],["Kinks","K","Boolean","item"]],
  "outputs":[["Points","P","Point","list"],["Tangents","T","Vector","list"],["Parameters","t","Number","list"]]},
 {"key":"Params/Geometry/Line","guid":"d","desc":"","kind":"param","inputs":[],"outputs":[]},
]
idx = m.CatalogIndex(cat)
txt = m.catalog_text(cat); print(txt)
assert idx.resolve("Curve/Division/Divide Curve")["guid"] == "c"
assert idx.resolve("curve/division/divide curve")["guid"] == "c"
assert idx.resolve("Divide Curve")["guid"] == "c"
assert idx.resolve("Line")["guid"] == "d"  # 이름이 하나뿐이면 찾아 준다
assert idx.resolve("Nope") is None

P = [("Points","P"),("Tangents","T"),("Parameters","t")]
assert m.match_param(P,"Points")==0 and m.match_param(P,"T")==1 and m.match_param(P,"t")==2
assert m.match_param(P,"parameters")==2 and m.match_param(P,"1")==1 and m.match_param(P,"x") is None
assert m.match_param([("Line","L")],"")==0

assert m.sanitize_slider({"slider_min":10,"slider_max":2,"slider_value":50,"slider_integer":False})[:3]==(2,50,50)
# 정한 값을 자르거나 반올림하지 않는다 (예전에는 5000이 10으로, 0~100의 0.25가 소수 한 자리로 바뀌었다)
assert m.sanitize_slider({"slider_value": 5000})[:3] == (0, 10000, 5000)
assert m.sanitize_slider({"slider_value": -30})[:3] == (-60, 0, -30)
assert m.sanitize_slider({"slider_min": 0, "slider_max": 100, "slider_value": 0.25})[2:] == (0.25, False, 2)
assert m.sanitize_slider({"slider_min": 0, "slider_max": 9000, "slider_value": 37.5})[2:] == (37.5, False, 1)
assert m.sanitize_slider({"slider_min": 0, "slider_max": 100, "slider_value": 40})[4] == 1
assert m.sanitize_slider({"slider_min": 0, "slider_max": 1, "slider_value": 1 / 3.0})[2:] == (0.333333, False, 6)
sl = m.normalize_graph({"nodes": [{"id": "a", "component": "Params/Input/Number Slider", "slider": [1000, 5000, 8000]},
                                  {"id": "b", "component": "Params/Input/Panel", "text": "1"}]})["nodes"]
assert (sl[0]["slider_min"], sl[0]["slider_max"], sl[0]["slider_value"]) == (1000, 8000, 8000) and sl[1]["slider_max"] == 0
assert m.sanitize_slider({"slider_min":1,"slider_max":1,"slider_value":1,"slider_integer":True})[:3]==(1,2,1)

g = {"title":"t","summary":"s","notes":"","groups":[{"id":"g1","label":"1. 입력","note":""},{"id":"g2","label":"2. 선","note":""}],
 "nodes":[
  {"id":"n1","component":"Params/Input/Number Slider","group":"g1","nickname":"길이","slider_min":0,"slider_max":10,"slider_value":5,"slider_integer":False,"text":"","toggle":False},
  {"id":"n2","component":"Params/Input/Number Slider","group":"g1","nickname":"개수","slider_min":1,"slider_max":20,"slider_value":8,"slider_integer":True,"text":"","toggle":False},
  {"id":"n3","component":"Curve/Primitive/Line SDL","group":"g2","nickname":"","slider_min":0,"slider_max":0,"slider_value":0,"slider_integer":False,"text":"","toggle":False},
  {"id":"n4","component":"Curve/Division/Divide Curve","group":"g2","nickname":"","slider_min":0,"slider_max":0,"slider_value":0,"slider_integer":False,"text":"","toggle":False}],
 "wires":[
  {"from_node":"n1","from_output":"","to_node":"n3","to_input":"Length","mapping":"none"},
  {"from_node":"n3","from_output":"Line","to_node":"n4","to_input":"Curve","mapping":"none"},
  {"from_node":"n2","from_output":"","to_node":"n4","to_input":"Count","mapping":"graft"}]}
assert m.validate_graph(g, idx) == [], m.validate_graph(g, idx)
bad = json.loads(json.dumps(g)); bad["wires"][1]["to_input"]="Crv"; bad["nodes"][2]["component"]="Curve/X/Y"
print(m.validate_graph(bad, idx))
assert len(m.validate_graph(bad, idx)) == 2

sizes = {"n1":(200,20),"n2":(200,20),"n3":(80,60),"n4":(90,64)}
pos = m.layout_positions(g, sizes, (0,0)); print(pos)
assert pos["n3"][0] < pos["n4"][0]           # 흐름 순서
assert pos["n1"][0] + 200 <= pos["n3"][0]    # 그룹 블록 왼→오
assert pos["n1"][1] != pos["n2"][1]          # 겹치지 않음

# 순환이 있어도 끝난다
cyc = json.loads(json.dumps(g)); cyc["wires"].append({"from_node":"n4","from_output":"Points","to_node":"n3","to_input":"Start","mapping":"none"})
m.layout_positions(cyc, sizes, (0,0))

body = m.build_request_body(txt, m.build_user_message("루버", "Millimeters", g, ["node n4: ERROR x"]))
json.dumps(body); assert body["model"]=="claude-opus-5-5" and body["system"][0]["cache_control"]
print(body["messages"][0]["content"][:300])

c = m.StreamCollector()
for ln in ['event: x','data: {"type":"message_start","message":{"model":"claude-opus-5-5","usage":{"input_tokens":5}}}',
           'data: {"type":"content_block_start","index":0,"content_block":{"type":"thinking"}}',
           'data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":"hm"}}',
           'data: {"type":"content_block_start","index":1,"content_block":{"type":"text"}}',
           'data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"{\\"a\\": "}}',
           'data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"1}"}}',
           'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":9}}']:
    c.feed(ln)
assert c.result()=={"a":1} and c.usage["output_tokens"]==9
c2 = m.StreamCollector(); c2.feed('data: {"type":"message_delta","delta":{"stop_reason":"refusal"}}')
try: c2.result(); raise SystemExit("should fail")
except RuntimeError as e: print("refusal ok:", e)
# 슬라이더 값: 사용자가 바꾼 값과 범위가 [지금 정의 JSON 복사] → 붙여 넣기를 거쳐도 그대로다
class Fake(object):
    def __init__(self, **k): self.__dict__.update(k)
def fake_obj(type_name, **k): return Fake(GetType=lambda: Fake(Name=type_name), InstanceGuid=type_name, **k)
had = getattr(m, "System", None); m.System = Fake(Convert=Fake(ToDouble=float))
b = m.Builder(idx)
b.graph = m.parse_pasted('{"title":"t","nodes":[{"id":"a","component":"Params/Input/Number Slider","slider":[0,10,5]},'
                         '{"id":"c","component":"Params/Input/Number Slider","slider":[1,20,8],"int":true}],"wires":[]}')
assert [n["slider_value"] for n in b.graph["nodes"]] == [5, 8] and b.graph["nodes"][1]["slider_integer"] is True
b.objs = {"a": fake_obj("GH_NumberSlider", Slider=Fake(Value=42, Minimum=0, Maximum=50)), "c": fake_obj("GH_NumberSlider", Slider=Fake(Value=12, Minimum=1, Maximum=20))}
back = m.parse_pasted(json.dumps(b.snapshot(Fake(FindObject=lambda guid, top: True))))["nodes"]
m.System = had
assert [m.sanitize_slider(n)[:4] for n in back] == [(0, 50, 42, False), (1, 20, 12, True)], back
# v0.9가 복사한 JSON은 두 표기를 함께 담고 있다: slider_value가 바뀐 값
old = m.normalize_graph({"nodes": [{"id": "a", "slider": [0, 10, 5], "slider_min": 0, "slider_max": 10, "slider_value": 7}]})["nodes"][0]
assert old["slider_value"] == 7 and "slider" not in old
# 붙여 넣기: 대화 답변을 통째로 넣어도 정의를 찾고, 못 읽으면 까닭을 말한다
J = '{"title":"중괄호 {} 와 쉼표 ,] 가 든 제목","nodes":[{"id":"a","component":"Params/Input/Number Slider","slider":[0,10,5]}],"wires":[]}'
for t in (J, "```json\n" + J + "\n```", u"고친 {정의}예요:\n```json\n" + J + u"\n```\n[새로 만들기]를 누르세요. {끝}", u"\ufeff" + J, J.replace('],"wires"', ',\n ],"wires"'), u"설명\n" + J.replace("[]}", "[],}") + u"\n끝 }"):
    p = m.parse_pasted(t); assert p["title"].endswith(u"제목") and ",]" in p["title"] and p["nodes"][0]["slider_value"] == 5, t
for t in ("", u"세로 루버 벽을 만들어 줘", u"간격은 {300}으로", None): assert m.parse_pasted(t) is None, t
for t, why in ((J[:-20], u"끊겼"), (u"설명\n" + J[:60], u"끊겼"), (J + "\n" + J, u"2개"), ("{}", "nodes"), (J.replace('"id":"a",', '"id":"a"'), u"1번째 줄"), (J[30:], u"시작")):
    try: m.parse_pasted(t); raise SystemExit("should fail: " + t)
    except ValueError as e: assert why in str(e), (t, str(e))
# Bake: 새 결과가 들어간 뒤에만 예전 결과를 지운다 (정의에 오류가 있으면 예전 결과를 남긴다)
class Table(list):
    def Delete(self, i, quiet): self[:] = [o for o in self if o.Id != i]
def baked(i, tag): return Fake(Id=i, Attributes=Fake(GetUserString=lambda k: tag))
def try_bake(new, title="t"):
    table = Table([baked(1, "title:t"), baked(2, "title:t"), baked(3, "title:other"), baked(4, None)])
    m.Rhino = Fake(RhinoDoc=Fake(ActiveDoc=Fake(Objects=table, Views=Fake(Redraw=lambda: None))))
    def fake_objects(targets, root, tag, empty):
        table.extend(baked(10 + i, tag) for i in range(new)); return new, root
    keep, m.bake_objects = m.bake_objects, fake_objects
    b = m.Builder(idx); b.graph = m.normalize_graph({"title": title, "nodes": []})
    try: n, _ = b.bake(None)
    finally: m.bake_objects = keep
    return n, b.removed, b.kept, [o.Id for o in table]
had = getattr(m, "Rhino", None)
assert try_bake(3) == (3, 2, 0, [3, 4, 10, 11, 12])
assert try_bake(0) == (0, 0, 2, [1, 2, 3, 4])
m.Rhino = had
# 패널: 여러 줄이면 한 줄이 값 하나로 나가야 한다 (새 GH 패널은 Multiline=True라 한 덩어리로 나간다)
def panel_items(text):
    p = Fake(GetType=lambda: Fake(Name="GH_Panel"), UserText="", Properties=Fake(Multiline=True))
    m.Builder(idx)._configure(p, {"text": text})
    return [p.UserText] if p.Properties.Multiline else p.UserText.split("\n")
assert panel_items("1000\r\n2000\n\n3000\n") == ["1000", "2000", "3000"]
assert panel_items("2") == ["2"] and panel_items(None) == [""]
print("ALL OK")

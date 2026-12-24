---
name: agentcad
description: AI 原生的工程工具链。声明式 JSON 做参数化三维建模（输出 STL/OBJ/STEP AP214）、电气原理图与网表/BOM（输出 SVG/CSV）、二维工程图（DXF R12 + SVG），全程结构化诊断，另有非交互 CLI 与 MCP 接口。当用户要建模零件、挖孔与布尔、导入或导出 STEP、出工程图、画电气原理图、批量出图，或校验/修复 agentcad 文档时使用。边界是 STEP 读取仅限本项目子集（无 TRIMMED_CURVE、B_SPLINE、装配），倒角仅阶段 A（无半径倒圆），DXF 标注为线条加文字而非原生 DIMENSION。
---

# agentcad

一段 JSON 描述设计，直接出真实文件：**不开 GUI、不点坐标、不截图、不碰顶点索引**。

这是给智能体用的 CAD 类能力层，不是给人看着点点点的软件。

## 第一步：确认能不能跑

```bash
agentcad --version || python -m agentcad.cli --version
```

- 打印出版本 → 后面都用 `agentcad`
- 报 `ModuleNotFoundError` → 让用户 `pip install -e <仓库路径>`，或临时用
  `PYTHONPATH=<仓库路径> python -m agentcad.cli`
- **不要自己装第三方依赖**：这个包是纯标准库，跑不起来通常是没在仓库目录或没装

## 第二步：先问能力，别猜字段

```bash
agentcad describe
```

一次拿到：三个 kind、全部对象类型、必填/可选字段、单位表、输出格式、全部诊断码。
**字段名一律以它返回的为准**，不要凭印象写 `width`、`dimensions` 这类猜测字段——未知字段会被忽略，未知类型直接报 `OBJ.TYPE_UNKNOWN`。

## 第三步：写文档

```json
{
  "schema": "agentcad/1",
  "kind": "solid",
  "name": "bracket",
  "units": "mm",
  "objects": [
    { "id": "plate", "type": "extrude", "height": 6,
      "profile": { "outer": [[0,0],[120,0],[120,60],[0,60]],
                   "holes": [[[11.8,15],[18.2,15],[18.2,21.2],[11.8,21.2]]] } },
    { "id": "boss", "type": "cylinder", "radius": 15, "height": 18, "inner_radius": 6 },
    { "id": "pose", "type": "transform", "target": "boss", "translate": [60, 30, 6] },
    { "id": "bracket", "type": "union", "parts": ["plate", "pose"] }
  ]
}
```

三条硬规则：

1. **对象是平表，引用只认 id**。不要嵌套树，不要用序号。
2. **追加，不要重写**。加一个孔就加一个对象并引用它，别把整份文档重新生成。
3. 单位在文档头声明一次（`mm`/`in`/`cm` 等），内部统一换算成毫米。

## 三个领域速查

| kind | 对象类型 | 产物 |
|---|---|---|
| `solid` | `box` `cylinder` `extrude`(带孔) `revolve` `transform` `union` `pattern` | 二进制 STL、OBJ、manifest |
| `ecad` | `device`(含 pins) `wire` `note` | 原理图 SVG、netlist.json、bom.csv、connections.csv |
| `draft` | `line` `polyline` `circle` `arc` `text` `dim` `pattern` | DXF R12、SVG 预览、bounds.json |

要点：

- **孔用多边形近似**：圆用 24–32 个点，别指望有 `hole` 字段
- **回转体**用 `revolve`，轮廓是 `[[r, z], ...]`，两端 `r=0` 就自动封在轴上
- **电气**先写 `device` 再写 `wire`，端点写成 `deviceId.pinId`，必须与声明过的 pin 完全一致
- **二维**先声明 `layers`，再让对象用 `layer` 引用
- 电气网表是**并查集推导**出来的，不要手写网表字段

## 第四步：校验，再导出

```bash
agentcad validate design.json      # 只读，不写文件
agentcad build design.json -o out/ # 校验 + 导出，返回文件清单和 sha256
```

退出码：`0` 成功、`1` 有错误、`2` 用法错误。**不要重试同一份没改过的文档**——校验是确定性的，没改就不会变。

`build` 归属检查：

- `ok === true`
- `files` 里每个预期文件都在
- 三维：`watertight === true`（除非故意做重叠壳）
- 电气：`warnings` 里没有 `ECAD.PIN_FLOATING`

## 错误码怎么读

| 前缀 | 典型码 | 怎么办 |
|---|---|---|
| `DOC.*` | `SCHEMA_MISSING` `KIND_UNKNOWN` `UNITS_UNKNOWN` | 补 `schema`/`kind`，单位只能用 mm/cm/m/in/ft/um/mil |
| `OBJ.*` | `ID_DUPLICATE` `REF_UNKNOWN` `CYCLE` | id 必须唯一且只含字母数字 _ . -；引用必须指向存在的 id，不能成环 |
| `SOLID.*` | `PROFILE_DEGENERATE` `TRIANGULATE_FAILED` `NOT_WATERTIGHT` | 轮廓自交了，简化外形或拆成两个对象 |
| `ECAD.*` | `PIN_UNKNOWN` `PIN_SHORTED` `WIRE_DUPLICATE` | 端点写错、两个不同网络名接到同一引脚、同一对引脚重复连线 |
| `DRAFT.*` | `LAYER_UNKNOWN` `GEOM_DEGENERATE` | 图层没声明，或线长为零、半径非正 |

遇到 `ECAD.PIN_SHORTED` 或 `SOLID.NOT_WATERTIGHT`＋体积明显偏小，属于**意图不明**，停下来问人，别自己猜哪个电网名该赢。


## 一次出多件：视图、阵列、批量

**要图纸**：```bash
agentcad views FILE -o DIR
```
从 solid 投出主视/俯视/左视（第一角法），出 DXF（图层 FRONT/TOP/SIDE）与 SVG。只画朝向观察者的面，平板与棱柱上精确；吃 draft 文档会报 `VIEWS.NO_SOLID`。

**要重复**：用 `pattern`，不要手写 N 份副本。

```json
{"id": "bosses", "type": "pattern", "target": "boss_at",
 "mode": "circular", "center": [60, 30, 0], "count": 6}
```

- 线性：`axis`（x/y/z 实体、x/y 二维）+ `step`
- 圆周：`center` + 可选 `start`/`sweep`/`closed`
- 二维里圆弧角度与文字旋转会跟着转
- 阵列套阵列会被拒绝（`OBJ.REF_KIND`）——N×M 个零件几乎永远不是本意

**要多个规格**：一份模板 + 一张 CSV。

```bash
agentcad batch block.tpl.json sizes.csv -o out/batch
```

模板里占位符写 `{{name}}`；**数字占位符不要加引号**（`"size": [{{length}}, 20, 4]`），加了引号替换出来就是字符串，会报 `OBJ.FIELD_TYPE`。CSV 首行是列名，`name` 列作为输出目录与文件名。

新增错误码：`OBJ.PATTERN_INVALID`、`VIEWS.NO_SOLID`、`VIEWS.EMPTY`、`BATCH.PARAM_MISSING`、`BATCH.VARIANT_FAILED`。

## 标注、自检、改图

- 尺寸五种：`kind` = `linear` / `aligned` / `diameter` / `radius` / `angular`。`diameter`、`radius` 用 `target` 引用一个圆或弧；`tol` 支持字符串或 `[上偏差, 下偏差]`。直径与度数在 DXF 里是 `%%c` / `%%d` 控制码，SVG 预览自动转成 Ø / °。
- 引线用 `leader`（`points` 折线 + `text` + `shoulder`）。
- 自检：`agentcad inspect FILE -o DIR`，给等效壁厚 2V/S、最小边长、45° 悬垂占比；警告码 `INSPECT.THIN_WALL` / `SMALL_FEATURE` / `OVERHANG`。**交付打印件前先跑这个。**
- 改图：`agentcad import-dxf FILE -o OUT.json --build`，把别人的 DXF 读成 draft 文档再改，不要照着截图重画。支持 LINE / CIRCLE / ARC / TEXT / POLYLINE / LWPOLYLINE，不支持的类型记 `IMPORT.UNSUPPORTED` 警告。
- 电气：器件类型多了 `terminal`（端子排）；`wire` 可用 `tag` 指定线号，缺省自动 W1..Wn，`connections.csv` 首列就是 tag。

## 块、图框、样条、剖面线、跨页、干涉

| 想做 | 对象 | 必填 | 可选 |
| --- | --- | --- | --- |
| 复用几何 | 文档顶层 `blocks` + `insert` | `block` | `translate` `rotate` `scale` `origin` |
| 过点曲线 | `spline` | `points`(>=2) | `resolution`(12) `closed` |
| 填充 | `hatch` | `boundary`（单环或环列表） | `spacing`(5) `angle`(45) |
| 出图框 | `frame` | `size`(A0–A4) | `landscape` `origin` `fields` |
| 电气分页 | `device`/`terminal` 的 `sheet` | - | `label`（缺省自动 X1…） |
| 装配干涉 | `inspect <装配>.solid.json` | - | - |

`frame.fields` 键固定：`title` `number` `material` `scale` `date` `author`。
`insert` 不支持嵌套块；`hatch` 只管多边形环，不认样条当边界。
干涉只做包围盒相交（报告 `method: bbox`），不是几何求交。

## 布尔与 STEP

| 想做 | 做法 |
| --- | --- |
| 挖孔 / 切除 | `{"type":"boolean","op":"subtract","parts":["plate","tool"]}` |
| 熔合（真有重叠） | `op: union`，注意与旧 `union`（网格合并，不切重叠）不同 |
| 求交 | `op: intersect` |
| 出 STEP | `agentcad step FILE -o DIR` 或 `build --formats stl,obj,step` |

- parts 从左到右依次作用；boolean 结果可再被 boolean/transform 引用。
- STEP 是平面分面 b-rep：圆柱 = 分段平面，不是 CYLINDRICAL_SURFACE。交付时要说清楚。
- 网格 watertight 与 b-rep 闭合是两件事：T 顶点会让前者为 false，后者仍可为 true。
- 报 `STEP.NOT_CLOSED` 说明缝合失败：查工具体是否自交或与目标面重合。

## STEP 曲面选择

`agentcad step FILE -o DIR --surface auto|analytic|faceted`

- `auto`（默认）：圆柱/圆锥走解析面（CYLINDRICAL_SURFACE / CONICAL_SURFACE + CIRCLE），其余走分面。
- `faceted`：一律分面，面数 = 分段数 + 2，适合只认三角面的下游。
- 布尔结果永远是分面；要真圆柱，请直接用 cylinder/cone 原语。
- 报里的 `surface` 字段说明走了哪条路，`counts` 给出各类实体数量。
- 导入与装配、倒角的方案见 `docs/STEP-IMPORT.md` 与 `docs/ROUNDING.md`（均为方案，未实现）。

## STEP 读取（第一步）

`agentcad import-step FILE [-o out.solid.json]`

- 读自己写出的子集：PLANE / CYLINDRICAL_SURFACE / CONICAL_SURFACE / CIRCLE / LINE / EDGE_LOOP / CLOSED_SHELL。
- 输出 `counts`（顶点/边/面/壳体/曲面种类）与 `problems`（未闭合、单位换算、跳过面、圆弧歧义）。
- 只有单圆柱或单圆锥能回推成 `.solid.json`；分面件只做统计，不硬造原语（返回 ok:false 并说明）。
- 用途首先是自检 round-trip；通用 CAD 文件（TRIMMED_CURVE、B_SPLINE、装配）还不支持。

## 导入出实体与倒角

`agentcad import-step FILE --mesh out.stl` 把读到的 b-rep 三角化并写 STL；
平面走耳切（含孔），圆柱/圆锥按弦高扫掠，容差默认 0.05 mm。

`{"type":"round","target":"block","distance":5}` 对目标的所有凸边倒角（阶段 A）。
凹边与过短边会给 `ROUND.EDGE_NOT_CONVEX` / `ROUND.EDGE_TOO_SHORT` 警告并跳过；
`mode: fillet` 尚未实现，会报 `ROUND.INVALID`，不要许愿。

## 硬边界（不许诺做不到的）

- `union` 是**网格合并**，不是布尔运算：重叠部分不会真正融合，仍是两个壳
- **不导 STEP / IGES**，只有网格（STL/OBJ）
- 三维是分面近似，**没有 NURBS/自由曲面/雕刻**
- 二维只有线/圆/弧/文字/线性标注，**没有完整 GB/ISO 标注体系**
- 单位只做换算，不做公差与配合

需要精确几何时，正确做法是接 OpenCascade（OCP/pythonocc），而不是硬用这个包。

## 给人看的效果

`build` 会给 ecad/draft 顺带出 SVG 预览。三维要预览，用仓库自带的纯 Python 软件渲染器：

```bash
python tools/render_preview.py --doc examples/bracket.solid.json --out preview.png
```

几秒出一张带轮廓线的等轴测图，不依赖任何图形库。

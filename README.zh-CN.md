# agentcad

**AI 原生的工程工具链。** 把三件"必须坐在电脑前、用鼠标点"的事 - 参数化三维建模、电气原理图、二维工程图 - 重做成智能体能直接驱动的形态：声明式 JSON 进去，真实文件出来，全程结构化诊断。

纯 Python 标准库，零第三方依赖。不装 950MB 的大型软件，不做 GUI 自动化，不截图点坐标，不碰容易崩的顶点索引。

![由 JSON 渲染出的支架](docs/render-bracket.png)

*上图是 `tools/render_preview.py` 直接渲染 `examples/bracket.solid.json` 里的网格得到的，不是画出来的。含原理图与图纸的完整页面见 [docs/preview.html](docs/preview.html)。*

```bash
pip install -e .
agentcad build examples/bracket.solid.json -o out/bracket
```

## 为什么做这件事

Blender、Eplan、AutoCAD 是为"一个人拿着鼠标"设计的。让智能体去开这些软件，等于逼它用别人的手：

| GUI 的隐含假设 | 智能体遇到的实际问题 |
|---|---|
| 文档活在运行中的会话里 | 状态不可见，每一步都要截屏 |
| 操作按位置寻址（"选中第 412 号顶点"） | 生成的脚本引用会漂移、会崩 |
| 报错是弹窗和堆栈 | 没有可分支的机器码 |
| 文件是二进制块 | 不能 diff、不能评审、不能合并 |
| 人持续提供意图 | 跑到第 40 步就丢了约束条件 |

业界常见答案是"无头 Blender"，代价很实在：约 953MB 安装量、用整数索引操作顶点的 `bpy` 接口、每次调用约 1.3 秒冷启动，而模型还在反复试错重来。

agentcad 走反方向：不去自动化界面，而是把界面从契约里去掉。

1. **声明式** - 几何是参数和 id，永远不是索引位置。
2. **可诊断** - 每个失败都是稳定错误码加修复提示，JSON 输出。
3. **协议优先** - 同一套能力同时是 CLI、Python API 和 MCP server。
4. **输出老实** - STL、OBJ、DXF R12、SVG、CSV，任何软件都能打开。

## 和传统软件比：哪赢、哪输

一张诚实的记分牌。"赢"是有实测依据的更快或更稳，"输"是真实的能力空缺，不是待办清单上的一句安慰。

| 维度 | Blender / EPLAN / AutoCAD | agentcad | 判定 |
|---|---|---|---|
| 安装 | 数百 MB 至数 GB，常需显卡与授权服务 | 52 KB 纯文本，零依赖 | 赢 |
| 冷启动 | 无头 Blender 约 1.3 秒 / 次 | 实测 0.10 秒（含解释器启动） | 赢 |
| 驱动方式 | 鼠标、面板、菜单、快捷键 | JSON + CLI + MCP，无界面 | 赢 |
| 脚本接口 | bpy 顶点索引 / COM / AutoLISP，随版本漂移 | id 引用，加对象不动旧几何 | 赢 |
| 失败反馈 | 弹窗、堆栈、日志文件 | 稳定错误码 + 提示（DOC/OBJ/SOLID/ECAD/DRAFT） | 赢 |
| 版本控制 | 二进制工程文件，无法 diff | 纯 JSON，可 diff 可评审 | 赢 |
| 批量与并行 | 单实例 GUI，批处理靠后台进程 | 无状态调用，天然并行 | 赢 |
| 许可成本 | 商业授权，按席位/年 | MIT | 赢 |
| 几何精度 | B-rep 精确曲面，公差可控 | 多边形网格，分面近似 | 输 |
| 布尔运算 | 精确 B-rep 并/差/交 | 真布尔切割（BSP CSG），结果是网格而非精确 b-rep | 输 |
| STEP / IGES | 支持，任意形状的精确模型 | 可读写 AP214；圆柱圆锥是解析面，其余为平面分面；无 IGES | 输 |
| 自由曲面 | NURBS、雕刻、修改器栈 | 不支持 | 输 |
| 制图规范 | GB/ISO 完整标注、符号库、图框 | 线、圆、弧、文字、线性标注 | 输 |
| 电气深度 | 符号库、端子排、跨页参考 | 器件、引脚、导线、网表、BOM | 接近 |

## 实测速度

`tools/bench.py` 在每个版本上跑同一件事：200×120×10 的板，按网格打 Ø8 孔（24 段）。六孔取三次最好：

| 阶段 | 0.9.2 | 0.10.0 | 倍数 |
| --- | --- | --- | --- |
| 布尔切割（六个刀具） | 12 400 ms | 66 ms | **187 倍** |
| b-rep 合并 + T 顶点缝合 | 95 ms | 9 ms | 10 倍 |
| 轮廓三角化 | 8.1 ms | 1.6 ms | 5 倍 |
| 挤出 | 8.6 ms | 1.9 ms | 4 倍 |
| STEP 写出 | 11 ms | 5.5 ms | 2 倍 |
| 整条基准 | 12 523 ms | 84 ms | **148 倍** |

三处改动撑起这个数：批量切割（所有刀具一棵树，不再逐个减）、T 顶点只在本面组的顶点里找、耳切用包围盒先筛掉大部分"被挡"测试。同样 12 秒，现在能做 200 个孔而不是 6 个。仍然慢的地方和慢多少写在 `docs/PERF.md`：200 孔的轮廓在耳切里要 2.5 秒，布尔结果比合并后的壳多出约 15 倍三角面。

## 三个领域

| 领域 | 替代 | 对象类型 | 产物 |
|---|---|---|---|
| `solid` | Blender / SolidWorks 建模 | box、cylinder、extrude（带孔）、revolve、transform、union | 二进制 STL、OBJ、manifest |
| `ecad` | Eplan 电气设计 | device、wire、note | 原理图 SVG、netlist.json、bom.csv、connections.csv |
| `draft` | AutoCAD 二维制图 | line、polyline、circle、arc、text、dim + 图层 | DXF R12、SVG 预览、bounds.json |

实测数据（Windows 11 / Python 3.13 / 无 GPU）：

- `bracket`：1052 个三角面，体积 53,103 mm³，水密，外形 120 x 60 x 24 mm
- `flange`：768 个三角面，体积 178,164 mm³，水密
- `control-panel`：5 个器件、7 根导线、自动推导 5 个网络、BOM 干净
- `plate`：4 个图层上 19 个 DXF 实体，含 2 个尺寸标注

## 用法

```bash
agentcad describe                 # 有哪些类型、字段、错误码（先调这个）
agentcad validate examples/bracket.solid.json
agentcad build examples/bracket.solid.json -o out/bracket
agentcad mcp                      # 启动 stdio MCP server
```

每条命令只打印一个 JSON 对象，退出码 0 成功 / 1 有错误 / 2 用法错误。不弹提示、不上色、不等按键。

## 下载与调用

> **发行名**：PyPI 上的 `agentcad` 属于另一个项目。本项目发行名是 `agentcad-ai`，
> 尚未发布；目前请克隆后 `pip install -e .`。命令仍是 `agentcad`。


零第三方依赖，Python 3.9 或更新，不用编译。四种用法，按需要挑一种。

**1. 克隆后直接跑**，不安装：

```bash
git clone https://github.com/SXQ0607/agentcad-K1.git
cd K1
python -m agentcad.cli --version
python -m agentcad.cli validate examples/bracket.solid.json
python -m agentcad.cli build examples/bracket.solid.json -o out/bracket
```

**2. 装成命令**，之后直接敲 `agentcad`：

```bash
cd K1
pip install -e .
agentcad --version
agentcad build examples/boolean.solid.json -o out/cut --formats stl,obj,step
```

**3. 作为库调用**，不起子进程：

```python
from agentcad import load
from agentcad.build import build

doc = load("examples/bracket.solid.json")
report = build(doc, out_dir="out/bracket")
print(report.ok, [f["path"] for f in report.files])
```

**4. 接进 MCP 客户端**，服务端走 stdio，提供四个工具：

```json
{
  "mcpServers": {
    "agentcad": {
      "command": "agentcad",
      "args": ["mcp"]
    }
  }
}
```

Windows 上若没有控制台脚本，改用
`{"command": "python", "args": ["-m", "agentcad.cli", "mcp"]}`。

装完自查：

| 命令 | 期望 |
| --- | --- |
| `agentcad --version` | 打印版本，退出码 0 |
| `agentcad validate examples/bracket.solid.json` | 返回 `ok: true` 的 JSON |
| `agentcad describe` | 完整对象与字段清单 |
| `agentcad schema` | 文档的 JSON Schema |

所有命令只输出一个 JSON 对象，退出码 0（成功）/ 1（校验失败）/ 2（用法错误）。
没有交互提问，不需要终端，也没有要点的按钮。

## 文档格式

```json
{
  "schema": "agentcad/1",
  "kind": "solid",
  "name": "bracket",
  "units": "mm",
  "objects": [
    { "id": "plate", "type": "extrude", "height": 6,
      "profile": { "outer": [[0,0],[120,0],[120,60],[0,60]], "holes": [[]] } },
    { "id": "boss", "type": "cylinder", "radius": 15, "height": 18, "inner_radius": 6 },
    { "id": "boss_placed", "type": "transform", "target": "boss", "translate": [60, 30, 6] },
    { "id": "bracket", "type": "union", "parts": ["plate", "boss_placed"] }
  ]
}
```

对象是一张平表，引用只认 id。追加一个对象、改一个 id、调整顺序，都不会悄悄改掉你没有碰过的几何。单位在文档头声明一次，内部统一换算成毫米。

## 电气：连接关系是推导出来的

```json
{ "id": "W1", "type": "wire", "from": "PS1.V+", "to": "QF1.1", "net": "+24V" }
```

网表用并查集推导，不存储、不手工维护。网表、BOM 和原理图是同一份源的三次投影，因此不可能互相矛盾。两个不同的显式网络名落在同一个引脚上，就是短路，直接校验失败。

## 二维：图框由几何算出

外框范围从几何自动计算，不会有图形跑到框外。DXF 写成 AC1009（R12），这是至今所有 CAD 都还能直接打开的方言。

## 块、图框、样条与剖面线

二维又补了四种对象，不用开制图软件也能出一张完整图纸。

**块与插入**：几何只定义一次，到处盖印。

```json
{ "blocks": { "bolt": [ {"id":"ring","type":"circle","c":[0,0],"r":4} ] },
  "objects": [ { "id":"B1","type":"insert","block":"bolt",
                 "translate":[60,75], "rotate":0, "scale":2 } ] }
```

`translate`、`rotate`、`scale`、`origin` 作用于块内每个成员；成员 id 被重写成 ```<insert_id>_<n>```，同一块插两次也不会撞名。嵌套插入被刻意忽略——看得见的递归比缺一个功能更糟。

**样条**：Catmull-Rom 过点插值，`resolution` 控制每段采样，`closed` 可闭环。

```json
{ "id":"S1","type":"spline","points":[[40,160],[70,185],[110,150],[150,180]],"resolution":10 }
```

**剖面线**：扫描线填充，支持带孔的环。

```json
{ "id":"H","type":"hatch","spacing":6,"angle":45,
  "boundary":[[45,65],[155,65],[155,135],[45,135]] }
```

`boundary` 可以是单环，也可以是环的列表（先外环再孔）；交点排序后按奇偶规则成段，孔内自然留空。输出是普通 LINE 实体，任何 DXF 阅读器都能画。

**图框**：A0–A4，带内外框和标题栏字段。

```json
{ "id":"F","type":"frame","size":"A4","landscape":true,
  "fields":{"title":"BRACKET PLATE","number":"A-102","material":"6061-T6",
            "scale":"1:1","date":"2026-12-24","author":"SXQ0607"} }
```

装订边 25 mm、其余 10 mm；标题栏 180×40 mm 在右下角。实测 `examples/framed.draft.json`：一张图纸 19 个实体（图框、内框、标题栏、零件轮廓、4 个螺栓块、剖面线、样条、文字）。

## 跨页页码与装配干涉

**电气分页**：`device` 与 `terminal` 增加 `sheet` 字段。端子没有 `label` 时按出现顺序自动编号 `X1`、`X2`……两端不在同一页的导线画成红色并标注 `X1 >2`；SVG 里每个器件右下角带页码。`connections.csv` 多两列：

```
tag,wire,from,to,net,from_sheet,to_sheet
```

**零件干涉**：`inspect` 以前只看单件，现在指向装配体时会两两检查根对象：每一对重叠给出相交包围盒与重叠体积，并报 `INSPECT.INTERFERENCE`。实测装配示例三对（16000 / 1536 / 2560 mm³）。方法字段写的是 `bbox`——包围盒相交是"值得查一下"的怀疑，不是碰撞证明。

## 三视图、阵列与批量

三件在 GUI 里很啰嗦、在这里一行的事。

**从实体直接出三视图** - 不打开任何制图软件，投出第一角法的三视图：

```bash
agentcad views examples/bracket.solid.json -o out/views
# -> bracket_views.dxf（图层 FRONT/TOP/SIDE）、bracket_views_preview.svg、bracket_views.json
```

只画朝向观察者的面的边，平板和棱柱上是精确的。实测 bracket：主视 272 段、俯视 260 段、左视 272 段，一张图上以 12mm 间距排布，并与模型包围盒核对（120×24、120×60、60×24）。

**阵列** - 不用手写一串重复对象：

```json
{ "id": "bosses", "type": "pattern", "target": "boss_at",
  "mode": "circular", "center": [60, 30, 0], "count": 6 }
```

支持线性（`axis` + `step`）和圆周（`center` + `start`/`sweep`），实体与二维实体都能阵列，圆弧角度和文字旋转会跟着转。阵列套阵列会被拒绝——那几乎永远不是本意。

**批量** - 一份模板、一张 CSV，出 N 个零件：

```bash
agentcad batch examples/batch/block.tpl.json examples/batch/sizes.csv -o out/batch
# -> out/batch/{small,medium,large}/ 与 summary.json
```

占位符写成 `{{name}}`；数字占位符不要加引号，替换后才是数字。实测一次调用出三个变体，体积 19,983 / 60,407 / 133,639 mm³，全部水密。

## 标注、自检、改图

**有含义的尺寸** - 五种，不只是线性标注：

```json
{ "id": "D3", "type": "dim", "kind": "diameter", "target": "C1", "angle": 45, "tol": [0.1, -0.1] }
```

`linear`、`aligned`、`diameter`、`radius`、`angular`，再加 `leader` 引线。直径与度数在 DXF 里用 AutoCAD 控制码 `%%c` / `%%d`，SVG 预览会换成真正的 Ø 与 °。实测 `examples/annotated.draft.json`：4 个图层共 38 个实体。

**交付打印前先自检**：

```bash
agentcad inspect examples/bracket.solid.json -o out/inspect
```

输出体积、表面积、是否水密、等效壁厚（2V/S）、最小边长与三角高、45° 悬垂面积占比，并给 `INSPECT.THIN_WALL` / `SMALL_FEATURE` / `OVERHANG` 警告。实测 bracket：等效壁厚 5.22mm、悬垂占比 2.9%。

**改别人的图纸**：

```bash
agentcad import-dxf old.dxf -o old.draft.json --build
```

读入 R12 子集（LINE、CIRCLE、ARC、TEXT、POLYLINE/VERTEX、LWPOLYLINE），转成你熟悉的那套 JSON。在 plate 示例上验证过往返：每个实体都能回来。

## 和传统 CAD 的内核差异

不是功能清单的差别，而是"程序认为什么才算真实"。图形界面的 CAD 维护的是
一份靠人眼和鼠标校准的活文档；这里维护的是一份落盘的主张，程序可以读、可以查、
可以重放。下面每一条都由此推出。

| 维度 | 传统 CAD | agentcad | 判定 |
| --- | --- | --- | --- |
| 几何 | B-rep + NURBS，真圆真柱面 | 多边形 b-rep，平面面 | 落后：圆柱仍是分面环 |
| 状态 | 在内存，撤销栈，不可 diff | 磁盘 JSON，逐行可比 | 领先 |
| 驱动面 | 鼠标、视口、模态对话框 | 一份 JSON、CLI、MCP | 对机器领先 |
| 失败信号 | 对话框里的红字 | 稳定错误码 + 说明 + 提示 + 数据 | 领先 |
| 批量 | 宏、插件、PDM 队列 | `batch`，一次调用出 N 个变体 | 领先 |
| 冷启动 | 数秒到数分钟，数百 MB | 约 0.1 秒，零依赖 | 领先 |
| 装配 | 配合约束求解、三维干涉 | 零件列表 + 包围盒干涉 | 落后 |
| 出图 | 另一张图纸，人工同步 | 从模型投影，无隐藏线消除 | 接近 |
| 互操作 | STEP / IGES / Parasolid 与几十年库 | 0.5.0 起能出 STEP，还不能读 | 落后 |
| 标准件库 | 紧固件、符号库、PDM 集成 | 没有，且刻意不做 | 不做 |

前两列才是重点。CAD 文件回答"这看起来像什么"，这些文档回答"当初要的是什么"。
所以一年后还能用 40 行 JSON 重建同一个零件，两个变体可以逐行对比，
模型也能用一个错误码而不是一个对话框来失败。同样地，几何是最弱的一环：
NURBS 换来的是精确，代价是一个没人能在周末重写的内核。

## 真布尔与 STEP 导出

0.5.0 加了两件事，也把一件旧事说清楚了。

**真布尔**：`union` 一直是网格合并，两个零件一重叠就错。新增 `boolean`
对象做切除、熔合、求交：

```json
{ "id":"cut", "type":"boolean", "op":"subtract", "parts":["plate","bore","slot"] }
```

parts 从左到右依次作用：板减孔再减槽。实测 `examples/boolean.solid.json`：
57,600 mm³ 的板，挖掉 Ø24 孔与 80×14 槽后为 47,411.527 mm³。两个 40×40×20
的方块共用一个角，熔合 / 切除 / 求交分别为 60,000 / 28,000 / 4,000 mm³，误差小于 0.5 mm³。
算法是 BSP 树 CSG，平面容差 1e-7 mm。

**STEP 导出**：`agentcad step FILE -o DIR` 每个根对象写一个 AP214 文件，
`build --formats stl,obj,step` 也能在常规构建里附带。文件是真 b-rep：
共面三角合并成面、T 顶点缝合、输出 CLOSED_SHELL + ADVANCED_FACE，不是把三角汤
包一层 STEP 外壳。实体映射、精度预算和缺口见 `docs/STEP.md`。实测切孔后的支架：
50 个面、2,386 个实体、93 KB，结构自检通过。

## STEP 里的真曲面

0.6.0 补上了写出侧最大的一个缺口。圆柱不再是一圈 64 个平面：原语直接写成
`CYLINDRICAL_SURFACE` / `CONICAL_SURFACE` 加 `CIRCLE` 边，跟真内核产出的一致。

```bash
agentcad step FILE -o out/step                    # auto：能精确就精确
agentcad step FILE -o out/step --surface faceted  # 强制分面
```

| 零件 | 面 | 曲面类型 | 边 | 实体 |
| --- | --- | --- | --- | --- |
| 圆柱 Ø24×40 | 3 | 1 圆柱 + 2 平面 | 2 圆 + 1 缝线 | 59 |
| 圆锥 Ø40→Ø12×30 | 3 | 1 圆锥 + 2 平面 | 2 圆 + 1 缝线 | 60 |
| 切孔支架（布尔结果） | 50 | 全平面 | 全直线 | 2,386 |

布尔结果刻意保持分面：三角汤不记得哪些三角形曾经属于一个圆柱，凭空造一个曲面
就是撒谎。下游更认分面时可用 `--surface faceted` 走回旧路径。

另附两份方案文档：`docs/STEP-IMPORT.md`（读取器与装配树，含实体子集与
round-trip 验收）与 `docs/ROUNDING.md`（倒角、倒圆、解析倒圆三段，各自可独立使用）。

0.8.0 起还多了两件事：`import-step --mesh` 把读到的 b-rep 三角化成 STL；
`round` 对象给零件的所有凸边倒角（阶段 A）。半径倒圆仍是拒绝而不是近似。

## MCP 接入

```json
{
  "mcpServers": {
    "agentcad": { "command": "agentcad", "args": ["mcp"] }
  }
}
```

四个工具：`agentcad_describe`（能力清单）、`agentcad_validate`（诊断）、`agentcad_build`（导出并返回文件大小与 sha256）、`agentcad_info`（对象盘点）。

## 能力边界（不吹）

- **没有 B-rep 内核。** `union` 是三角网格合并，不是布尔运算；重叠的零件仍是重叠的壳。要做制造级实体，仍然得用 OpenCascade - 这是为 300KB 安装量做的刻意取舍。
- **三维只出 STL/OBJ。** 不导 STEP，STEP 需要精确几何内核。
- **不出 G 代码，不做有限元，三维曲面是多边形化的。**
- **二维是制图，不是 BIM。**
- **单位只做换算，不跟踪。** 内部一律毫米。

## 补齐路线

上面那些差距是真的，但都长在稳定的边界后面：三个 domain 是独立模块，换内核不需要动文档格式。下面只写我会按什么顺序做，不当承诺。

1. **精确几何** - 把网格内核换成 OpenCascade（OCP / pythonocc）：B-rep 实体、真布尔、STEP/IGES 出口。前四项差距只有这一条能真正补上。
2. **电气深度** - 导入 KiCad 符号库，补端子排、跨页参考、自动编号。
3. **制图规范** - GD&T 标注库、图框标题栏、剖面线、剖视图。

刻意不做：自由曲面、有限元、CAM / G 代码。那些是另外的产品，不是这里缺的功能。

## 测试

```bash
python -m unittest discover -s tests -v
```

24 项测试覆盖带孔三角化、回转体体积对解析圆柱、水密性、绕向自动修复、引用环、网络推导、短路检测、DXF 结构、SVG 矩形坐标映射回归与 MCP 协议。跑测试同样零依赖。

## 许可

MIT，见 [LICENSE](LICENSE)。

---
name: k1cad
description: 用 K1CAD 的声明式 JSON 生成多边形 3D 网格（含原生样条扫掠、Loop 细分、SDF 平滑融合与多材质 PBR/贴图 GLB 导出）、有限子集的 STEP、电气原理图/网表/BOM 与二维 DXF R12/SVG，并通过 CLI 或 MCP 做严格字段校验和结构化诊断。纯标准库零第三方依赖、无 GUI，适合 AI agent 直接秒级出三维与有机资产。制造级精确 B-rep、骨骼绑定与渲染、完整 GB/ISO 标注不属于其能力。
---

# K1CAD 智能体操作指南

软件包、CLI、MCP 工具前缀和本 Skill 名都叫 **`k1cad`**。文档顶层的 JSON 字段仍写 `"schema": "agentcad/1"`，这是为了兼容既有文档格式，不要把软件包重新命名回 `agentcad`。

## 1. 先确认运行环境，再获取能力清单

```bash
k1cad --version
# 未安装命令但位于仓库根目录时：python -m k1cad.cli --version
```

K1CAD 运行时代码要求 Python 3.11+，且只用标准库。不要为运行它自行安装一堆第三方包。若在仓库克隆里工作，可执行 `python -m pip install -e .` 获得 `k1cad` 命令。

安装本 Skill（在已安装 K1CAD 包后）：

```bash
k1cad skill --dir ./skills
```

第一次使用必须先调 `k1cad_describe`（或 `k1cad describe`）以及 `k1cad_schema`（或 `k1cad schema`）。字段名以这些输出为准，不要凭经验写 `width`、`dimensions` 等字段。

## 2. 新任务默认使用严格模式

MCP 文档类工具传 `"strict": true`；CLI 使用：

```bash
k1cad validate design.json --strict
k1cad build design.json -o out/result --strict
```

规则区别：

- **非严格默认模式**：未知字段会产生 `OBJ.FIELD_UNKNOWN` 警告，但建模器仍可能忽略它。例如把 `radius_top` 错写为 `raduis_top`，结果可能是尖圆锥而不是截头圆锥，`ok` 仍可能为 true。
- **严格模式**：所有未知对象字段都报错并阻止构建。AI 自动流水线应优先使用严格模式。

最小三维示例：

```json
{
  "schema": "agentcad/1",
  "kind": "solid",
  "name": "plate",
  "units": "mm",
  "objects": [
    {
      "id": "base",
      "type": "extrude",
      "height": 6,
      "profile": {
        "outer": [[0, 0], [120, 0], [120, 60], [0, 60]],
        "holes": [[[11, 10], [19, 10], [19, 20], [11, 20]]]
      }
    }
  ]
}
```

对象引用只用稳定 `id`，不要依赖数组下标；重复 `id` 和引用环会报错。单位可选值来自 `describe`/`schema`（包括 `mm`、`cm`、`m`、`in`、`ft`、`um`、`mil`），内部统一换算成毫米。

## 3. 读取结果时同时检查 `ok` 和 `delivery_ready`

`Report` 结果现在同时包含：

- `ok`：`errors` 为空。**只代表没有这些错误，不代表尺寸符合用户意图。**
- `delivery_ready`：`ok` 为 true 且 `warnings` 为空。它是自动化流程的保守门禁。

还要检查：

1. 预期输出是否都出现在 `files` 中（含文件大小和 sha256）。
2. 三维 `stats.parts[*].mesh.watertight` 与体积、包围盒是否满足任务预期；普通 `union` 重叠壳体即使拓扑水密也不等于融合实体。
3. `ROUND.EDGE_NOT_CONVEX` / `ROUND.EDGE_TOO_SHORT` 是否表示倒角被跳过。
4. 客户图纸要求的尺寸、公差、孔位是否在独立 `spec` 或外部测量中核对过。当前 `delivery_ready` **不自动核对用户意图**。

不要对同一份未修改的错误文档反复重试。根据 `code`、`field`、`hint` 修正后再验证。

## 4. 常用能力选择

### 三维实体与布尔

支持类型包括 `box`、`cylinder`、`extrude`、`revolve`、`transform`、`union`、`boolean`、`round`、`sphere`、`torus`、`prism`、`cone`、`pattern`。

- 普通 `union` 是**网格合并**，重叠壳体可能保留；真正挖孔/切除使用 `{"type":"boolean","op":"subtract","parts":["plate","tool"]}`。
- `parts` 从左到右顺序作用。`round` 当前只做凸边 `chamfer`，不支持 `mode: fillet`（会被拒绝）。
- `pattern` 支持线性/环形，阵列套阵列会被拒绝。
- 多边形耳切失败、退化轮廓或自交可能产生错误，必须根据结构化诊断简化轮廓或分块。
- `cone` 字段白名单不含 `z0`（严格模式会拒收 `z0`），需要抬升圆锥时请包一层 `transform` 的 `translate`。

### 原生有机造型与曲面扩展（0.16.0+native.1 起，纯标准库）

以下类型同样走声明式 JSON 与 `--strict` 校验，无需 numpy、Blender 或任何外部建模软件：

- `ellipsoid`：`{"id":"e1","type":"ellipsoid","radii":[20,12,30]}`（原点居中椭球，`segments`/`rings` 可选）。
- `capsule`：`{"id":"c1","type":"capsule","radius":8,"length":40}`（沿 Z 居中胶囊体，总高 `length + 2*radius`）。
- `sweep`：沿三维样条扫掠截面，平行输运标架自动防扭转：
  - `path`（必填，`[[x,y,z],...]` 至少 2 点）、`radius`（圆截面默认 10）或 `profile`（自定义 `[[u,v],...]`）、`sides`（默认 24）、`steps`（每段样条采样数，默认 10）；
  - `taper: [s0, s1]`（起末缩放，`0` 收成尖角极点，适合做龙尾、兽角、飘带收尖）、`twist`（总扭转角度）、`ellipse: [eu, ev]`（椭圆截面比例）、`closed`（路径闭环成环）、`cap`（默认 true）、`curve`（`catmull` 或 `linear`）。
- `subdivide`：`{"id":"sm","type":"subdivide","target":"part1","iterations":1}`，对三角网格做 Loop 细分平滑（`iterations` 1–4），继承子件逐面材质。
- `smooth_fuse`：解析 SDF 平滑布尔融合 + 行进四面体提取，把多个体块融合成**单一水密有机体**（不留重叠壳）：
  - `elements`：元素数组，每项含 `shape`（`sphere` / `ellipsoid` / `capsule` / `box` / `torus`）、`pos: [x,y,z]`、可选 `rotate: [rx,ry,rz]` 与对应尺寸字段（`radius` / `radii:[rx,ry,rz]` / `length` / `size:[sx,sy,sz]`（可选 `round` 倒圆） / `tube`）；`op` 为 `union`（默认）或 `subtract`（平滑挖空孔窍）；`blend` 可单独覆盖该元素的平滑半径。数组里至少保留一个 `union` 元素。
  - 顶层 `smooth`（默认平滑融合半径，单位同文档 `units`）与 `resolution`（最长轴体素格数，默认 40，范围 12–120；复杂孔窍建议 48–56）。
  - 注意：`smooth_fuse` 的几何由体素场重采样生成，不能作为高精度尺寸加工件；做雕塑、山石、角色体块、云朵等有机资产最合适。

### 材质、贴图与 GLB 导出

文档顶层可声明命名材质字典 `"materials"`，对象用 `"material": "材质id"` 引用，也可直接传内联材质对象：

```json
{
  "materials": {
    "jade": { "color": "#4D8E80", "roughness": 0.27, "metallic": 0.08 },
    "celadon": {
      "color": "#5DA192", "roughness": 0.2, "metallic": 0.05,
      "texture": { "kind": "bands", "scale": 5, "size": 128, "color2": "#EBD18A", "mapping": "cylindrical" }
    }
  }
}
```

- 材质字段：`color`（`#RRGGBB` sRGB）、`roughness`、`metallic`（均 0–1）、`emissive`（`#RRGGBB`）与 `emissive_strength`、`opacity`（<1 开启 BLEND）、`double_sided`、`texture`（程序化贴图：`kind` 为 `bands`/`stripes`/`checker`/`speckle`，`mapping` 默认 `cylindrical` 柱面环绕，顶底面自动平面投影；或 `box` 投影）。
- **材质继承规则**：`union` / `transform` / `pattern` / `subdivide` 不指定自身 `material` 时自动继承子件各自的材质；指定自身 `material` 则覆盖全部子面。因此多色部件可直接 `union` 成一个整体导出而不串色。
- GLB 导出：`k1cad build design.json -o out --formats glb --strict`（`glb` 已加入 solid 默认导出格式）。每个根对象生成 `<id>.glb`，多根对象额外生成总装 `model.glb`。GLB 内嵌 PBR 材质、内嵌 PNG 贴图与按折痕角（42°）平滑的顶点法线，坐标由毫米 Z-up 自动转换为标准米 Y-up。OBJ 同步输出折痕角平滑法线与配套 `.mtl`。
- 不同 `material` 引用会校验 `MAT.REF_UNKNOWN`、非法颜色报 `MAT.COLOR_INVALID`；可用 `k1cad describe` 查看全部字段与 `materials` 说明。

### STEP 导出与导入

```bash
k1cad step design.json -o out/step
k1cad build design.json -o out/all --formats stl,obj,step
k1cad import-step in.step
k1cad import-step in.step --mesh out/model.stl
```

- `k1cad step` 对圆柱/圆锥及其纯平移（无非默认缩放、旋转、镜像）可输出解析 `CYLINDRICAL_SURFACE`/`CONICAL_SURFACE`；其他情况走平面分面。读取报告中的 `parts[i].surface` 再向用户说明。
- 非默认 `scale` 会自动回退分面路径，以保证几何尺寸正确，而不是误写未缩放解析体。`build --formats ...step` 使用标准分面构建路径。
- `import-step` 优先支持本项目文档列出的 STEP 子集，不是任意第三方复杂装配/NURBS/裁剪曲线通用读取器。务必看 `problems`，转 STL 时看 `mesh.watertight`。
- **不要把内部 round-trip 测试说成 SolidWorks／FreeCAD／OpenCascade 已验收。** 这些外部内检尚未纳入 CI。

### 电气原理图与 BOM

对象包括 `device`、`terminal`、`wire`、`note`，支持 `sheet` 跨页字段。端点格式 `deviceId.pinId` 必须与声明的引脚一致。

并查集从同一份连接源推导网表，再生成 SVG、网表和 BOM，所以三者相互一致。但输入的 `part` 和 `pins` **不会与厂家数据手册核对**：无元器件库、无完整 ERC、无电气额定值和保护配合计算。遇到 `ECAD.PIN_SHORTED` 不要猜哪个网络名正确，应让用户确认设计意图。

### 二维图纸与 DXF

支持线、多段线、圆、圆弧、文字、多种 `dim`、`leader`、`spline`、`hatch`、文档级 `blocks`/`insert`、`frame`、`pattern`。

- DXF 为 R12 ASCII。`dim` 是线和文字，不是原生 `DIMENSION` 实体；`insert` 展开块几何，不是原生块引用。尺寸文字本身可在纸面读数，但不具备关联式参数编辑能力。
- **非 ASCII 文字**会在 DXF 中被替换为 `?`，并产生 `DRAFT.NON_ASCII_TEXT` 警告，此时 `delivery_ready` 为 false。要保留中文请查看 SVG，或在 DXF 中使用 ASCII 标签并说明原因。
- `k1cad import-dxf old.dxf -o old.draft.json` 只读取文档声明的实体子集，跳过项给 `IMPORT.UNSUPPORTED` 警告。加 `--build` 可同时重建并检查 `build` 字段。

### 批量、三视图与网格检查

```bash
k1cad batch template.json sizes.csv -o out/batch --jobs 2
k1cad views part.solid.json -o out/views
k1cad inspect part.solid.json -o out/inspect
```

- 模板中 `{{param}}` 做文本替换；数值占位符在 JSON 模板里不要加引号。CSV 的 `name` 列命名变体。`--jobs 0` 使用全部核心进程。
- `views` 输出第一角法三视图 DXF/SVG，不做完整隐藏线消除，也不是自动完整生产图。
- `inspect` 的 `2V/S` 是等效厚度而非局部真实壁厚，最小三角形边长不是物理特征尺寸，干涉只算包围盒。不能据此单独判定可打印或可加工。

## 5. MCP 工具（11 个文档/建模任务）

配置：

```json
{"mcpServers":{"k1cad":{"command":"k1cad","args":["mcp"]}}}
```

工具共 11 个，与除传输和本地打包工具外的 CLI 文档任务一一对应：

`k1cad_describe`、`k1cad_schema`、`k1cad_validate`、`k1cad_build`、`k1cad_info`、`k1cad_views`、`k1cad_batch`、`k1cad_inspect`、`k1cad_import_dxf`、`k1cad_import_step`、`k1cad_step`。

- 文档工具一般传内联 `document` 或文件 `path`；建议加 `"strict": true`。
- `k1cad_batch` 传 `template`、`table` 文件路径，可选 `out_dir`、`limit`、`jobs`。
- `out_dir` 对构建类 MCP 工具可省略，会使用安全默认目录；仍应在受控工作区中运行本地服务器。
- 协议版本固定回应服务支持的 `2025-06-18`；非法 JSON-RPC 参数结构会返回错误对象，不应导致服务器退出。

## 6. 最终交付给用户的说法

除非另做了外部验证，只说“已生成并通过工具内部校验（或存在以下警告）”，不要说“保证可加工/可直接投产/已被 SolidWorks 验证”。有警告时明确列出，并说明为什么 `delivery_ready` 为 false。


## Native Realism Extensions (0.16.0+native.1)

Pure stdlib, zero third-party runtime dependencies. Strict `Document(raw, strict=True)` supports:

1. `sweep` extras (organic tubes, horns, muscular limbs, scaled bodies):
   - `radius_keys`: `[[frac, scale], ...]` non-uniform radius profile along path (`frac` in `0..1`, Hermite interpolated).
     With N control points and `steps=S`, control point `k` sits at `frac = k/(N-1)`.
   - `scales`: `{ "rows": int, "cols": int, "height": mm, "belly_half_deg": deg }` overlapping imbricated scale
     displacement with ventral plastron on `-Z` underside. Topology unchanged, watertight, ~0.03s per part.
2. `smooth_fuse` SDF sculpting extras:
   - `noise`: `{ "amp": mm, "freq": 1/mm, "octaves": 1..5, "ridge": 0..1, "seed": int }` narrow-band fractal/ridged
     surface displacement (band-limited so topology stays closed).
   - `relax`: int `0..12` volume-preserving Taubin smoothing passes after Marching Tetrahedra (removes voxel
     staircase artifacts on cave rims and fillets without shrinking volume).
   - Kernel fix (2027-01-01): fixed stale loop variable `fo` in subtract branch that previously caused all
     `subtract` elements to be silently skipped whenever the last union element's AABB corner hit uninitialised
     air (`BIG_OUT`). Regression tests in `tests_native/test_smooth_fuse_regression.py`.
   - `elements[].shape` supports `sphere | ellipsoid | capsule | box | torus` (`torus` hole axis = local `Z`).
     `resolution` hard range `12..120` (strict validation rejects `>120`). Keep `noise.amp` below ~0.4x minimum
     bridge/web thickness so thin rims are not chewed into jagged teeth.
3. Materials & PBR:
   - `texture.kind`: `qinghua` (underglaze-diffused blue-and-white lotus scroll with foot clay & crazing),
     `gilt_bronze`, `taihu_stone`, `lacquer_wood` (plus legacy kinds).
   - `texture.size`: int `16..1024` or `[w, h]`; `normal_strength` (`0.5`..`1.0` gentle; avoid `>1.6` slope blowout).
   - `mapping`: `"cylindrical" | "cyl_full" | "box"`. Use `"cyl_full"` on `smooth_fuse` organic meshes instead of
     `"box"` (`box` picks projection axis per triangle face, causing adjacent-triangle UV jumps / checker tearing).
   - Non-revolved complex sculptures/rocks: for photorealistic surfaces prefer 3D world-space vertex tint + ray AO
     baked into `COLOR_0` (zero UV seams/poles/stretching), smooth metallic/roughness constants, and true SDF
     geometry relief rather than strong normal maps. See `build_realistic_assets.py` and `bake_ao_glb.mjs`.
4. Export & Rendering:
   - `write_glb(..., smooth_angle=...)` exports baseColor/normal/ORM PBR sets plus `TANGENT` (VEC4 handedness).
     Rotate geometries only via inner transforms; keep `"material"` on leaf geometry objects only (not `union`/`transform`).
   - Parallel frame rendering for FF: `render_parallel.mjs` (6 workers renders 1080 frames at 1080p in ~32s on
     i9-14900HX + RTX4060; verified same closed-form `window.__setT(t)` frame function as serial `render.mjs`).


## 原生雕刻与连续放样扩展（native.2 实测契约，纯标准库）

- `profile_loft`（任意非凸截面一体连续皮放样，适合唇弓/带嘴裂头骨/异形躯干）：
  - `path`（K 个 `[x,y,z]`）与 `profiles`（K 行局部 `[u,v]` 点列）**长度必须相等**；每行点数 **M 相同且 ≥4**。
  - 局部世界坐标 = `center + nvec*u + bvec*v`；XZ 平面路径恒有 `nvec=(0,1,0)`（`u` 为横向 Y），`bvec=(-tz,0,tx)`（近竖直向上）。
  - 截面点按 **CCW**（底中→+u 右侧向上→顶中→-u 左侧向下）排列时外法线 `(dv,-du)` 朝外。由右半侧顶→底序列 `right_tb` 拼 CCW 的正确写法：`reversed(right_tb) + [[-u,v] for (u,v) in right_tb[1:-1]]`（左半侧绝不能再 `reversed`，否则成 8 字自交内翻）。
  - 内置 2D 控制轮廓自相交拦截（bowtie 直接 `ValueError`）；截面内插值用向心 Catmull-Rom（α=0.5）+ 真实弧长均匀重采样到 `sides`。保持各点相对截面质心的极角严格单调可彻底消除纵向锯齿。
  - `bumps` 元素为 `[s_c, theta_deg, amp_mm, sigma_s, sigma_theta_rad]`：5 元素时 `s_c` 为站点均匀参数分数 `i/(m-1)`，`sigma_th` 单位是**弧度**（0.11 rad ≈ 6.3°）。注意相邻凸起/凹陷 `sigma_th` 过宽会互相抵消！
  - `cap_start`/`cap_end`：`"round"`（圆帽，会在后端伸 `0.32*截面最大跨度` 的圆帽，注意别露在颈外）/ `"pole"`（极点）/ `"flat"`（平盖）。
- `sculpt_loft`：`sections` 为 `[[s_frac, half_w, half_h, off_u?, off_v?], ...]`（半宽沿 `u`、半高沿 `v`，单位 mm；`exp_keys` 控制超椭圆指数 2=椭圆）；支持 `bumps` 与毫米坐标 `strokes` 笔画浮雕。路径控制点数与 `sections` 列表长度不强制相等（内部按弧长插值）。
- `sweep`（解析连续肌肉管/弯爪，零 SDF 体素波纹）：`path` + `radius` + `radius_keys [[frac,scale],...]`（实际半径 = `radius * scale`，截面为单位圆）+ `ellipse_keys [[frac,eu,ev],...]`。初始 `nvec` 由 `(1,0,0)` 投影，`bvec = cross(tvec,nvec)` 在竖直腿转水平前掌过程中保持 `±Y`（故 `ev` 控制脚掌横向加宽）。肢体建议直接用一条连续 `sweep` 从躯干内部穿到掌部，避免大量密集 `ellipsoid` 组成的 `smooth_fuse` 产生离散扇贝层纹（SDF `resolution≤120` 体素大于椭球间距所致）与肉肠头接缝。
- 材质与 AO：`materials.<name>.texture` 支持原生 PBR 预设 `gilt_bronze`（水银古鎏金包浆）、`qinghua`、`taihu_stone` 等，配 `"size":512, "mapping":"cyl_full"` 连续无缝 UV 可内嵌 baseColor/normal/ORM 三贴图进 GLB。注意：`bake_ao_glb.mjs` 的 `gilt2`/`stone` 模式会主动 `delete baseColorTexture` 只留纯色 AO；若需保留贴图并叠加 AO 顶点色，须使用 `--tint gilt_tex`。

---

## 参数化走兽模板与零积分前置门禁、FF 一键出片（产线级契约，纯标准库）

> 尚总路线原则：不要靠几十轮人工看图改参死磕单件资产。优先使用参数化模板与自动门禁，让建模与出片一次成型、低积分批量生产。

### 1. 参数化唐龙模板（Python API 与 CLI）
- Python：`from k1cad.templates import tang_dragon_spec`；`spec = tang_dragon_spec({"neck_height_mm": 86, "head_pitch_deg": 8}, name="my_dragon")`（返回严格 `agentcad/1` dict，可直接 `model.Document(spec, strict=True)`）。
- 常用语义参数（越界自动钳制，未知键忽略）：`neck_height_mm`(颈高)、`neck_lean_x_mm`(颈前倾)、`body_lift_mm`(躯干升降)、`head_pitch_deg`(正=俯首/负=昂首)、`stride_scale`(跨步)、`lift_height_mm`(抬爪高度)、`leg_thickness`(腿粗细)、`snout_scale`(吻长)、`mouth_open_mm`(张嘴)、`jaw_drop_mm`(下颌垂肉)、`dorsal_count`(背棘数)、`head_sides`/`head_steps`/`body_sides`(面数预算)。
- CLI 一键产出合格 GLB（含前置自检、共享缓存合并、写 GLB、`bake_ao_glb.mjs --tint gilt_tex` 保留贴图、GLB 贴图门禁）：
  `python D:/projects/doubao_nezha_lab/pipeline/build_tang_dragon.py --name <id> --params-file <params.json> --out-dir <dir>`（exit 0 全过；exit 2 前置门禁拦截，不烧 AO 算力）。

### 2. 零积分前置门禁 `k1cad.preflight`
- `preflight.preflight_doc(doc, root_id, mesh_cache=cache)`：在烘 AO/渲图前纯数学检查并指名报错对象 ID：材质解析被静默丢弃成 `__default__`（0.01s 抓出 texture 未知字段坑）、穿地（含肇事对象 minZ）、悬空未连接（冠/角/须/眼睑/眼球/爪趾/肘刺与母体表面距离）、水密、面数预算。
- **共享缓存提速**：传入外部 `cache = {}` 给 `preflight_doc(..., mesh_cache=cache)` 后，再用 `mesh_of(doc, root_id, cache, set())` 合成根网格，直接复用已算零件网格（合并仅约 0.35s，不用重算 30s）。
- `preflight.preflight_glb(glb_path, expect_pbr=True, expect_ao=True)`：纯 stdlib 解析 GLB JSON chunk，验证 `baseColorTexture`/`metallicRoughnessTexture`/`normalTexture`/`COLOR_0` 与 `images` 真实内嵌。

### 3. FF 一键展品出片（无图机检闭环 + 6 进程并发渲染）
`python D:/projects/doubao_nezha_lab/pipeline/asset_reel.py --glb <abs.glb> --title "<≤10字>" --l1 "..." --l2 "..." --l3 "..." --duration 12 --target-height 1.0 --close-frame-ratio 0.46 --out-dir <交付目录>`
- 按 GLB 真实包围盒 + 视场物理高度公式自动排三镜（侧面全身/龙首微距/3/4 拉远），左上角干净展签。
- 机检全走 `manifest`/`layout`/`shots`/`audit_visual`（像素与文字盒），**0 张图给 AI**；高饱和超标只调 `grade.saturate`（隔离副本 `engine/layers.js` 已支持 `params.saturate`），不改变相机景别。
- 自动 `node --check` → 6 worker 并发渲染 → ffmpeg → 官方 `ff.mjs check` 五项体检 → 生成 1 张 `审片总览_2x2.jpg`。AI 终审只 Read 这 1 张拼图。

### 4. 本轮新增命门坑备忘
- `texture` 新字段必须先登记 `materials.py` 键白名单并写入 `tnorm`，否则整个材质被返回 `None` 丢弃并回退 `__default__` 灰模（已登记 `gold_hi`/`gold_mid`/`gold_deep` 并透传给 `render_gilt_bronze`）。
- 高饱和像素（HSV S>0.65）**不随曝光降低而减少**（S 是比值），禁止用加减曝光治高饱和；金属 `baseColorFactor` 不要叠橙金贴图（双重增饱和），宜用近白暖金因子 + 低饱和古铜金贴图。
- 参数化部件必须统一使用局部偏移基准（严禁把相对偏移量再减一次参考绝对坐标）；自校准补偿权重只作用在小腿/脚踝段以保护大腿解剖曲线。
- `audit_visual.mjs` 通过 `path.relative(root, manifestPath)` 拼 URL，manifest 必须在 FF 仓库根目录内（`asset_reel.py` 已自动放在 `pipeline/reels/<id>/` 工作区再复制成品出去）。

---

## 原生去外物导出、PBR 材质扩充与器型模板库（0.16.0+native.2 新增）

> 目标：建模、四格式导出（GLB/FBX/OBJ/STL）、材质贴图全程纯 Python 原生完成，不再依赖 Blender 转格式或补 UV。

### 1. 新增 3 种原生 PBR 三贴图材质（可直接挂 `texture.kind`，过 `preflight_glb`）
- `fine_gold`：足金抛光（warm gold，微亮度起伏，适合金盏/金币/金饰；ORM 金属度≈0.98）；
- `fine_silver`：足银/雪花银（微磨砂颗粒，金属度≈0.97，适合银壶银器）；
- `gem_crystal`：翡翠/玉石蛋面等（读材质 `color` 生成内部色根色带，表面平滑高光，normal_strength 建议 0.03）。
  - 注意：目前为**不透明 PBR**，无透射折射/色散——做蛋面玉石很好，做大刻面透明宝石会显塑料感，过不了审美准入。
- 材质 `color` 建议填浅暖白（如 `#F7F5EE`）避免贴图乘色发暗；回转体器型映射用 `cyl_full`（连续贴图）或 `cylindrical`（顶底自动平面 UV）。

### 2. 原生二进制 FBX 与带贴图 OBJ 导出（无需 Blender）
- **只产 Binary FBX（二进制 FBX 7.4）**：Blender 官方导入器不支持 ASCII FBX（会报 `ASCII FBX files are not supported`），且 FBX 场景根 Null Model 必须连接 `C: "OO", root_model_id, 0`，`Normals` 用 `ByPolygonVertex + Direct` 时数组长度必须严格等于面角数×3。K1 的 `write_fbx` 已按规范全部处理，并经 Blender 盲测导入验证面数一致、贴图方向正立。
- API：
  ```python
  from k1cad.exporters.fbx import write_fbx          # Binary FBX + 同目录 PBR PNG 落盘
  write_fbx("out/x.fbx", [(name, mesh)], material_defs=mats, name=name, smooth_angle=42.0)
  from k1cad.exporters.mesh import write_obj         # 传 material_defs 时自动写 vt UV + .mtl + map_Kd/normal/ORM 贴图 PNG
  write_obj("out/x.obj", mesh, name=name, material_defs=mats, smooth_angle=42.0)
  ```
- CLI/批量构建分发：`--formats` 显式传 `fbx` 即同时产出 `<name>.fbx` 和贴图 PNG（默认仍为 `stl,obj,glb`，不拖慢老流程）。
- UV 方向契约：K1 贴图 PNG 第 0 行对应瓶底，GLB `flipY=false` 直接用 `v_gltf`；OBJ 与 FBX 标准 `v=1` 采图像第 0 行（顶部），故导出器内部统一写 `1.0 - v_gltf`，瓶底火石红/圈足纹在底部不颠倒。

### 3. 比例驱动器型模板库 `k1cad.templates_vessels`（普通模型友好）
- 弱模型不必手写 20+ 剖面 `[r,z]` 坐标，直接调：
  ```python
  from k1cad.templates import build_vessel, list_vessel_templates   # 亦可用 k1cad.templates_vessels
  spec = build_vessel("qinghua_yuhuchun", {"height_mm": 290, "glaze": "celadon_jade"}, out_name="my_yuhuchun")
  ```
- 内置 3 个模板（越界参数自动钳制、保证 `mouth/neck` 比例不自交、内置水密内外壁与唇口）：
  - `qinghua_yuhuchun`：玉壶春瓶（低垂梨形腹在 0.265H 处最鼓、0.60H~0.85H 修长束腰细颈、顶端小巧撇口 `mouth_r/neck_r≈1.67` 绝不漏斗口）。参数：`height_mm`(220..340)、`belly_ratio`、`neck_ratio`、`mouth_ratio`、`foot_ratio`、`wall_mm`、`glaze`（`"qinghua"` 青花 | `"celadon_jade"` 龙泉粉青釉）。
  - `qinghua_meiping`：梅瓶（丰肩 0.80H、收胫、短颈小唇口）。参数：`height_mm`、`shoulder_ratio`、`mouth_ratio`、`foot_ratio`、`wall_mm`。
  - `tang_gold_cup`：唐风撇口金盏（`fine_gold` 足金三贴图）。参数：`rim_radius_mm`、`height_mm`、`foot_ratio`。
- 落地后贴地：对根 `mesh` 做 `lo,_=mesh.bounds(); mesh.transform(geom.mat_translate(0,0,0.3-lo[2])); mesh.compact()`，再验 `is_watertight()` 与 `preflight_glb`（比 `preflight_doc` 不易被未位移 transform 母件误报穿地）。

## 高审美重器模板与真釉/鎏金材质扩充（博古产线升级，纯标准库）

> 原则：力工与普通模型**只做语义选择（选模板 + 选 finish + 调 3~6 个语义比例）**，严禁为古器物手搓几十个 `[r,z]` 坐标（否则极易出现细筷子腿、细铁丝耳、漏斗口和迷彩斑块）。

### 1. 新增 3 种原生 PBR 材质（已过 `materials.py` 白名单与 `preflight` 解析，不丢材质）
- `celadon_glaze`：龙泉粉青/梅子青厚釉（乳浊玉润色阶 + 厚釉聚釉深浅 + 若隐若现极淡茶褐开片，釉面高光玻璃质 roughness≈0.14）。釉色主调传 `color2`（如粉青 `#A4C7B2`），材质 `color` 用近白 `#F6F7F2` 防叠色发暗。`qinghua_yuhuchun` 的 `glaze="celadon_jade"` 已升级为该真釉材质（不再用 `gem_crystal` 玉石冒充）。
- `ge_crackle`：哥窑金丝铁线开片（温润米灰釉底 `#E2DDCC` + 铁褐大开片 + 区域分布黄褐金丝细开片，非均匀机械网格）。釉色可选 `color2` 覆盖。
- `gilt_patina`：温润水银古鎏金包浆（低对比宽渐变暗金与暖铜褐氧化、抑制大块黑褐补丁与绿斑「迷彩感」，OR M 金属度与粗糙度连续过渡）。`gilt_bronze` 旧材质保留兼容，追求器物沉稳审美优先用 `gilt_patina`。

### 2. 官方比例门禁古器物模板（现有 7 个，`build_vessel` / `list_vessel_templates` 统一调用）
Python 调用：`spec = build_vessel("li_censer", {"height_mm": 195, "finish": "gilt_patina"}, out_name="my_censer")`
| 模板名 | 器型特征与内置审美门禁 | 主要语义参数（越界自动钳制） | 默认 finish |
|---|---|---|---|
| `li_censer` | 宋式鬲式三乳足双耳炉：平折沿方唇口（非漏斗）、下段垂鼓腹带一体弦纹、三矮胖乳足（足露出比钳制 ≤0.28H，乳足半径/腹径固定饱满）、两宽厚立耳左右对称，足端精确落地 z=0.3 | `height_mm`(140..260)、`belly_ratio`、`leg_ratio`、`ear_ratio`、`fold_ratio`、`wall_mm`、`finish` | `gilt_patina` |
| `tripod_ding` | 商周圆腹青铜鼎/三足鼎式炉：深圆腹、粗壮微收柱足（足径/腹径门禁 ≥0.15，杜绝细腿）、厚立耳、口下弦纹，足端落地 z=0.3 | `height_mm`(150..280)、`belly_ratio`、`leg_ratio`、`ear_ratio`、`leg_thick_ratio`、`finish` | `gilt_patina` |
| `gui_censer` | 簋式双耳带珥圈足炉：撇口鼓腹、高窄腰圈足外撇足缘、S 形双耳带饱满下垂珥，圈足底 z=0.3 | `height_mm`(160..290)、`belly_ratio`、`mouth_ratio`、`foot_ratio`、`ear_ratio`、`finish` | `celadon` |
| `zun_gu` | 青铜花觚：大喇叭口、光素细腰一道鼓节（口半径/腰半径 ≥2.4 门禁）、高撇圈足，底 z=0.3 | `height_mm`(190..320)、`mouth_ratio`、`waist_ratio`、`foot_ratio`、`finish` | `gilt_patina` |
| `dan_ping` | 宋式胆式瓶：极低垂胆腹（峰在 0.275H）一体渐收修长锥颈、小唇口（口/腹比钳制 0.30..0.42），底 z=0.3 | `height_mm`(220..340)、`belly_ratio`、`mouth_ratio`、`foot_ratio`、`finish` | `celadon` |
| `xiang_lian` | 宋式三足香奁盖炉：圆鼓盒身、子母口隆盖一体宝珠钮、外撇三蹄短足（足高钳制 0.14~0.20H）精确落地 z=0.3，盖身扣合不悬空 | `height_mm`(110..160)、`belly_ratio`、`leg_ratio`、`wall_mm`、`finish` | `gilt_patina` |
| `guaner_ping` | 南宋官窑贯耳瓶：饱满圆弧鼓腹（下腹凸弧非尖锥）、肩/颈双弦纹、颈侧高挺竖管贯耳（管口朝上开口、整段埋根贴颈不悬空不穿内腔） | `height_mm`(210..290)、`belly_ratio`、`mouth_ratio`、`foot_ratio`、`ear_ratio`、`wall_mm`、`finish` | `ge_ware` |

- 统一 `finish` 取值：`"gilt_patina"`（水银古鎏金）| `"celadon"`（龙泉粉青）| `"ge_ware"`（哥窑金丝铁线）| `"qinghua"`（手绘青花）。
- 力工车间零积分机检直调模板（无需自写草稿 `.py`）：在 `D:\projects\k1_modeling_drafts` 下运行
  `python check_model.py --template li_censer --params "{\"finish\":\"celadon\"}" --name <草稿名>`
  即自动用 K1 官方模板生成 `agentcad/1` spec 并跑 strict 校验、preflight、水密、PBR/AO 烘焙和真实预览图机检。


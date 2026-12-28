---
name: k1cad
description: 用 K1CAD 的声明式 JSON 生成多边形 3D 网格、有限子集的 STEP、电气原理图/网表/BOM 与二维 DXF R12/SVG，并通过 CLI 或 MCP 做严格字段校验和结构化诊断。适用于参数模板批处理、无 GUI 自动化零件草模、图纸/网表辅助生成。制造级精确 B-rep、完整 GB/ISO 标注、任意第三方 STEP 读取、电路 ERC 或无人审核生产交付不属于其已验证能力。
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

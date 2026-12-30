# K1CAD

**给 AI 智能体与批量流程使用的声明式工程文件工具。** JSON 文档输入，输出结构化诊断和常规工程文件；不做 GUI 自动化，也不靠截图点坐标。

> **状态说明：** 本补丁将软件标识统一为 `k1cad`，补丁内版本记为 **未发布的 `0.13.0` 开发版本**，此时 `k1cad` 尚未发布到 PyPI。文档里的 `schema` 仍保留 `agentcad/1`，避免已有 JSON 文档全部失效。
>
> K1CAD **不是** SolidWorks、EPLAN 或 AutoCAD 的直接替代品。它的优势是轻量无界面运行、声明式文档、结构化错误码和参数表批处理。制造或电气交付仍需行业规则、外部几何内核检查和人工签发。

## 三个领域

| 领域 | 主要对象 | 产物与边界 |
|---|---|---|
| `solid` | `box`、`cylinder`、`extrude`、`revolve`、`transform`、`union`、`boolean`、`round`（倒角）、`sphere`、`torus`、`prism`、`cone`、`pattern` | 默认输出 STL/OBJ，也可输出 STEP。属于多边形网格体系，不是通用 NURBS 内核。 |
| `ecad` | `device`、`terminal`、`wire`、`note`，以及 `sheet` 分页字段 | 输出 SVG 原理图、`netlist.json`、`bom.csv`、`connections.csv`。由引脚连接推导网络，但不替代元器件库和完整 ERC。 |
| `draft` | 线、多段线、圆、圆弧、文字、多种 `dim`、`leader`、`spline`、`hatch`、`blocks`/`insert`、`frame`、`pattern` | 输出 DXF R12、SVG 预览与 `bounds.json`。标注是线和文字，不是原生 `DIMENSION` 实体。 |

公共操作包括三视图 `views`、CSV＋模板的 `batch`（可用 `--jobs` 并行）、网格指标 `inspect`、DXF 导入、受限子集的 STEP 读取，以及 stdio MCP 服务。

## 安装与运行

要求 **Python 3.11 或更高**。运行代码只依赖 Python 标准库。

```bash
git clone https://github.com/SXQ0607/agentcad-K1.git k1cad
cd k1cad
python -m pip install -e .
k1cad --version
```

这里显式指定了克隆目录名 `k1cad`，不依赖 GitHub 仓库显示名。包的分发名、Python 导入包名和命令行命令现在都是 **`k1cad`**，不会再覆盖另一个同名竞品 `agentcad` 的文件。

在维护者正式发布到 PyPI 之前，**不要执行 `pip install k1cad`**。不安装也可运行：

```bash
python -m k1cad.cli --version
```

### 安装 AI Skill

wheel 内已包含 `k1cad/skill/SKILL.md`，可以安装到指定 skills 根目录：

```bash
k1cad skill --dir ./skills
# 生成 ./skills/k1cad/SKILL.md；覆盖不同内容需显式加 --force
```

## 快速开始

```bash
k1cad describe
k1cad schema
k1cad validate examples/bracket.solid.json --strict
k1cad build examples/bracket.solid.json -o out/bracket --strict
k1cad build examples/boolean.solid.json -o out/cut --formats stl,obj,step
k1cad step examples/bracket.solid.json -o out/step
k1cad build examples/control-panel.ecad.json -o out/panel
k1cad build examples/plate.draft.json -o out/plate
```

常规命令输出一个 JSON 对象：退出码 `0` 表示无错误，`1` 表示有诊断错误或操作失败，`2` 表示用法错误。`--help` 和 `--version` 保留 argparse 的标准文本输出。未预料的内部异常也会由 `main()` 转成 `CLI.INTERNAL` JSON。

## 尺寸意图检查

实体文档可以在 objects 旁边写明它期望的尺寸：

    "spec": {"bbox": [100, 60, 10], "bbox_tol": 0.1,
             "volume": 60000, "volume_tol": 1, "min_thickness": 2}

`k1cad build` 照常写出文件，然后实测比对：包围盒、体积、等效壁厚 2V/S，数值按文档自己的单位读。不符属于设计失败而不是构建失败——报告仍列出已写出的文件，但把 `ok` 与 `delivery_ready` 置为 false，并给出 `SPEC.BBOX_MISMATCH`、`SPEC.VOLUME_MISMATCH`、`SPEC.THIN_WALL` 之一。只检查第一个实体。细节在 `docs/SPEC.md`；它的诚实边界是：证明零件与你写下的数字一致，不证明这些数字是对的。

## `ok` 与 `delivery_ready` 的区别

基于 `Report` 的结果同时给出两个布尔值：

- **`ok`**：没有 `errors`。它**不代表尺寸符合用户意图**。
- **`delivery_ready`**：既无 `errors` 也无 `warnings`。这是给自动化流程的保守门禁，仍不能替代设计意图验收和外部 CAD 内核检查。

默认非严格模式下，`raduis_top` 之类拼错字段会产生 `OBJ.FIELD_UNKNOWN` 警告：此时 `ok` 可能仍为 true，但 `delivery_ready` 为 false。加上 `--strict`，或使用 `Document(raw, strict=True)`，所有未知对象字段都会直接报错。

即使 `delivery_ready` 为 true，交付生产前仍须核对外形尺寸、孔位、工艺条件和客户软件能否打开。

## `describe`、JSON Schema 与严格模式

- `k1cad describe` 与运行时校验共用 `SPECS`，同时返回 `product: "k1cad"`、单位、错误码和完整 CLI 列表。
- `k1cad schema` 输出 JSON Schema 2020-12，外层 `schema` 为 `agentcad/1`，schema 本体在 `json_schema` 字段。
- schema 按 `kind` 分支，因此 `kind: solid` 的文档不能混放只属于二维的对象。
- 单位枚举直接来自运行时的 `FACTORS`，支持 `ft`、`um`、`mil` 等实际可用单位。
- `k1cad schema --strict` 与 `--strict` 校验会拒绝未声明字段。
- 单位只做换算，内部统一毫米，不做量纲类型跟踪。

CI 的 `contracts` 任务会安装独立的 `jsonschema` 包，对全部官方示例分别跑非严格与严格 schema 验证，并检查跨领域文档确实被拒绝。

## MCP 接入（stdio）

服务使用换行分隔的 JSON-RPC over stdio，声明支持协议版本 `2025-06-18`（不会盲目回显客户端发来的任意版本号）。

```json
{
  "mcpServers": {
    "k1cad": {
      "command": "k1cad",
      "args": ["mcp"]
    }
  }
}
```

如果只装在某虚拟环境中，使用该环境的 Python，并把参数改为 `["-m", "k1cad.cli", "mcp"]`。

### 11 个工具，与 11 个文档/建模 CLI 任务一一对应

| CLI 任务 | MCP 工具 |
|---|---|
| `describe` | `k1cad_describe` |
| `schema` | `k1cad_schema` |
| `validate` | `k1cad_validate` |
| `build` | `k1cad_build` |
| `info` | `k1cad_info` |
| `views` | `k1cad_views` |
| `batch` | `k1cad_batch` |
| `inspect` | `k1cad_inspect` |
| `import-dxf` | `k1cad_import_dxf` |
| `import-step` | `k1cad_import_step` |
| `step` | `k1cad_step` |

测试直接从 CLI parser 读取任务集合，与 `CLI_TO_MCP` 和 MCP 工具表做精确相等断言。`mcp` 是传输协议本身，`skill` 是本地打包辅助命令，二者不属于建模任务，因此不映射成 MCP 工具。

带文档的工具支持内联 `document` 或文件 `path`。`k1cad_batch` 接收 `template`、`table` 文件路径以及可选 `out_dir`、`limit`、`jobs`。`k1cad_step` 等工具的 `out_dir` 都是可选的，缺省时会使用安全目录名。非法 JSON-RPC 参数结构会返回 JSON-RPC 错误，不会中断 stdio 会话。

> 文件型 MCP 工具会读写运行服务器这台电脑的文件。应在受控工作目录中运行；若开放给不可信多租户，必须另加沙箱、路径白名单、资源配额和超时，不能只靠 JSON 校验。

## 批处理、导入与检查

零件之间的干涉改用三角相交判定，而不是包围盒：塞在间隙孔里的销不再被报成碰撞；超出配对预算时退回包围盒结论，并标明 `"method": "mixed"`。`tools/audit.py` 度量项目自身的薄弱处（坏输入是否崩溃、契约是否漂移、网格是否闭合），`docs/AUDIT.md` 记录已修与未修。

```bash
k1cad batch examples/batch/block.tpl.json examples/batch/sizes.csv -o out/batch --jobs 2
k1cad views examples/bracket.solid.json -o out/views
k1cad inspect examples/bracket.solid.json -o out/inspect
k1cad import-dxf old.dxf -o old.draft.json --build
k1cad import-step model.step --mesh out/model.stl
```

模板占位符如 `{{length}}` 直接做文本替换；数字占位符不要加引号。CSV 的 `name` 列决定变体名，写盘目录使用安全文件名；`--jobs 0` 表示使用所有 CPU 核心进程并行。

`inspect` 给的是**近似网格指标**：`2V/S` 只是等效厚度，不是局部真实壁厚；最小三角形边长也不等于制造最小特征尺寸；干涉检查采用包围盒。不能仅凭这份报告认定零件可打印或可机加工。

## 交付前必须知道的边界

- **没有通用精确 B-rep 内核。** 普通 `union` 只是网格合并，重叠壳体仍在；`boolean` 用 BSP 树做网格布尔，结果仍是多面体分面。
- **STEP 只支持子集。** `k1cad step` 对圆柱/圆锥及其纯平移输出解析曲面；非默认 `scale` 会回退到分面路径，不再输出未缩放的错误解析尺寸。布尔结果、拉伸等仍走平面分面。`build --formats ...step` 也走标准分面构建路径。`import-step` 首先面向文档内声明的子集，不是通用 STEP 读取器；不支持 IGES、Parasolid、NURBS。
- **外部 CAD 内核验收尚未纳入 CI。** 结构自检和自身往返不等于 SolidWorks、FreeCAD 或 OpenCascade 一定接受。商业发布前应补 OpenCascade `BRepCheck_Analyzer`、FreeCAD/客户实际 CAD 的导入测试，并用外部工具生成的 STEP 测试导入器。
- **DXF 是 R12 ASCII。** 标注导出为线和文字，不是原生 `DIMENSION`；`insert` 会展开成普通几何，不是原生 `BLOCK/INSERT`。非 ASCII 文字在 DXF 中会被替换为 `?`，现在会明确产生 `DRAFT.NON_ASCII_TEXT` 警告并使 `delivery_ready=false`；SVG 保留 Unicode。`import-dxf` 对不支持的实体给出警告。
- **电气校验侧重连接一致性。** 网表、BOM、图纸来自同一数据源，彼此不会矛盾；但 `part`/`pins` 不核对厂家数据手册，也没有完整标准符号库、ERC、载流/保护配合规则。

## 测试与 CI

运行纯标准库单元测试：

```bash
python -m unittest discover -s tests -v
```

要完整运行独立 JSON Schema 测试：

```bash
python -m pip install "jsonschema==4.26.0"
python -m unittest discover -s tests -v
```

GitHub Actions 固定在 `ubuntu-24.04`，测试 Python 3.11、3.12、3.13，并额外检查包内无第三方运行依赖、跑独立 schema 合约、检查 wheel 命名空间与 Skill 文件，再安装到全新虚拟环境并在源码目录之外运行命令。

## 许可与迁移

MIT，见 [LICENSE](LICENSE)。从旧 `agentcad` 包/命令和 `0.12.x` 升级时，请先阅读 [MIGRATION-0.13.md](MIGRATION-0.13.md)。

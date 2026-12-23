# geo-research-skills

面向地理、遥感与学术科研工作流的个人 Agent Skills 集合（以 Codex 为主力环境，当前已上线英文多源文献检索、出版级地学科研制图与单机/跨机多阶段持续委派三项技能；其余科研全流程技能仍在本地实测与迭代中，后续陆续同步）。

## 技能总览

| 技能 | 目录 | 定位 | 当前状态 |
| --- | --- | --- | --- |
| **litsearch** | [litsearch](litsearch/) | 多源英文学术文献检索、旧库增量比对、补摘要、分级筛选与 Zotero 导出 | 核心常用（v1.1.0，35 项离线测试通过；离线增量与导出功能待实战优化） |
| **geo-scientific-figures** | [geo-scientific-figures](geo-scientific-figures/) | 地理、遥感与地学统计出版级 Python 静态制图（PNG / 按需纯矢量与混合 SVG） | 核心常用（2026-12-19 增量版，8 组回测通过；新增功能待实战优化） |
| **dot-staged-delegation** | [dot-staged-delegation](dot-staged-delegation/) | 单机/跨机多阶段持续委派与 dot 巡检接力（按难度推荐低、中、高档、启动引导、外发授权边界、有界自治探索、独立复核与断点恢复） | 试用中（v1.2.1，34 项离线测试通过，三档实际派发待验证） |

## 技能简介

### 1. [litsearch](litsearch/) — 多源英文学术文献检索与清单管理

> **litsearch v1.1.0 · 核心常用**  
> 运行在本机的零第三方依赖 Python 文献检索与清单管理工具，适用于英文文献综述检索、代表性论文追踪、旧库增量补检、开放获取（OA）核查及 Zotero 导出。

- **多源聚合与去重**：内置 OpenAlex、Crossref、DOAJ、CORE、arXiv、USGS、NASA NTRS、Unpaywall 等免费源，并可选接入 Google Scholar（SerpApi / SearchApi，额度充足时对核心检索式启用）与 OpenCitations；按规范化 DOI 与题名合并去重，并如实输出各数据源状态与覆盖缺口，不假装完整。
- **结构化检索与证据分级**：支持将中文问题拆分为多组英文概念块检索、依据首轮题名与摘要补检合并，按固定标准生成**全量清单 + AI 基于摘要具体内容筛选的高价值清单 + 反向漏检提醒**。
- **离线清单维护与导出（v1.1.0 新增）**：支持新旧库逐条增量比对、按 DOI 离线补全摘要，以及导出兼容 Zotero 的 RIS / BibTeX 文件；处理已有清单无需重复联网检索，并与文献精读环节保持清晰边界。
- **验证边界**：核心多源检索、去重与相关性分级已在真实课题中稳定使用；v1.1.0 新增的离线比对、补摘要与 Zotero 导出已通过 35 项离线单元测试与历史快照回测，有待在后续真实综述检索中继续验证召回与 Zotero 导入细节。
- **详细说明与测试**：见 [litsearch/SKILL.md](litsearch/SKILL.md)、[离线工作流](litsearch/references/workflow.md)、[配置指南](litsearch/INSTALL.md)，以及 `tests/` 下的 [test_merge.py](litsearch/tests/test_merge.py) 与 [test_workflow.py](litsearch/tests/test_workflow.py)。

### 2. [geo-scientific-figures](geo-scientific-figures/) — 地理与遥感科研制图

> **geo-scientific-figures 2026-12-19 增量版 · 核心常用**  
> 面向地理、遥感与地球科学研究的 Python / Matplotlib 出版级静态制图技能，覆盖专题地图、遥感影像可视化、地学统计比较、精度验证与多面板组合图（不用于临时探索草图或交互式仪表盘）。

- **多场景 1:1 物理尺寸预设**：内置 `journal-en`（英文期刊单/1.5/双栏）、`thesis-cn`（中文毕设与大创 Word 版心、中英混排字体回退）、`slides`（组会/答辩 PPT）及 `custom`，论文图锁成品宽度、按真实投影纵横比反推高度，避免多余白边。
- **地理、遥感与统计双轨规范**：自带工具脚本 [geo_fig_kit.py](geo-scientific-figures/scripts/geo_fig_kit.py)，提供环境体检（`doctor`）与空间数据探测（`inspect`，支持 GeoTIFF / NetCDF / Shapefile / GPKG）；覆盖中国审图合规底图红线、NoData 分级显示、感知均匀科学色表（禁用 `jet`/`rainbow`）、默认平头色条＋截尾端 `≤`/`≥` 标注、多时相 RGB 固定上下限、精度验证 1:1 密度图（共用分箱与指标框）、非对称误差带、配对差值/残差诊断，以及分段设色的分级断点敏感性检查。
- **日常 PNG + 按需矢量/混合 SVG**：日常输出高分辨率 PNG，论文或幻灯片需要矢量交付时按图层特性选择纯矢量 SVG 或混合 SVG（影像与密集点保持栅格，边界、坐标轴、图例与文字保持可编辑矢量），并支持 SVG 结构校验。
- **图外图注、套图一致性与可复现脚本**：明确区分图内精简读数与图外图注（Caption），规范顶部面板编号基线与多图风格统一；每次出图均在同目录保存顶部集中中文参数区的独立 `.py` 重跑脚本，成图后结合缩略图预览与源数据抽查完成 Visual QA 验收。
- **验证边界**：核心制图与随图脚本已在真实课题中高频验证；2026-12-17 至 12-19 的三轮增量功能已完成 8 组本地回测，有待在后续真实论文与答辩出图中继续核对跨设备字体、分级敏感性与最终排版。
- **详细说明**：见 [geo-scientific-figures/SKILL.md](geo-scientific-figures/SKILL.md)，以及 `references/` 下 [制图核心](geo-scientific-figures/references/cartography-core.md)、[遥感影像](geo-scientific-figures/references/remote-sensing.md)、[地学统计](geo-scientific-figures/references/geo-statistics.md)、[样式与导出](geo-scientific-figures/references/style-and-export.md) 与 [复合排版与验收](geo-scientific-figures/references/composite-and-qa.md)。

### 3. [dot-staged-delegation](dot-staged-delegation/) — 多阶段持续委派与巡检接力

> **dot-staged-delegation v1.2.1 · 试用中**  
> 把多阶段任务交给执行 Agent 分批完成，由 dot 定时检查进度并接力。适合无人值守的首批可用一段启动指令。需要人工操作或向外部服务提交数据时，计划会标明接手阶段和数据范围。任务中断后，可先核对已验收成果与断点，再决定如何继续。自动接力依赖客户端的排程、新建对话和权限能力。

面向单机或跨设备长任务（科研探索、数据工程、批处理、软件优化等）的无人值守多阶段委派编排技能；普通科研讨论、即时编码或一般文件整理无需启用。

> [!TIP]
> **今晚没任务，也可以安心睡觉**
>
> 我做这个工具，原本是想把白天已经想清楚的工作交给电脑，睡醒就能接着往下做。后来我发现，有时一看额度还剩不少，就开始琢磨“今晚还能派点什么？”第二天多了几份有意思的分析，每份都得读、得判断，反倒容易忘了昨天的研究思路走到了哪儿。
>
> 睡前不妨问问自己，**如果看不到剩余额度，我还会想做这件事吗？**
>
> 真有个问题让你好奇，就放心去探索。要是想了一圈也没什么需要交出去的，今晚就让额度闲着吧。明早能顺着自己的思路继续做研究，也很好。

- **按需委派（v1.2.1）**。选题时可以建议本轮不派。确认页简述成果能推进哪一步、还需要你判断什么。交接时先看结果的影响、建议的下一步和可以晚点读的材料。暂缓的问题留在已有记录里，明确想做的探索仍可照常安排。
- **按阶段推荐推理档位（v1.2.0）**。规划助手根据现有流程、验收标准和关键判断给出建议，并在确认页说明理由。例如，按固定标准批量复跑脚本推荐低档（`low`），首次编写处理程序推荐中档（`normal`），自主探索和判断关键结论推荐高档（`high`）。数据量和耗时不单独决定档位。独立复核和会诊使用高档。
- **预览与调整**。规划助手填写每个阶段的 `difficulty`，用 `python -B scripts/delegate.py recommend <计划目录>` 只读预览。用户可指定执行档位，确认计划后 `plan` 将 `auto` 固定为选定档位。旧计划的 `normal` 仍为中档。跨机使用三档计划时，请先核对两端版本和可用模型。详见[推荐规则](dot-staged-delegation/references/planning.md#按难度推荐档位)。
- **自然对话进入与启动引导（v1.1.0 新增）**：根据当前步骤自动进入盘点、规划、执行、验收或续跑流程；正式派发前先展示简短确认页。`plan` 在计划目录生成包外 `launch.txt`（双端模式附最终 ZIP 的 SHA-256）：首批适合无人执行时优先只发给 dot；首批需在场、涉及外发、权限未知或指定 `--manual` 时生成两段启动文本。初始化默认宽限 10 分钟，首次领取前禁止重复派发，超时在下一次有效检查告警。
- **无人值守规划与外发授权边界（v1.1.0 新增）**：逐阶段声明 `access` 与 `attended`（区分本地、公开查询、外发与未知），提前安排需在场工作并提示后续接手阶段，沿用独立分支机制仅推进依赖已满足的工作。外发通过 `disclosure` 列明接收域名、字段、数量上限、单位、用途与截止时间；需在场或外发时，执行者核实实际授权后执行 `claim --access-checked`。脚本仅检查声明与期限，不能替代用户授权、系统审批或逐请求额度核查；被拒后停止相关操作并保留断点。
- **单双端交接、环境适配与中断恢复（v1.1.0 新增）**：单机直跑免压缩，双端通过带格式版本与 SHA-256 校验的 `WORKSPACE_PROFILE.zip`、`TASK_PACKAGE.zip`、`HANDOVER.zip` 交接，管理档案统一隔离于 `delegation/runs/<run_id>/`。通用包只提供格式示例（含 [capabilities.example.json](dot-staged-delegation/assets/templates/capabilities.example.json)），用户偏好与各机器、工作区能力记录均保存在用户目录；旧计划缺少访问字段时按未知处理，历史测试结果不能授予后续权限。新增只读 `continuation` 子命令，核对已验收文件哈希，列出待做阶段、阻塞原因、未验收输出与旧路径冲突，可转白天直接收尾或按新编号继续委派（不自动重跑、续期或解锁）。
- **零第三方依赖的状态机 CLI 与机械化 dot 调度**：配套仅需 Python 3.9+ 标准库的 [scripts/delegate.py](dot-staged-delegation/scripts/delegate.py)（含 `continuation`、`profile`、`unpack`、`draft`、`recommend`、`plan`、`init`、`status`、`publish`、`claim`、`beat`、`verify`、`issue`、`recover`、`extend`、`handover`、`deliver`、`run` 等子命令），以独占执行锁防重复写入，输出原子更新的 `STATUS.json`、`PROGRESS.md`（≤80 行）与 `heartbeat.log`；**执行端独立脚本写状态，dot 只读并严格执行六种动作**（`wait` / `dispatch_next` / `resume` / `escalate` / `pause_human` / `finish`）。
- **B/C 分级自治、三类验收与负结果保护**：默认串行、**B 平衡型**（工程自修 + 预授权备选），按需对指定阶段开放 **C 探索型**（在基线、预算与核心约束内通过 `extend` 动态追加可选试验）；验收显式区分完整性与正确性、质量与合理性、不可突破约束，高影响修订强制写入 `decisions/` 五要素留痕，支持关键阶段另开新对话做只读独立复核，并把执行完成、验收通过、结果方向（支持如实交付 `negative_result`）与是否达成预期目标分开记录。
- **通知、时间红线与跳检解耦（沿用 v1.0.1）**：支持带明确时区的 `heavy_stop` / `stop` / `close` 截止控制与断线容错；建排程前先确认完成与异常邮件通知，运行中追加通知尽量独立处理不惊动原排程，并将**调度端跳检/触发冲突、执行端确认失联、阶段执行故障**三层解耦（跳检不计离线，不消耗重试预算）。
- **验证边界**。v1.2.1 已通过结构检查和 34 项离线回归测试。选题建议由规划助手给出，实际使用效果待验证。脚本记录计划档位，实际模型由客户端选择。三档真实派发、额度节省和跨对话外发审批仍待实测。
- **详细说明与测试**：见 [dot-staged-delegation/SKILL.md](dot-staged-delegation/SKILL.md)、`references/` 下 [规划与授权](dot-staged-delegation/references/planning.md)、[执行与调度](dot-staged-delegation/references/execution.md)、[验收与探索](dot-staged-delegation/references/validation.md)、[工作区与文件交接](dot-staged-delegation/references/transfer.md)，以及根目录离线黑盒测试脚本 [check_dot_delegation.py](check_dot_delegation.py)。

## 快速安装与自检

### 安装 `litsearch`

把下面这句话发给 Codex：

> 请从 https://github.com/yanbinni/geo-research-skills 的 `litsearch` 子目录安装技能。安装后请在技能目录运行 `python -B litsearch.py doctor --offline` 检查版本（v1.1.0）与本机配置，并按 INSTALL.md 引导我仅配置所需的数据源。

具体字段、申请入口和验证命令见 [litsearch 配置指南](litsearch/INSTALL.md)。如需运行离线单元测试（35 项，仅需 Python 3 标准库），在 `litsearch/` 目录执行：

```bash
python -B -m unittest discover -s tests -v
```

### 安装 `geo-scientific-figures`

把下面这句话发给 Codex：

> 请从 https://github.com/yanbinni/geo-research-skills 的 `geo-scientific-figures` 子目录安装技能。安装后请在技能目录运行 `python scripts/geo_fig_kit.py doctor` 检查本机 Python 地理依赖与中英文字体。

### 安装 `dot-staged-delegation`

把下面这句话发给 Codex：

> 请从 https://github.com/yanbinni/geo-research-skills 的 `dot-staged-delegation` 子目录安装技能。安装后请在技能目录运行 `python -B scripts/delegate.py --version`（预期输出 `dot-staged-delegation 1.2.1`）和 `python -B scripts/delegate.py --help` 确认版本与 Python 3.9+ 标准库 CLI 可用，且保留本机已有的个人设置。

如需在本地克隆整个仓库后运行全量离线黑盒回归测试（34 项，仅需 Python 3.9+ 标准库，所有产物自动留在临时目录），在仓库根目录执行：

```bash
python -B check_dot_delegation.py
```

## 演进说明、致谢与许可

- **技能演进**：本仓库当前上线 `litsearch`、`geo-scientific-figures` 与 `dot-staged-delegation` 三项技能：
  - `litsearch`：
    - `v1.0.1`（2026-12-10）：确立多源聚合、DOI 感知去重、离线回归测试及 Google Scholar 必检规则（2026-12-16）。
    - `v1.1.0`（2026-12-21 同步）：新增旧库增量比对、按 DOI 离线补摘要、Zotero 兼容的 RIS / BibTeX 导出、[离线工作流](litsearch/references/workflow.md) 与 35 项离线单元测试，并调整与精读环节的衔接边界。
  - `geo-scientific-figures`（2026-12-19 增量同步）：在核心地图、遥感与随图脚本基础上，同步了统计选图与残差/配对诊断、多时相 RGB 固定拉伸、按需纯矢量/混合 SVG 导出与结构校验、图外图注与编号基线规范、分级断点敏感性及缩略图/源数据抽查。
  - `dot-staged-delegation`：
    - `v1.0.1`（2026-12-20）：首发单双端统一流程、状态机 CLI、B/C 分级自治、通知确认及调度跳检/失联/执行故障三层解耦。
    - `v1.1.0`（2026-12-21）：新增包外 `launch.txt` 与首轮去重宽限、逐阶段 `access`/`attended` 无人值守规划、`disclosure` 外发声明与 `claim --access-checked` 授权边界、本机能力记录外置（`capabilities.example.json`）以及只读 `continuation` 中断恢复。
    - `v1.2.1`（2026-12-23）调整选题提示、确认页和交接摘要，允许建议本轮不派。调度逻辑与计划格式保持不变。
    - `v1.2.0`（2026-12-23）新增按阶段推荐低、中、高三档、`recommend` 只读预览和计划档位记录，保留用户指定档位。
  - 其余覆盖科研思考、文献选读、地理数据核验与学术写作的技能目前在本地实测优化中，成熟后陆续同步。
- **历史版本致谢**：本仓库早期曾包含一个基于 [ChenLiu-1996/figures4papers](https://github.com/ChenLiu-1996/figures4papers) 改写的科研制图技能备份（原 `scientific-figure-making`），特此向原作者致谢。现已针对地理与遥感领域全面独立重构为 [geo-scientific-figures](geo-scientific-figures/)，并已将旧版归档目录移除。
- **开源许可**：本仓库采用 [MIT License](LICENSE)。

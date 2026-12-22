# 原理图医生（Schematic Doctor）

> 基于嘉立创EDA CLI 的 AI 原理图 / DFM 审查与一键修复 Agent

**参赛话题：`#嘉立创EDA AI生态热身赛`**

> **核心亮点（v0.2 已实现）**：不止"体检"，更能"开药方"——
> Agent 自动定位根因，一键修复两类问题：① 规则与网表命名不一致（中风险 **1 → 0**）；② 封装焊盘悬空（高风险 **2 → 0**）。九条规则中高风险**全部清零**，全程可命令复现。见下方 [一键修复闭环](#一键修复闭环v02)。
>
> **规则 + 模型双引擎**：规则引擎保证不漏报、可复现，大模型（`tools/ai_report.py`，兼容 DeepSeek / 通义千问 / MiniMax）负责工程化解读与修复优先级排序。

## 参赛信息

- 赛事：嘉立创EDA AI驱动硬件开发工具生态热身赛
- 赛道：AI Agent 赛道
- 参赛者：emm-bench
- 当前状态：报名立项审核中，开发进行中

## 要解决什么问题

嵌入式硬件投板前的原理图 / PCB 自检主要靠人工，去耦缺失、复位与启动配置错误、USB-C CC 电阻漏接、晶振负载电容不匹配、封装与 BOM 错配等问题常常打样后才暴露，一次改板就是数天到两周。通用大模型看不懂 EDA 工程，只能聊天，无法落到具体页码、器件和网络。

本项目让 AI 通过嘉立创EDA CLI 真正读取工程、按硬件规则检查、定位到证据，并在用户确认后改回工程、复验 DRC 与网表。

## 计划的核心能力

> 以下为立项目标，开发进度见文末清单，随迭代更新。

1. 工程体检：读取 `.eprj3` 的原理图网表、BOM 与 PCB 数据，建立「器件—引脚—网络—封装」可追溯模型
2. 规则 + 模型双引擎：硬件规则库做确定性检查，大模型理解设计意图、补充上下文相关隐患并归并建议
3. 证据定位：每条问题定位到原理图页 / 器件位号 / 网络名 / PCB 坐标
4. 一键修复与复验：用户确认后写回工程，重新导出网表并复验 DRC，支持回滚
5. 多模型兼容：同一版本、同一组样例实测多家主流模型并记录结果

## 目录结构

```text
rules/       硬件检查规则库（v0 用 JSON，后续可扩展）
tools/       check.py    ：读网表/BOM/焊盘 → 跑规则 → 出体检报告 + 结构化 findings JSON
             fix.py      ：一键修复①（BOOT1 下拉，定位根因 → 修规则 + 加 R18 → 生成副本）
             fix_pads.py ：一键修复②（封装焊盘补引脚 U1.4 / U2.65 → 生成最终副本）
             ai_report.py：大模型增强报告（规则+模型双引擎，兼容多家，无 key 自动降级）
fixtures/    测试样例数据；*_fixed/ 为修复①副本，*_final/ 为修复②最终版
reports/     人工首检报告 + reports/auto/ 自动体检/大模型增强报告 + 修复前后对比报告
examples/    练习工程（555 呼吸灯板：原理图、PCB、Gerber）
docs/        立项说明、验收表、3 个测试案例、多模型实测记录
```

## 快速开始（v0 自动体检）

```bash
python tools/check.py fixtures/stm32coreboard rules/rules_v0.json
```

规则库共 9 条（v0.1.2）：封装焊盘号与符号引脚号不一致、单节点网络、未连接引脚、芯片电源脚接法、去耦电容数量、复位网络上拉与对地电容、BOOT0 下拉电阻、BOOT1 下拉电阻、电源路径串联二极管压降余量。
结果同时写到 `reports/auto/` 下的 Markdown 报告。

## 一键修复闭环（v0.2）

这是本项目区别于"用 AI 画块板"的核心能力：Agent 不只是报问题，而是**定位根因 → 动手修 → 复检验证**。

### 案例：R008 BOOT1 下拉电阻

**发现**：体检报 R008 中风险——BOOT1 网络缺下拉电阻。
**根因**：规则检查的网络名写成了 `BOOT1`，但真实网表里根本没有这个网络；BOOT1 引脚（U2.28 / J3.5）的网络名其实是 `PB2`。规则一直在检查一个空网络，结论碰巧对了，依据却是错的。
**修复**：`fix.py` 自动完成两件事——① 把规则网络名对齐为 `PB2`；② 在 PB2 网络新增下拉电阻 R18（10kΩ，1 脚接 PB2、2 脚接 GND）。原始文件不动，全部生成 `_fixed` 副本，可随时对比 / 回滚。

### 复现命令（三步）

```bash
# 1. 修复前体检：高 2 / 中 1 / 低 6 / 信息 1
python tools/check.py fixtures/stm32coreboard rules/rules_v0.json

# 2. 一键修复：修规则 + 加 R18，生成 _fixed 副本
python tools/fix.py fixtures/stm32coreboard rules/rules_v0.json

# 3. 修复后复检：高 2 / 中 0 / 低 6 / 信息 1（R008 通过）
python tools/check.py fixtures/stm32coreboard_fixed rules/rules_v0_fixed.json
```

### 前后对比

| 指标 | 修复前 | 修复后 |
|---|---|---|
| 元件数 | 58 | 59（+R18） |
| 高风险 | 2 | 2（U1/U2 焊盘问题，另案处理） |
| **中风险** | **1** | **0** |
| 低风险 | 6 | 6 |
| R008 | 发现 | **通过** |

详细根因与过程见 `reports/2026-12-21-BOOT1一键修复前后对比.md`。

### 案例：F1/F2 封装焊盘悬空（高风险）

第二轮修复 tackle 两个投板硬伤：U1（AMS1117）SOT-223 的 4 号散热 Tab、U2（STM32F103）LQFP-64 的中心 EP 焊盘悬空。根因同属 R001——封装焊盘号 ≠ 符号引脚号。

```bash
# 1. 修复前（在昨天成果上）：高 2 / 中 0
python tools/check.py fixtures/stm32coreboard_fixed rules/rules_v0_fixed.json

# 2. 补引脚：U1.4 接 3V3_REG、U2.65 接 GND，生成 _final 副本
python tools/fix_pads.py fixtures/stm32coreboard_fixed rules/rules_v0_fixed.json

# 3. 复检：高 0 / 中 0 / 低 6 / 信息 1
python tools/check.py fixtures/stm32coreboard_final rules/rules_v0_final.json
```

九条规则高风险 2→0、中风险保持 0，**中高风险全清零**。详见 `reports/2026-12-22-封装焊盘一键修复前后对比.md`。

## 大模型增强（规则 + 模型双引擎）

规则引擎输出结构化发现后，由大模型做规则做不到的事：工程化解读、修复优先级排序、补充规则之外的隐患。

```bash
# Windows PowerShell 设置模型（把 sk-xxx 换成自己的 key）
$env:LLM_API_KEY="sk-xxx"
$env:LLM_PROVIDER="deepseek"   # 可选 deepseek / qwen / minimax / custom
# DeepSeek 当前模型名 deepseek-flash（V4.1），旧名 deepseek-chat 已下线

python tools/ai_report.py   # 自动找 reports/auto/ 下最新的 findings，无需手抄路径
```

- 兼容 OpenAI 兼容接口，换 `LLM_PROVIDER` 即可实测多家，无需改代码
- **无 API key 时自动降级**为纯规则报告并如实标注，不报错、不造假
- 实测记录见 `docs/多模型实测记录.md`

## 验收与测试

- [目标验收表](docs/验收表.md)：对照立项目标逐项验收，含通过标准与证据位置
- [3 个可运行测试案例](docs/测试案例.md)：安装步骤、运行命令、预期结果齐全

## 开发进度

- [x] 2026-12-18 报名立项提交，仓库初始化
- [x] 2026-12-18 CLI 环境打通与 555 练习板原理图（19 元件、11 网络，见 `examples/555-practice/`）
- [x] 2026-12-18 555 练习板 PCB：板框、自动布线 100% 布通、DRC 未报错，导出 Gerber 与贴片坐标
- [x] 2026-12-19 首份真实工程体检：STM32CoreBoard（58 元件 / 63 网络）→ 2 高 / 1 中 / 3 低 / 2 信息，见 `reports/2026-12-19-STM32CoreBoard-首检.md`
- [x] 2026-12-19 规则引擎 v0（7 条规则）+ 自动体检脚本，对 STM32CoreBoard 输出 高 2 / 中 0 / 低 5 / 信息 1
- [x] 2026-12-19 规则库 v0.1.2（9 条）：补 R008 BOOT1 下拉、R009 电源路径串联二极管压降余量（新增 `diode_drop_on_power_path` 类型），对 STM32CoreBoard 输出 高 2 / 中 1 / 低 6 / 信息 1
- [x] 2026-12-21 一键修复闭环 v0.2：`fix.py` 定位规则/网表命名不一致根因，修规则 + 加 R18，复检中风险 1→0，原始文件不动、副本可回滚，见 `reports/2026-12-21-BOOT1一键修复前后对比.md`
- [x] 2026-12-22 高风险修复：`fix_pads.py` 补 U1.4（VOUT→3V3_REG）/ U2.65（VSS→GND），复检高风险 2→0，九条规则中高风险全清零，见 `reports/2026-12-22-封装焊盘一键修复前后对比.md`
- [x] 2026-12-22 大模型接入层 `ai_report.py`：兼容 DeepSeek/通义千问/MiniMax，无 key 自动降级，AI Agent 赛道合规
- [x] 2026-12-22 目标验收表 + 3 个可运行测试案例（赛事硬性交付物）
- [ ] 大模型接入实测（配置 API key，至少验证 1 家厂商，记录模型名/版本）
- [ ] 多模型实测（争取 ≥3 家，兼容性加分）
- [ ] 演示视频与作品提交（须带话题 `#嘉立创EDA AI生态热身赛`）

## 许可证

待定

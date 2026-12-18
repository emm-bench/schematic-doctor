# 555 呼吸灯练习板（官方练习）

- 日期：2026-12-18
- 目的：按赛事官方提示词跑通嘉立创EDA CLI，验证 AI 通过 CLI 真实创建并写入工程的能力
- 官方提示词：请先安装并使用嘉立创EDA CLI Skill，做一块锂电池供电、支持 Type-C 充电的 555 呼吸灯板，要能 Type-C 充电。

## 环境

- 嘉立创EDA专业版 4.1.128（`D:\嘉立创\lceda-pro`）
- CLI：`JLCEDA Pro 4.1.128.eafc08c8`，运行模式 `HALF_OFFLINE`
- 官方 `easyeda-cli` Skill

## 实现过程

1. `DMT_Project.createProject` 新建 `.eprj3` 工程「555呼吸灯练习板」
2. `DMT_Board.createBoard` 创建关联的 `Schematic1 / P1` 与 `PCB1`
3. `lib_Device.getByLcscIds` 按立创编号取 13 种器件
4. `sch_PrimitiveComponent.create` 放置 19 个元件并设置位号
5. `sch_SourcePrimitiveWire.add` 写入 57 段带网络名的引脚短线（Source API）
6. `sch_SourceDocument.waitForPersistReady` 等待落盘
7. `sch_ManufactureData.getNetlistFile / getBomFile / getSvgFile` 导出并核对

## 电路结构

- **供电**：USB Type-C（16P）输入 5V；CC1/CC2 各经 5.1kΩ 下拉到 GND，向供电端声明 5V/受电设备
- **充电**：TP4056（ESOP-8）VCC 与 CE 接 VBUS；PROG 经 1.2kΩ 到 GND（设定约 1A 充电电流）；TEMP 接地（关闭温度检测）；BAT 接电池座 J1 与 10uF 电容
- **电池**：J1 为 PH2.0-2P 锂电池座，BATT 网络同时给 TLC555 供电
- **呼吸灯**：TLC555（SOIC-8）接成无稳态振荡器（R4=1kΩ、R5=100kΩ、C6=10nF，约 700Hz）；R6=100kΩ 从 OUT 接 CONT（pin5），C7=10uF 接 GND，利用大电容充放电缓慢改变 CONT 电压，从而让阈值与占空比缓慢变化，LED 亮度渐亮渐暗；LED1 经 R7=330Ω 接 OUT

> 说明：呼吸调制的 RC 参数为设计取值，尚未经实板验证。

## 元件表（BOM 摘要）

| 位号 | 数值 / 型号 | 立创编号 | 封装 |
|---|---|---|---|
| USB1 | TYPE-C-31-M-12 | C165948 | USB-C_SMD-TYPE-C-31-M-12_1 |
| U1 | TP4056-42-ESOP8 | C16581 | ESOP-8 |
| U2 | TLC555QDRG4 | C7707 | SOIC-8 |
| J1 | PH2.0-2P | C9900095162 | 插件 2P P2.00 |
| LED1 | KT-0603R（红色） | C2286 | 0603 |
| R1, R2 | 5.1kΩ | C23186 | R0603 |
| R3 | 1.2kΩ | C22765 | R0603 |
| R4 | 1kΩ | C21190 | R0603 |
| R5, R6 | 100kΩ | C25803 | R0603 |
| R7 | 330Ω | C23138 | R0603 |
| C1, C3, C4, C7 | 10uF | C15850 | C0805 |
| C2, C5 | 100nF | C1591 | C0603 |
| C6 | 10nF | C1589 | C0603 |

共 19 个元件、13 行 BOM。

## 网表核对（导出 11 个网络）

| 网络 | 连接 |
|---|---|
| VBUS | USB1(A4B9,B4A9) · U1(4 VCC, 8 CE) · C1.1 · C2.1 |
| GND | USB1(GND×2 + 外壳×4) · U1(1 TEMP, 3 GND, 9 EP) · U2.1 · J1.2 · R1.2 · R2.2 · R3.2 · C1.2 · C2.2 · C3.2 · C4.2 · C5.2 · C6.2 · C7.2 · LED1.K |
| CC1 | USB1.A5 · R1.1 |
| CC2 | USB1.B5 · R2.1 |
| BATT | U1.5 · U2.4 · U2.8 · J1.1 · R4.1 · C3.1 · C4.1 · C5.1 |
| PROG | U1.2 · R3.1 |
| U2_DISCH | U2.7 · R4.2 · R5.1 |
| U2_THRES | U2.2 · U2.6 · R5.2 · C6.1 |
| U2_OUT | U2.3 · R6.1 · R7.1 |
| U2_CONT | U2.5 · R6.2 · C7.1 |
| LED_A | R7.2 · LED1.A |

未连接引脚：USB1 的 A6/A7/B6/B7（D+/D−）、A8/B8（SBU）；U1 的 6 STDBY#、7 CHRG#。

## 已知限制与待办

- `project/pcb/PCB1.epcb2` 目前为空：元件尚未导入 PCB，布局、布线、DRC 未做
- 未打样、未焊接、未上电验证
- 呼吸效果依赖 R6/C7 的时间常数，需实测确认

## 文件说明

- `project/`：嘉立创EDA专业版工程副本（原工程在 `Documents/LCEDA-Pro/projects/555呼吸灯练习板`）
- `export/netlist_Protel2.net`：Protel 2.0 网表
- `export/bom.csv`：BOM（CSV）
- `export/schematic.svg`：原理图 SVG 预览

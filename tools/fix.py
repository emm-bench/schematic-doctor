#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
原理图医生 · 一键修复 v0 —— 以 R008「BOOT1 下拉电阻」为例

这是本项目第一次真正的「修复」动作。它演示一个完整闭环：
    体检(check.py) 发现问题
        -> 定位根因（规则里的网络名 BOOT1 与网表里的 PB2 对不上；且 PB2 确实缺下拉）
        -> 一键修复(fix.py)：① 修规则 ② 修设计
        -> 复检(check.py) 确认问题消失

用法（在 schematic-doctor 目录下运行）：
    python tools/fix.py fixtures/stm32coreboard rules/rules_v0.json

它会做三件事：
    1. 读原始 fixture 和规则文件
    2. 生成「修复后」的副本（原件一个字都不改）：
       - 新目录 fixtures/stm32coreboard_fixed/（网表 + BOM + 封装）
         网表里新增一个 10k 下拉电阻 R18：1 脚接 PB2、2 脚接 GND
       - 新规则 rules/rules_v0_fixed.json：R008 的检查网络 BOOT1 -> PB2
    3. 打印修复日志，告诉你改了什么、为什么

只用了 Python 自带库，不需要 pip install。
"""

import copy
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_bom(path):
    """读 BOM，返回 (表头行, 数据行列表)。保持 tab 分隔格式不变。"""
    text = Path(path).read_text(encoding="utf-8-sig")
    rows = list(csv.reader(text.splitlines(), delimiter="\t"))
    return rows[0], rows[1:]


def write_bom(path, header, rows):
    """把 BOM 写回去，仍然是 tab 分隔。"""
    out = [header] + rows
    with Path(path).open("w", encoding="utf-8", newline="") as f:
        csv.writer(f, delimiter="\t", lineterminator="\n").writerows(out)


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        return 1

    fixture_dir = Path(sys.argv[1])
    rules_path = Path(sys.argv[2])
    if not fixture_dir.is_absolute():
        fixture_dir = ROOT / fixture_dir
    if not rules_path.is_absolute():
        rules_path = ROOT / rules_path

    # ---------- 1. 读原始数据 ----------
    netlist = json.loads((fixture_dir / "netlist.json").read_text(encoding="utf-8"))
    bom_header, bom_rows = load_bom(fixture_dir / "bom.csv")
    footprints = json.loads((fixture_dir / "footprints.json").read_text(encoding="utf-8"))
    rules_doc = json.loads(rules_path.read_text(encoding="utf-8"))

    print("=" * 64)
    print("原理图医生 · 一键修复 v0")
    print("=" * 64)

    # ---------- 2. 定位根因 ----------
    # 找出规则 R008 想检查的网络名
    r008 = next((r for r in rules_doc["rules"] if r["id"] == "R008"), None)
    if not r008:
        print("没找到 R008 规则，无法修复。")
        return 1
    rule_net = r008["options"]["net"]

    # 看看网表里真实存在哪些网络
    real_nets = set()
    for comp in netlist["components"].values():
        for pin in (comp.get("pinInfoMap") or {}).values():
            net = (pin.get("net") or "").strip()
            if net:
                real_nets.add(net)

    print(f"\n[定位] 规则 R008 要检查的网络：{rule_net!r}")
    if rule_net not in real_nets:
        print(f"[定位] 网表里没有 {rule_net!r} 这个网络！这就是为什么它一直报「缺电阻」——")
        print("       它其实在检查一个空网络。结论碰巧对了，但依据是错的。")

        # 找 BOOT1 引脚实际所在的网络：U2 的 28 脚（名字含 BOOT1/PB2）
        boot1_real_net = None
        for comp in netlist["components"].values():
            props = comp.get("props") or {}
            if props.get("Designator") == "U2":
                for num, pin in (comp.get("pinInfoMap") or {}).items():
                    nm = (pin.get("name") or "").upper()
                    if "BOOT1" in nm or nm == "PB2":
                        boot1_real_net = (pin.get("net") or "").strip()
                        print(f"[定位] 发现 U2 的 {num} 脚（{pin.get('name')}）实际网络是 {boot1_real_net!r}")
                        break
            if boot1_real_net:
                break

        if not boot1_real_net:
            print("[定位] 找不到 BOOT1 引脚的真实网络，放弃自动修复。")
            return 1
    else:
        boot1_real_net = rule_net

    # ---------- 3. 修复动作 ①：修规则 ----------
    r008["options"]["net"] = boot1_real_net
    r008["name"] = "BOOT1(PB2) 下拉电阻"
    print(f"\n[修复① 规则] R008 检查网络：{rule_net!r} -> {boot1_real_net!r}（对齐真实网表）")

    # ---------- 4. 修复动作 ②：修设计（加下拉电阻） ----------
    # 先确认这个网络里现在有没有下拉电阻
    comps = netlist["components"]
    members = []
    for c in comps.values():
        for num, pin in (c.get("pinInfoMap") or {}).items():
            if (pin.get("net") or "").strip() == boot1_real_net:
                members.append((c["props"].get("Designator"), num))
    print(f"[修复② 设计] {boot1_real_net} 网络当前成员：{members}")

    def looks_like_resistor(value):
        """值像 '10k'、'1.2k'、'330' 这种才算电阻（和 check.py 保持一致）"""
        return bool(re.match(r"^\s*\d+(?:\.\d+)?\s*[kKmM]?\s*Ω?\s*$", (value or "").strip()))

    has_pulldown = False
    for des, _ in members:
        c = next((x for x in comps.values() if x["props"].get("Designator") == des), None)
        if not c:
            continue
        # 必须是「电阻元件」，且它的另一只脚接 GND，才算下拉电阻
        if not looks_like_resistor(c["props"].get("Value")):
            continue
        for pin in (c.get("pinInfoMap") or {}).values():
            if (pin.get("net") or "").strip() == "GND":
                has_pulldown = True

    if has_pulldown:
        print(f"[修复② 设计] {boot1_real_net} 已经有对地电阻，无需新增。")
    else:
        # 找一个还没用的位号 R18 / R19 ...
        used = {c["props"].get("Designator") for c in comps.values()}
        new_ref = next(f"R{i}" for i in range(1, 200) if f"R{i}" not in used)

        # 用 R17（现有的 10k 电阻）当模板，复制一份再改
        template = next((c for c in comps.values() if c["props"].get("Designator") == "R17"), None)
        if not template:
            print("找不到电阻模板 R17，无法新增。")
            return 1
        new_comp = copy.deepcopy(template)
        new_uid = f"fix_{new_ref}_pulldown"
        new_comp["props"]["Designator"] = new_ref
        new_comp["props"]["Value"] = "10k"
        new_comp["props"]["Unique ID"] = new_uid
        # 1 脚接 PB2（BOOT1 网络），2 脚接 GND
        pins = new_comp["pinInfoMap"]
        pins["1"]["net"] = boot1_real_net
        pins["2"]["net"] = "GND"
        pins["1"]["name"] = "~"
        pins["2"]["name"] = "~"
        comps[new_uid] = new_comp

        # BOM 增加一行
        next_no = max((int(r[0]) for r in bom_rows if r and r[0].isdigit()), default=0) + 1
        bom_rows.append([str(next_no), "1", "Device_R", new_ref, "R0603", "10k", "", "", "", ""])

        # footprints 增加 R18（2 个焊盘，和符号一致）
        footprints[new_ref] = {"pads": ["1", "2"]}

        print(f"[修复② 设计] 新增电阻 {new_ref}（10k）：1 脚接 {boot1_real_net}，2 脚接 GND")

    # ---------- 5. 写出修复后的副本（原件不动） ----------
    fixed_fixture = fixture_dir.parent / (fixture_dir.name + "_fixed")
    fixed_fixture.mkdir(parents=True, exist_ok=True)
    (fixed_fixture / "netlist.json").write_text(
        json.dumps(netlist, ensure_ascii=False, indent=1), encoding="utf-8")
    write_bom(fixed_fixture / "bom.csv", bom_header, bom_rows)
    (fixed_fixture / "footprints.json").write_text(
        json.dumps(footprints, ensure_ascii=False, indent=1), encoding="utf-8")

    fixed_rules = rules_path.parent / (rules_path.stem + "_fixed.json")
    fixed_rules.write_text(json.dumps(rules_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n" + "-" * 64)
    print("[完成] 修复后的副本已生成（原始文件一个字都没改）：")
    print(f"   数据：{fixed_fixture.relative_to(ROOT)}")
    print(f"   规则：{fixed_rules.relative_to(ROOT)}")
    print("\n[下一步] 用 check.py 对修复后的数据 + 规则复检，确认问题消失：")
    print(f"   python tools/check.py {fixed_fixture.relative_to(ROOT)} {fixed_rules.relative_to(ROOT)}")
    print("-" * 64)
    return 0


if __name__ == "__main__":
    sys.exit(main())

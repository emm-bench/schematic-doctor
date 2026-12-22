#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
原理图医生 · 一键修复 v0.2 —— 封装焊盘 vs 符号引脚不匹配（F1 / F2 高风险）

昨天 fix.py 修的是「网络名对不上 + 缺下拉电阻」（中风险）。
今天这个脚本修的是两个高风险：
    F1  U1(AMS1117-3.3)：SOT-223 封装有 4 个焊盘，符号只有 3 个脚，
                        4 号是散热 Tab（内部和 2 脚 VOUT 相连）→ 补 4 号脚接 3V3_REG
    F2  U2(STM32F103)：LQFP-64 封装有 65 个焊盘（64 脚 + 中心 EP），符号只有 64 个脚，
                        EP 按手册是 VSS(地) → 补 65 号脚接 GND

本质：规则 R001 报「封装多出的焊盘，符号里没有对应引脚」。修法是把这些焊盘
补进符号并接对网络。补完 R001 对 U1/U2 不再报警，高风险 2 -> 0。

闭环流程（和昨天一样）：
    体检(check.py) -> 定位根因 -> 一键修复(fix_pads.py) -> 复检(check.py) 确认问题消失

用法（在 schematic-doctor 目录下运行）：
    python tools/fix_pads.py fixtures/stm32coreboard_fixed rules/rules_v0_fixed.json

它会读「昨天已修复」的数据，生成「最终版」副本（原件一个字都不改）：
    fixtures/stm32coreboard_final/   网表 + BOM + 封装
    rules/rules_v0_final.json        规则（内容不变，仅另存一份方便对照）

只用了 Python 自带库，不需要 pip install。

重要说明：这里补的是「符号引脚」(网表里的 pinInfoMap)。在真实的嘉立创EDA里，
对应动作是「编辑元件符号，增加引脚并连到对应网络」。本脚本在网表层面模拟这个
修复，让 Agent 的「修复->复检」闭环可以被机器验证。原始工程一个字都不动。
"""

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def find_comp(comps, designator):
    """按位号找元件，找到返回元件 dict，找不到返回 None"""
    for c in comps.values():
        if (c.get("props") or {}).get("Designator") == designator:
            return c
    return None


def add_pin_if_missing(comp, pin_number, template_number, new_name, new_net, label):
    """
    如果元件符号里缺 pin_number 这个引脚，就从 template_number 复制一个引脚结构，
    改好名字和网络后补进去。返回 (是否补了, 说明文字)。

    - pin_number      : 要补的引脚号，如 "4" / "65"
    - template_number : 拿哪个现有引脚当模板（复制它的字段结构）
    - new_name        : 新引脚的名字，如 "VOUT" / "VSS"
    - new_net         : 新引脚接的网络，如 "3V3_REG" / "GND"
    """
    pins = comp.setdefault("pinInfoMap", {})
    if str(pin_number) in pins:
        return False, f"{label} 已有 {pin_number} 号脚，无需补"

    template = pins.get(str(template_number))
    if not template:
        template = next(iter(pins.values()))
    new_pin = copy.deepcopy(template)          # 深拷贝：连 props 子字典一起复制，不污染模板
    new_pin["name"] = new_name
    new_pin["number"] = str(pin_number)
    new_pin["net"] = new_net
    new_pin.setdefault("props", {})["Pin Number"] = str(pin_number)
    pins[str(pin_number)] = new_pin
    return True, f"{label} 补 {pin_number} 号脚（{new_name}）接 {new_net}"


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

    # ---------- 1. 读昨天已修复的数据 ----------
    netlist = json.loads((fixture_dir / "netlist.json").read_text(encoding="utf-8"))
    bom_text = (fixture_dir / "bom.csv").read_text(encoding="utf-8-sig")
    footprints = json.loads((fixture_dir / "footprints.json").read_text(encoding="utf-8"))
    rules_doc = json.loads(rules_path.read_text(encoding="utf-8"))

    print("=" * 64)
    print("原理图医生 · 一键修复 v0.2（F1/F2 补引脚）")
    print("=" * 64)
    print(f"输入数据：{fixture_dir.relative_to(ROOT)}")
    print(f"输入规则：{rules_path.relative_to(ROOT)}")

    comps = netlist["components"]

    # ---------- 2. 定位根因：找出封装有、符号没有的焊盘 ----------
    print("\n[定位] 检查封装焊盘号 − 符号引脚号（R001）：")
    targets = []
    for des in ("U1", "U2"):
        comp = find_comp(comps, des)
        if not comp:
            print(f"   [跳过] 找不到 {des}")
            continue
        pads = set((footprints.get(des) or {}).get("pads") or [])
        pins = set(comp.get("pinInfoMap", {}).keys())
        extra = sorted(pads - pins, key=lambda x: (len(x), x))
        print(f"   {des}: 封装焊盘 {len(pads)} 个，符号引脚 {len(pins)} 个，封装多出 {extra}")
        if extra:
            targets.append((des, comp, extra))

    # ---------- 3. 修复动作：补符号引脚 ----------
    print("\n[修复] 把封装多出的焊盘补进符号并接对网络：")
    changed = []

    # F1: U1 补 4 号脚（Tab），复制 2 脚 VOUT 结构，接 3V3_REG
    u1 = find_comp(comps, "U1")
    if u1:
        ok, msg = add_pin_if_missing(u1, "4", "2", "VOUT", "3V3_REG", "F1 U1(AMS1117)")
        print(f"   [{msg}]" if ok else f"   [{msg}]")
        if ok:
            changed.append("F1 U1.4 -> VOUT/3V3_REG")

    # F2: U2 补 65 号脚（EP），复制 VSS 脚结构，按手册接 GND
    u2 = find_comp(comps, "U2")
    if u2:
        ok, msg = add_pin_if_missing(u2, "65", "63", "VSS", "GND", "F2 U2(STM32F103)")
        print(f"   [{msg}]" if ok else f"   [{msg}]")
        if ok:
            changed.append("F2 U2.65 -> VSS/GND")

    if not changed:
        print("\n[提示] 没有需要补的引脚，可能已经修过了。")

    # 补引脚不增加元件，所以 BOM、footprints 元件数量都不变（只是符号脚变多）
    # ---------- 4. 写出最终版副本（原件不动） ----------
    final_fixture = fixture_dir.parent / (fixture_dir.name.replace("_fixed", "") + "_final")
    final_fixture.mkdir(parents=True, exist_ok=True)
    (final_fixture / "netlist.json").write_text(
        json.dumps(netlist, ensure_ascii=False, indent=1), encoding="utf-8")
    (final_fixture / "bom.csv").write_text(bom_text, encoding="utf-8")
    (final_fixture / "footprints.json").write_text(
        json.dumps(footprints, ensure_ascii=False, indent=1), encoding="utf-8")

    final_rules = rules_path.parent / (rules_path.stem.replace("_fixed", "") + "_final.json")
    final_rules.write_text(json.dumps(rules_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n" + "-" * 64)
    print("[完成] 最终版副本已生成（原始文件一个字都没改）：")
    print(f"   数据：{final_fixture.relative_to(ROOT)}")
    print(f"   规则：{final_rules.relative_to(ROOT)}")
    print(f"   本次修复：{'、'.join(changed) if changed else '无'}")
    print("\n[下一步] 用 check.py 对最终版复检，确认高风险 2 -> 0：")
    print(f"   python tools/check.py {final_fixture.relative_to(ROOT)} {final_rules.relative_to(ROOT)}")
    print("-" * 64)
    return 0


if __name__ == "__main__":
    sys.exit(main())

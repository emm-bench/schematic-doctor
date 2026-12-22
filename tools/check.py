#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
原理图医生（Schematic Doctor）v0 —— 网表自动体检

用法（在 schematic-doctor 目录下运行）：
    python tools/check.py fixtures/stm32coreboard rules/rules_v0.json

它会做三件事：
    1. 读入网表 netlist.json、BOM bom.csv、封装焊盘 footprints.json
    2. 按 rules 文件里启用的规则逐条检查
    3. 在屏幕上打印结果，同时把报告写到 reports/auto/ 目录

只用了 Python 自带的库，不需要 pip install 任何东西。
"""

import csv
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEV_LABEL = {"high": "高", "medium": "中", "low": "低", "info": "信息"}
SEV_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}

CAP_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([pnuµm])F", re.IGNORECASE)
RES_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([kKmM]?)\s*Ω?\s*$")
FARAD_UNIT = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3}


# ----------------------------------------------------------------- 读数据 ----

def load_bom(path):
    """读 BOM（tab 或逗号分隔），返回 {位号: {"value": 值, "footprint": 封装名}}"""
    text = Path(path).read_text(encoding="utf-8-sig")
    first = text.splitlines()[0] if text.splitlines() else ""
    delim = "\t" if "\t" in first else ","
    info = {}
    for row in csv.DictReader(text.splitlines(), delimiter=delim):
        for des in (row.get("Designator") or "").split(","):
            des = des.strip()
            if des:
                info[des] = {
                    "value": (row.get("Value") or "").strip(),
                    "footprint": (row.get("Footprint") or "").strip(),
                }
    return info


def cap_farads(value):
    """把 '100nF'、'22uF/16V' 这类值转成法拉；不是电容就返回 None"""
    v = (value or "").split("/")[0].strip()
    m = CAP_RE.match(v)
    if not m:
        return None
    return float(m.group(1)) * FARAD_UNIT[m.group(2).lower()]


def is_resistor(value):
    """值像 '10k'、'1.2k'、'330' 这种电阻就返回 True"""
    return bool(RES_RE.match((value or "").strip()))


def build_model(netlist, bom, footprints):
    """把三份数据合成一个模型：{元件: {引脚: {name, net}}} + {网络: [引脚]}"""
    components, nets = {}, {}
    for comp in netlist.get("components", {}).values():
        props = comp.get("props") or {}
        des = props.get("Designator")
        if not des:
            continue
        pins = {}
        for num, pin in (comp.get("pinInfoMap") or {}).items():
            num = str(num)
            net = (pin.get("net") or "").strip()
            pins[num] = {"name": pin.get("name") or "", "net": net}
            nets.setdefault(net, []).append({"des": des, "pin": num, "name": pin.get("name") or ""})
        bom_row = bom.get(des, {})
        components[des] = {
            "des": des,
            "pins": pins,
            "value": bom_row.get("value", ""),
            "footprint_name": bom_row.get("footprint", ""),
            "pads": (footprints.get(des) or {}).get("pads"),
        }
    return {"components": components, "nets": nets}


# ------------------------------------------------------------------- 规则 ----

def pin_sort_key(pin):
    """'2' 排在 '10' 前面；'A5'、'A1B12' 这种排后面"""
    return (0, int(pin)) if str(pin).isdigit() else (1, str(pin))


def finding(rule, severity, where, detail, suggest):
    return {
        "rule": rule["id"], "severity": severity, "title": rule["name"],
        "where": where, "detail": detail, "suggest": suggest,
    }


def rule_footprint_pad_mismatch(model, rule):
    """R001：封装焊盘号 与 符号引脚号 对不上（多出或缺少）"""
    overrides = (rule.get("options") or {}).get("severity_overrides") or {}
    out = []
    for des in sorted(model["components"]):
        comp = model["components"][des]
        if not comp["pads"]:
            continue
        extra = sorted(set(comp["pads"]) - set(comp["pins"]), key=pin_sort_key)
        missing = sorted(set(comp["pins"]) - set(comp["pads"]), key=pin_sort_key)
        if not extra and not missing:
            continue
        bits = []
        if extra:
            bits.append("封装多出 " + "、".join(extra) + " 号焊盘（符号里没有对应引脚）")
        if missing:
            bits.append("符号有 " + "、".join(missing) + " 号引脚（封装里没有对应焊盘）")
        out.append(finding(
            rule, overrides.get(des, rule["severity"]), des,
            (comp["footprint_name"] or "封装") + "：" + "；".join(bits),
            "核对封装焊盘编号：多出的 Tab / EP / 重复脚要补进符号并接对应网络，或在封装里合并焊盘编号",
        ))
    return out, None


def rule_single_pin_net(model, rule):
    """R002：一个网络只连了一个引脚 → 多半是漏连或网络名写错"""
    out = []
    named = [n for n in model["nets"] if n]
    for net in sorted(named):
        members = model["nets"][net]
        if len(members) == 1:
            m = members[0]
            out.append(finding(
                rule, rule["severity"], net,
                f"网络 {net} 只有 1 个引脚：{m['des']}.{m['pin']}（{m['name']}）",
                "确认是否漏连或网络名写错；确实不用就加 NC 标记",
            ))
    note = None if out else f"共 {len(named)} 个网络，未发现单节点网络"
    return out, note


def rule_unconnected_pins(model, rule):
    """R003：没有接任何网络的引脚（排针未用脚属正常，信息级提示）"""
    loose = []
    for des in sorted(model["components"]):
        pins = model["components"][des]["pins"]
        for num in sorted(pins, key=pin_sort_key):
            if pins[num]["net"] == "":
                loose.append(f"{des}.{num}")
    if not loose:
        return [], "没有未连接引脚"
    return [finding(
        rule, rule["severity"], "全图",
        f"{len(loose)} 个引脚没有接任何网络：" + "、".join(loose),
        "排针未用脚属于正常；若是器件引脚请确认是否需要处理",
    )], None


def rule_power_pin_check(model, rule):
    """R004：芯片电源脚按名字核对网络（VDD_1 → VDD → 期望 3V3）"""
    expected = (rule.get("options") or {}).get("expected") or {}
    out, checked = [], 0
    for des in sorted(model["components"]):
        pins = model["components"][des]["pins"]
        for num in sorted(pins, key=pin_sort_key):
            p = pins[num]
            base = re.sub(r"_\d+$", "", p["name"].upper())
            if base not in expected:
                continue
            checked += 1
            if p["net"] not in expected[base]:
                out.append(finding(
                    rule, rule["severity"], f"{des}.{num}",
                    f"{des} 的 {num} 脚 {p['name']} 接在 {p['net'] or '(空)'}，期望 {'/'.join(expected[base])}",
                    "核对电源网络名或引脚连线",
                ))
    return out, (None if out else f"检查了 {checked} 个电源脚（VDD/VBAT/VDDA/VSS/VSSA），全部接对")


def rule_decoupling_count(model, rule):
    """R005：电源网络上的去耦电容数量（小电容 1nF~1uF，大电容 ≥1uF）"""
    rails = (rule.get("options") or {}).get("rails") or []
    out, notes = [], []
    for rail in rails:
        net = rail["net"]
        small, bulk, seen = [], [], set()
        for m in model["nets"].get(net, []):
            des = m["des"]
            if des in seen:
                continue
            seen.add(des)
            farads = cap_farads(model["components"][des]["value"])
            if farads is None:
                continue
            if farads >= 1e-6:
                bulk.append(des)
            elif farads >= 1e-9:
                small.append(des)
        need_s, need_b = rail.get("min_small", 0), rail.get("min_bulk", 0)
        notes.append(f"{net}：小电容 {len(small)} 颗、大电容 {len(bulk)} 颗")
        if len(small) < need_s or len(bulk) < need_b:
            out.append(finding(
                rule, rule["severity"], net,
                f"{net} 去耦不足：需要小电容≥{need_s}、大电容≥{need_b}；"
                f"实际小电容 {len(small)}（{', '.join(small) or '无'}）、大电容 {len(bulk)}（{', '.join(bulk) or '无'}）",
                "按每个 VDD 脚一颗 100nF 配置，并保留至少一颗 10uF 以上储能电容",
            ))
    return out, "；".join(notes)


def rule_pull_resistor_on_net(model, rule):
    """R006/R007：某个网络（如 NRST / BOOT0）应有接到某电源轨的电阻 / 对地电容"""
    opts = rule.get("options") or {}
    net, rail = opts["net"], opts.get("rail")
    min_r, min_c = opts.get("min_resistors", 1), opts.get("min_capacitors", 0)
    warn_more = opts.get("warn_if_more_than")
    resistors, caps = [], []
    for m in model["nets"].get(net, []):
        des = m["des"]
        comp = model["components"][des]
        others = [p["net"] for num, p in comp["pins"].items() if num != m["pin"]]
        if cap_farads(comp["value"]) is not None:
            if "GND" in others:
                caps.append(des)
        elif is_resistor(comp["value"]) and rail in others:
            resistors.append(des)
    out = []
    if len(resistors) < min_r or len(caps) < min_c:
        out.append(finding(
            rule, rule["severity"], net,
            f"网络 {net} 需要 {min_r} 颗接到 {rail} 的电阻、{min_c} 颗对地电容；"
            f"实际电阻 {len(resistors)}（{', '.join(resistors) or '无'}）、电容 {len(caps)}（{', '.join(caps) or '无'}）",
            "补齐上拉/下拉电阻或复位电容",
        ))
    elif warn_more is not None and len(resistors) > warn_more:
        out.append(finding(
            rule, "low", net,
            f"网络 {net} 接到 {rail} 的电阻有 {len(resistors)} 颗（{', '.join(resistors)}），"
            f"超过预期的 {warn_more} 颗，疑似重复上拉（并联后阻值变小）",
            "确认是否有意并联；否则留一颗",
        ))
    note = f"{net}：接 {rail} 的电阻 {len(resistors)} 颗（{', '.join(resistors) or '无'}），对地电容 {len(caps)} 颗（{', '.join(caps) or '无'}）"
    return out, note


def rule_diode_drop_on_power_path(model, rule):
    """R009：电源路径上正向串联的二极管，压降后给稳压器输入留的余量够不够"""
    opts = rule.get("options") or {}
    power_nets = opts.get("power_nets") or {}
    drops = opts.get("diode_drop") or {}
    min_input = opts.get("min_regulator_input_v", 4.75)
    out, notes = [], []
    for des in sorted(model["components"]):
        comp = model["components"][des]
        anode = cathode = None
        for num in sorted(comp["pins"], key=pin_sort_key):
            p = comp["pins"][num]
            nm = (p["name"] or "").strip().upper()
            if nm == "A":
                anode = p["net"]
            elif nm == "K":
                cathode = p["net"]
        if not anode or not cathode or anode not in power_nets:
            continue
        if cathode in ("", "GND"):
            continue
        v_sup = power_nets[anode]
        value = (comp["value"] or "").strip()
        drop = drops.get(value.upper(), drops.get("default", 0.4))
        v_out = v_sup - drop
        members = model["nets"].get(cathode, [])
        reg_inputs = [
            m for m in members
            if "VIN" in (m["name"] or "").strip().upper().split("_")
            and m["des"] != des
        ]
        if not reg_inputs:
            notes.append(f"{des}({value or '二极管'}) {anode}→{cathode}：按压降 {drop}V 估 {v_out:.1f}V，下游未见稳压器输入脚")
            continue
        loads = "、".join(f"{m['des']}.{m['pin']}({m['name']})" for m in sorted(reg_inputs, key=lambda x: x["des"]))
        if v_out < min_input:
            out.append(finding(
                rule, rule["severity"], f"{des} {value} ({anode}→{cathode})",
                f"{v_sup:.1f}V 经 {des}（{value}，正向压降约 {drop}V）后 {cathode}≈{v_out:.2f}V，"
                f"低于稳压器输入下限约 {min_input}V（下游 {loads}），重载或低温时输出余量偏紧",
                "确认实际负载电流；重载/低温场景改用 P-MOS 防反接或更低正向压降的器件；样板带载实测稳压输出是否仍在 3.3V±3%",
            ))
        else:
            notes.append(f"{des}({value}) {anode}→{cathode}≈{v_out:.2f}V ≥ {min_input}V，余量充足")
    note = "；".join(notes) if notes and not out else None
    if not out and not notes:
        note = "电源路径上未发现需评估压降的串联二极管"
    return out, note


RULE_FUNCS = {
    "footprint_pad_mismatch": rule_footprint_pad_mismatch,
    "single_pin_net": rule_single_pin_net,
    "unconnected_pins": rule_unconnected_pins,
    "power_pin_check": rule_power_pin_check,
    "decoupling_count": rule_decoupling_count,
    "pull_resistor_on_net": rule_pull_resistor_on_net,
    "diode_drop_on_power_path": rule_diode_drop_on_power_path,
}


# ------------------------------------------------------------------- 输出 ----

def run_rules(model, rules_doc):
    results = []
    for rule in rules_doc.get("rules", []):
        if not rule.get("enabled", True):
            continue
        func = RULE_FUNCS.get(rule.get("type"))
        if func is None:
            results.append({"rule": rule, "findings": [], "note": f"未知规则类型：{rule.get('type')}"})
            continue
        findings, note = func(model, rule)
        results.append({"rule": rule, "findings": findings, "note": note})
    return results


def render_markdown(fixture_name, model, results, rules_doc):
    all_findings = [f for r in results for f in r["findings"]]
    all_findings.sort(key=lambda f: (SEV_ORDER.get(f["severity"], 9), f["rule"], f["where"]))
    counts = {s: sum(1 for f in all_findings if f["severity"] == s) for s in ("high", "medium", "low", "info")}
    named_nets = [n for n in model["nets"] if n]
    lines = [
        f"# 自动体检报告 · {fixture_name}", "",
        f"- 生成时间：{datetime.now():%Y-%m-%d %H:%M:%S}",
        f"- 规则库：{rules_doc.get('name', '')}（{rules_doc.get('version', '')}）",
        f"- 数据规模：{len(model['components'])} 个元件、{len(named_nets)} 个网络",
        f"- 总结：**高 {counts['high']} / 中 {counts['medium']} / 低 {counts['low']} / 信息 {counts['info']}**", "",
        "## 发现", "",
    ]
    if not all_findings:
        lines.append("没有发现问题。")
    for i, f in enumerate(all_findings, 1):
        lines += [
            f"### {i}. [{SEV_LABEL.get(f['severity'], f['severity'])}] {f['rule']} {f['title']} · {f['where']}", "",
            f"- 现象：{f['detail']}",
            f"- 建议：{f['suggest']}", "",
        ]
    lines += ["## 通过的规则与检查记录", ""]
    for r in results:
        rule = r["rule"]
        if not r["findings"] and r["note"]:
            lines.append(f"- [通过] **{rule['id']} {rule['name']}**：{r['note']}")
        elif r["findings"] and r["note"]:
            lines.append(f"- [有发现] **{rule['id']} {rule['name']}**：{r['note']}（{len(r['findings'])} 条发现）")
        elif not r["findings"]:
            lines.append(f"- [通过] **{rule['id']} {rule['name']}**：通过")
    lines.append("")
    return "\n".join(lines), counts, all_findings


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        return 1
    fixture_dir, rules_path = Path(sys.argv[1]), Path(sys.argv[2])
    if not fixture_dir.is_absolute():
        fixture_dir = ROOT / fixture_dir
    if not rules_path.is_absolute():
        rules_path = ROOT / rules_path

    netlist = json.loads((fixture_dir / "netlist.json").read_text(encoding="utf-8"))
    bom = load_bom(fixture_dir / "bom.csv")
    footprints = json.loads((fixture_dir / "footprints.json").read_text(encoding="utf-8"))
    rules_doc = json.loads(rules_path.read_text(encoding="utf-8"))

    model = build_model(netlist, bom, footprints)
    results = run_rules(model, rules_doc)
    fixture_name = fixture_dir.name
    md, counts, findings = render_markdown(fixture_name, model, results, rules_doc)

    print("=" * 60)
    print("原理图医生 v0 自动体检")
    print("=" * 60)
    print(f"数据：{fixture_name}　{len(model['components'])} 个元件，{len([n for n in model['nets'] if n])} 个网络")
    print(f"规则：{rules_doc.get('name', '')}　启用 {len(results)} 条\n")
    if findings:
        for i, f in enumerate(findings, 1):
            print(f"[{SEV_LABEL.get(f['severity'], f['severity'])}] {f['rule']} {f['title']} · {f['where']}")
            print(f"     {f['detail']}")
    else:
        print("没有发现问题。")
    passed = [r["rule"]["id"] for r in results if not r["findings"]]
    print(f"\n发现的规则：{', '.join(sorted({f['rule'] for f in findings})) or '无'}　通过的规则：{', '.join(passed) or '无'}")
    print(f"合计：高 {counts['high']} / 中 {counts['medium']} / 低 {counts['low']} / 信息 {counts['info']}")

    out_dir = ROOT / "reports" / "auto"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.now():%Y-%m-%d_%H%M}"
    out_file = out_dir / f"{stamp}_{fixture_name}_自动体检.md"
    out_file.write_text(md, encoding="utf-8")
    print(f"\n报告已写入：{out_file.relative_to(ROOT)}")

    # 额外输出结构化 JSON，供 ai_report.py 做大模型增强。
    # 这一步不改变上面的 Markdown 报告，只是多写一份机器可读的数据。
    findings_json = {
        "fixture": fixture_name,
        "rules_version": rules_doc.get("version", ""),
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "counts": counts,
        "components": len(model["components"]),
        "nets": len([n for n in model["nets"] if n]),
        "findings": findings,
    }
    json_file = out_dir / f"{stamp}_{fixture_name}_findings.json"
    json_file.write_text(json.dumps(findings_json, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"结构化数据：{json_file.relative_to(ROOT)}  ← 供 ai_report.py 使用")
    return 0


if __name__ == "__main__":
    sys.exit(main())

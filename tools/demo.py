#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
原理图医生 · 一键自动演示（录屏专用）

作用：
    把「体检 → 修复① → 复检① → 修复② → 复检② → 模型增强」全流程
    串成一条自动播放的演示。每一幕自动清屏、打大字幕、停顿，
    你只需要开着录屏软件，坐着看它跑完，不用敲命令、不用念稿。

怎么用（二选一）：
    方式A（最简单）：双击项目根目录下的「一键演示.bat」
    方式B（终端里）：python tools/demo.py

注意：
    - 演示会重新跑一遍 check.py / fix.py / fix_pads.py，
      生成带时间戳的新报告到 reports/auto/，属正常现象，不影响原工程。
    - 原始工程 fixtures/stm32coreboard/ 一个字都不会改。
"""

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable  # 用当前 Python 解释器，避免硬编码路径

CLEAR_CMD = "cls" if os.name == "nt" else "clear"


def clear():
    os.system(CLEAR_CMD)


def banner(title, subtitle_lines=None, step=None, total=6, hold=2.5):
    """清屏并打出一幕的大字幕，停留 hold 秒让观众看清"""
    clear()
    print()
    print("=" * 64)
    if step:
        print("  第 %d 步 / 共 %d 步" % (step, total))
        print("-" * 64)
    print("  " + title)
    print("=" * 64)
    if subtitle_lines:
        print()
        for line in subtitle_lines:
            print("  " + line)
    print()
    sys.stdout.flush()
    time.sleep(hold)


def run(args, hold=4.0):
    """执行一条命令，把真实输出显示在屏幕上，停 hold 秒让观众看清结果"""
    print("  > " + " ".join(args))
    print()
    sys.stdout.flush()
    time.sleep(0.8)
    try:
        subprocess.run([PY] + args, cwd=ROOT, check=False)
    except Exception as e:
        print("  [演示提示] 执行出错：%s" % e)
    print()
    sys.stdout.flush()
    time.sleep(hold)


def prepare(seconds=20):
    """录屏准备倒计时：给用户充足时间打开录屏软件，确保片头也能录进去"""
    for left in range(seconds, 0, -1):
        clear()
        print()
        print("=" * 64)
        print("  准备阶段：请现在开始录屏")
        print("-" * 64)
        print("  按 Win+G 点「录制」，或用手机拍屏幕")
        print("  录屏开始后不用管，等倒计时结束即可")
        print()
        print("           %2d 秒后开始正式演示" % left)
        print("=" * 64)
        print()
        sys.stdout.flush()
        time.sleep(1)


def show_report(path, title, max_lines=42):
    """把已生成的报告前若干行打出来，展示真实成果"""
    print("  > 展示：" + title)
    print()
    sys.stdout.flush()
    time.sleep(0.8)
    if path.exists():
        lines = path.read_text(encoding="utf-8").splitlines()
        for line in lines[:max_lines]:
            print(line)
        if len(lines) > max_lines:
            print("  ...（后续省略，完整内容见文件）")
    else:
        print("  [演示提示] 找不到报告文件：%s" % path)
    print()
    sys.stdout.flush()
    time.sleep(5.0)


def main():
    # ---------- 录屏准备倒计时（20 秒，留足开录屏的时间） ----------
    prepare(20)

    # ---------- 片头 ----------
    banner(
        "原理图医生",
        [
            "STM32 最小系统板体检与一键修复 Agent",
            "基于嘉立创EDA CLI 的规则 + 模型双引擎",
            "#嘉立创EDA AI生态热身赛",
        ],
        hold=5.0,
    )

    # ---------- 第 1 步：真实体检 ----------
    banner(
        "真实体检：让规则引擎找出问题",
        [
            "输入：旧 STM32 工程导出的网表 / BOM / 封装",
            "规则引擎跑 9 条规则，自动定位到具体位号和网络",
            "关注结果：高 2 / 中 1",
        ],
        step=1,
    )
    run(
        ["tools/check.py", "fixtures/stm32coreboard", "rules/rules_v0.json"],
        hold=6.0,
    )

    # ---------- 第 2 步：修复 ① ----------
    banner(
        "一键修复 ①：BOOT1 下拉电阻",
        [
            "Agent 先定位根因：规则写的网络叫 BOOT1，",
            "  网表里其实叫 PB2 —— 规则一直在查空网络。",
            "自动修规则 + 加一个 10k 下拉电阻 R18。",
        ],
        step=2,
    )
    run(
        ["tools/fix.py", "fixtures/stm32coreboard", "rules/rules_v0.json"],
        hold=5.0,
    )

    # ---------- 第 3 步：复检 ① ----------
    banner(
        "复检 ①：确认修复真的生效",
        [
            "对修复后的副本重新体检，",
            "关注结果：中风险 1 → 0，R008 从「发现」变「通过」。",
        ],
        step=3,
    )
    run(
        [
            "tools/check.py",
            "fixtures/stm32coreboard_fixed",
            "rules/rules_v0_fixed.json",
        ],
        hold=6.0,
    )

    # ---------- 第 4 步：修复 ② ----------
    banner(
        "一键修复 ②：封装焊盘补引脚",
        [
            "U1 散热 Tab、U2 中心 EP 悬空，投板前必须补。",
            "Agent 自动把这两个焊盘补进符号并接对网络。",
        ],
        step=4,
    )
    run(
        [
            "tools/fix_pads.py",
            "fixtures/stm32coreboard_fixed",
            "rules/rules_v0_fixed.json",
        ],
        hold=5.0,
    )

    # ---------- 第 5 步：复检 ② ----------
    banner(
        "复检 ②：中高风险全部清零",
        [
            "关注结果：高 2 → 0，九条规则中高风险全部清零。",
            "原始工程一个字没改，全部生成副本，可对比、可回滚。",
        ],
        step=5,
    )
    run(
        [
            "tools/check.py",
            "fixtures/stm32coreboard_final",
            "rules/rules_v0_final.json",
        ],
        hold=6.0,
    )

    # ---------- 第 6 步：模型增强 ----------
    banner(
        "大模型增强：让报告看得懂",
        [
            "规则保证不漏报，模型负责工程化解读。",
            "下面是 DeepSeek 实测生成的报告：",
            "一句话结论、修复优先级 P0/P1/P2、规则之外的隐患。",
        ],
        step=6,
    )
    report = (
        ROOT
        / "reports"
        / "auto"
        / "2026-12-22_1106_stm32coreboard_final_大模型增强.md"
    )
    show_report(report, "大模型增强报告（DeepSeek 实测）", max_lines=45)

    # ---------- 片尾 ----------
    banner(
        "完整闭环演示完毕",
        [
            "体检 → 修复 → 复检 → 模型增强",
            "同一框架修复了网络和封装两类问题，是可扩展的通用机制。",
            "GitHub: github.com/emm-bench/schematic-doctor",
            "#嘉立创EDA AI生态热身赛",
        ],
        hold=6.0,
    )

    clear()
    print("演示已结束。现在可以停止录屏了。")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())

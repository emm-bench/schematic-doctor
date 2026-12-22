#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
原理图医生 · 大模型增强报告（AI Agent 赛道的核心模型接入层）

为什么需要这个文件？
    比赛报的是「AI Agent 赛道」，官方要求作品必须接入大模型。
    前面的 check.py 是纯规则引擎（确定性检查，不调用模型），
    本脚本把规则引擎的结构化发现交给大模型，让模型做规则做不到的事：
        - 用工程语言解释「这个问题为什么危险、在什么场景下会翻车」
        - 按严重程度归并、排序，给出可执行的修复优先级
        - 补充规则库没覆盖、但模型基于器件知识能识别的上下文隐患
    规则保证「不漏报、可复现」，模型保证「看得懂、会解释」——这就是立项承诺的「规则+模型双引擎」。

支持的模型厂商（都是 OpenAI 兼容接口，换 base_url + model 即可，无需改代码）：
    deepseek   : DeepSeek（deepseek-flash，V4.1）     国内直连、极便宜，推荐先跑这家
    qwen       : 阿里通义千问（qwen-plus）
    minimax    : MiniMax（MiniMax-Text-01）
    custom     : 任何 OpenAI 兼容接口，用环境变量 LLM_BASE_URL / LLM_MODEL 指定

DeepSeek 模型名说明（2026-12 官方）：当前用 deepseek-flash；旧名 deepseek-chat /
deepseek-v4-flash 已下线。若调用报错，用 $env:LLM_MODEL="deepseek-flash" 显式指定。

怎么用（在 schematic-doctor 目录下）：
    # 1. 先设置 API key（把 sk-xxx 换成你自己的）
    #    Windows PowerShell:
    #    $env:LLM_API_KEY="sk-你的key"
    #    $env:LLM_PROVIDER="deepseek"

    # 2. 先跑 check.py 生成结构化 JSON（ai_report.py 读的就是它）
    python tools/check.py fixtures/stm32coreboard_final rules/rules_v0_final.json

    # 3. 再让模型增强报告 —— 不用带路径！自动找 reports/auto/ 下最新的 findings
    python tools/ai_report.py
    # （也可手动指定：python tools/ai_report.py reports/auto/xxx_findings.json）

没有 API key 时也能运行：会降级为「纯规则报告」，明确标注模型未接入，不会报错。
只用了 Python 自带库（urllib），不需要 pip install。
"""

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from urllib import request, error

ROOT = Path(__file__).resolve().parent.parent

# 各厂商的 OpenAI 兼容接口预设。换厂商只需改 LLM_PROVIDER 或用 custom 覆盖。
PROVIDERS = {
    "deepseek": {
        "base_url": "https://api.deepseek.com/chat/completions",
        "model": "deepseek-flash",
        "label": "DeepSeek deepseek-flash (V4.1)",
    },
    "qwen": {
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        "model": "qwen-plus",
        "label": "阿里通义千问 qwen-plus",
    },
    "minimax": {
        "base_url": "https://api.minimaxi.com/v1/chat/completions",
        "model": "MiniMax-Text-01",
        "label": "MiniMax MiniMax-Text-01",
    },
}

SEV_LABEL = {"high": "高", "medium": "中", "low": "低", "info": "信息"}


def build_prompt(data):
    """把结构化发现拼成给大模型的提示词。要求模型引用具体位号/网络，避免空谈。"""
    findings = data.get("findings", [])
    counts = data.get("counts", {})
    lines = [
        "你是一位资深的嵌入式硬件工程师，擅长投板前的原理图/DFM 审查。",
        "下面是一份由规则引擎（确定性检查）对一块 STM32F103 最小系统板输出的体检发现。",
        "请把它们整理成一份给硬件工程师看的审查报告。要求：\n",
        f"工程：{data.get('fixture','')}　元件 {data.get('components','?')} 个　网络 {data.get('nets','?')} 个",
        f"规则库版本：{data.get('rules_version','')}",
        f"统计：高 {counts.get('high',0)} / 中 {counts.get('medium',0)} / 低 {counts.get('low',0)} / 信息 {counts.get('info',0)}\n",
        "规则发现清单：",
    ]
    for i, f in enumerate(findings, 1):
        lines.append(
            f"{i}. [{SEV_LABEL.get(f.get('severity'),f.get('severity'))}] {f.get('rule')} "
            f"{f.get('title')} · 位置 {f.get('where')}\n"
            f"   现象：{f.get('detail')}\n"
            f"   规则建议：{f.get('suggest')}"
        )
    lines += [
        "\n请按以下结构输出（用中文，Markdown 格式）：",
        "1. **一句话结论**：这块板子现在能不能投板？最该先修的是什么？",
        "2. **问题逐条解读**：对每一条发现，用工程语言解释「为什么危险、什么场景下会翻车、具体怎么改」。必须引用上面的位号和网络名，不要泛泛而谈。",
        "3. **修复优先级**：给出按优先级排序的修复清单（先修什么、后修什么、哪些可以接受）。",
        "4. **规则之外**：基于你的器件知识，补充 1-3 个规则引擎可能没覆盖、但值得人工确认的隐患（如果没有就说没有，不要硬凑）。",
        "注意：只依据给定发现问题，不要虚构不存在的器件或网络。",
    ]
    return "\n".join(lines)


def call_model(prompt, provider_cfg, api_key, timeout=120):
    """调用 OpenAI 兼容的 chat/completions 接口，返回模型回复文本。"""
    payload = {
        "model": provider_cfg["model"],
        "messages": [
            {"role": "system", "content": "你是严谨的硬件工程审查助手，回答要具体、可核验、不虚构。"},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.3,
        "stream": False,
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = request.Request(
        provider_cfg["base_url"],
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"模型接口返回 HTTP {e.code}：{detail}") from e
    except error.URLError as e:
        raise RuntimeError(f"连接模型失败：{e.reason}（检查网络或 base_url）") from e

    try:
        return result["choices"][0]["message"]["content"]
    except (KeyError, IndexError) as e:
        raise RuntimeError(f"模型返回格式异常：{json.dumps(result, ensure_ascii=False)[:500]}") from e


def fallback_report(data):
    """没有 API key 时的降级报告：如实标注模型未接入，保证脚本可运行、不造假。"""
    findings = data.get("findings", [])
    counts = data.get("counts", {})
    lines = [
        "# 大模型增强报告（降级模式：未接入模型）", "",
        f"- 生成时间：{datetime.now():%Y-%m-%d %H:%M:%S}",
        f"- 工程：{data.get('fixture','')}",
        "- **状态：未检测到 API key，本次未调用大模型。以下是规则引擎的原始发现，非模型生成。**", "",
        "> 提示：设置环境变量 `LLM_API_KEY` 后重新运行，即可生成真正的模型增强报告。", "",
        f"规则统计：高 {counts.get('high',0)} / 中 {counts.get('medium',0)} / 低 {counts.get('low',0)} / 信息 {counts.get('info',0)}", "",
    ]
    for i, f in enumerate(findings, 1):
        lines.append(
            f"{i}. [{SEV_LABEL.get(f.get('severity'),f.get('severity'))}] {f.get('rule')} {f.get('title')} · {f.get('where')}\n"
            f"   - 现象：{f.get('detail')}\n   - 建议：{f.get('suggest')}"
        )
    return "\n".join(lines)


def find_latest_findings():
    """自动找 reports/auto/ 下最新的 *_findings.json，免去手抄路径的麻烦。"""
    auto_dir = ROOT / "reports" / "auto"
    if not auto_dir.exists():
        return None
    candidates = list(auto_dir.glob("*_findings.json"))
    if not candidates:
        return None
    # 按修改时间取最新的一份
    return max(candidates, key=lambda p: p.stat().st_mtime)


def main():
    # 不带参数：自动找最新的 findings 文件（推荐，避免手抄路径出错）
    if len(sys.argv) == 1:
        findings_path = find_latest_findings()
        if not findings_path:
            print("[错误] reports/auto/ 下没有找到 *_findings.json")
            print("请先运行：python tools/check.py fixtures/stm32coreboard_final rules/rules_v0_final.json")
            return 1
        print(f"[自动] 使用最新的结构化数据：{findings_path.name}")
    elif len(sys.argv) == 2:
        findings_path = Path(sys.argv[1])
        if not findings_path.is_absolute():
            findings_path = ROOT / findings_path
        if not findings_path.exists():
            print(f"找不到文件：{findings_path}")
            print("请先运行 check.py 生成 *_findings.json，或直接不带参数运行让脚本自动找。")
            return 1
    else:
        print(__doc__)
        return 1

    data = json.loads(findings_path.read_text(encoding="utf-8"))

    print("=" * 64)
    print("原理图医生 · 大模型增强报告")
    print("=" * 64)
    print(f"输入：{findings_path.name}")
    print(f"发现：高 {data['counts']['high']} / 中 {data['counts']['medium']} / "
          f"低 {data['counts']['low']} / 信息 {data['counts']['info']}")

    api_key = os.environ.get("LLM_API_KEY", "").strip()
    provider = os.environ.get("LLM_PROVIDER", "deepseek").strip().lower()

    if not api_key:
        print("\n[降级] 未检测到环境变量 LLM_API_KEY，本次不调用大模型。")
        print("       生成纯规则报告（明确标注未接模型，不造假）。")
        report = fallback_report(data)
        model_label = "未接入（降级模式）"
    else:
        # 选厂商预设；custom 允许完全用环境变量覆盖
        if provider == "custom":
            cfg = {
                "base_url": os.environ.get("LLM_BASE_URL", ""),
                "model": os.environ.get("LLM_MODEL", ""),
                "label": f"custom {os.environ.get('LLM_MODEL','')}",
            }
            if not cfg["base_url"] or not cfg["model"]:
                print("[错误] provider=custom 时必须设置 LLM_BASE_URL 和 LLM_MODEL")
                return 1
        elif provider in PROVIDERS:
            cfg = PROVIDERS[provider].copy()
            # 允许用环境变量覆盖 model，方便实测同一厂商的不同版本
            if os.environ.get("LLM_MODEL"):
                cfg["model"] = os.environ["LLM_MODEL"]
                cfg["label"] = f"{provider} {cfg['model']}"
        else:
            print(f"[错误] 未知 provider={provider}，可选：{', '.join(PROVIDERS)}、custom")
            return 1

        print(f"\n[模型] 厂商：{provider}  模型：{cfg['model']}")
        print("[模型] 正在调用接口，请稍候……")
        try:
            prompt = build_prompt(data)
            answer = call_model(prompt, cfg, api_key)
        except RuntimeError as e:
            print(f"[错误] {e}")
            print("       将生成降级报告。")
            report = fallback_report(data)
            model_label = f"{cfg['label']}（调用失败，已降级）"
        else:
            model_label = cfg["label"]
            report = "\n".join([
                "# 大模型增强报告", "",
                f"- 生成时间：{datetime.now():%Y-%m-%d %H:%M:%S}",
                f"- 工程：{data.get('fixture','')}",
                f"- **模型：{model_label}**",
                f"- 规则库：{data.get('rules_version','')}",
                "- 数据来源：规则引擎 check.py 的结构化发现（规则保证不漏报，模型负责解释与归并）", "",
                "---", "",
                answer, "",
            ])
            print("[模型] 调用成功。")

    out_dir = ROOT / "reports" / "auto"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    fixture = data.get("fixture", "unknown")
    out_file = out_dir / f"{stamp}_{fixture}_大模型增强.md"
    out_file.write_text(report, encoding="utf-8")
    print(f"\n[完成] 报告已写入：{out_file.relative_to(ROOT)}")
    print(f"[记录] 模型：{model_label}  ← 多模型实测时记下这一行")
    return 0


if __name__ == "__main__":
    sys.exit(main())

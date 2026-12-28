"""本科期末课程评估智能填充规则引擎（纯逻辑，无浏览器依赖，便于测试）。"""

from __future__ import annotations

import re
from dataclasses import dataclass

HOMEWORK_OPTION_CHOICES: tuple[str, ...] = (
    "1小时及以下",
    "1（不含）-2小时",
    "2（不含）-3小时",
    "3（不含）-4小时",
    "超过4小时",
)

TA_POLICY_CHOICES: tuple[tuple[str, str], ...] = (
    ("no_ta", "默认选「无助教」（不展开助教评价题）"),
    ("has_ta", "默认选「有助教」（自动展开并将助教题一并好评）"),
    ("skip", "暂不自动选（留空由我手动点选）"),
)


@dataclass(frozen=True)
class EvalFillConfig:
    """课程评估自动填充配置。"""

    homework_option: str = "1小时及以下"
    homework_text: str = "1h"
    comment_text: str = "非常好"
    ta_policy: str = "no_ta"  # no_ta | has_ta | skip
    auto_submit: bool = False


@dataclass(frozen=True)
class AnswerDecision:
    """单道题的填充决策。"""

    action: str  # select_index | select_indices | fill_text | skip
    index: int | None = None
    indices: tuple[int, ...] = ()
    text: str = ""
    chosen_label: str = ""
    note: str = ""
    may_reveal_more: bool = False


_HOMEWORK_STEM_RE = re.compile(
    r"(课后投入|课后学习|作业.*时间|每周.*时间|投入.*时间|学习.*时间)"
)
_TA_GATE_STEM_RE = re.compile(r"是否有助教")
_REVERSE_NEG_STEM_RE = re.compile(
    r"(是否存在|有没有).*(不良|不当|违规|违纪|问题|缺课|无故停课|敷衍|歧视)|"
    r"(负担|压力|作业量).*(是否)?过重"
)
_IMPROVEMENT_MULTI_RE = re.compile(r"(不足|缺点|存在.*问题|需要改进|亟待改善)")

# 正向选项优先级（按分值从高到低）
_EXACT_POSITIVE_SCORES: dict[str, int] = {
    "非常符合": 100,
    "非常满意": 100,
    "非常同意": 100,
    "完全符合": 100,
    "完全同意": 100,
    "非常赞同": 100,
    "非常好": 98,
    "很好": 96,
    "优秀": 95,
    "会": 94,
    "强烈推荐": 94,
    "推荐": 92,
    "是": 88,
    "比较符合": 80,
    "比较满意": 80,
    "同意": 78,
    "满意": 78,
    "符合": 78,
    "较好": 74,
    "好": 72,
}

_REVERSE_SAFE_EXACT: tuple[str, ...] = (
    "无",
    "没有",
    "否",
    "不存在",
    "从不",
    "非常不符合",
    "非常不同意",
    "完全不符合",
    "不太符合",
    "不同意",
)


def clean_stem(raw: str) -> str:
    """清理题干首部星号与多余空白。"""
    text = re.sub(r"\s+", " ", str(raw or "")).strip()
    return text.lstrip("*＊").strip()


def _normalize_opt(text: str) -> str:
    return re.sub(r"\s+", "", str(text or "")).strip()


def _extract_numeric_hours(text: str) -> str:
    m = re.search(r"\d+(?:\.\d+)?", text or "")
    return m.group(0) if m else "1"


def decide_radio_answer(
    stem: str,
    options: list[str],
    config: EvalFillConfig,
) -> AnswerDecision:
    """根据题干和选项列表，决定单选题应点选哪一项。"""
    norm_stem = clean_stem(stem)
    if not options:
        return AnswerDecision(action="skip", note="未找到可选单选项")

    norm_opts = [_normalize_opt(o) for o in options]

    # 1. 是否有助教（条件分叉题）
    if _TA_GATE_STEM_RE.search(norm_stem):
        if config.ta_policy == "skip":
            return AnswerDecision(action="skip", note="助教题按设置留空")
        target_kw = "有助教" if config.ta_policy == "has_ta" else "无助教"
        for idx, opt in enumerate(norm_opts):
            if target_kw in opt:
                return AnswerDecision(
                    action="select_index",
                    index=idx,
                    chosen_label=options[idx],
                    note="助教门控题",
                    may_reveal_more=(config.ta_policy == "has_ta"),
                )
        # 回退匹配“有/是”或“无/否”
        fallback_kws = ("有", "是") if config.ta_policy == "has_ta" else ("无", "否", "没有")
        for idx, opt in enumerate(norm_opts):
            if any(opt == kw or opt.startswith(kw) for kw in fallback_kws):
                return AnswerDecision(
                    action="select_index",
                    index=idx,
                    chosen_label=options[idx],
                    note="助教门控题",
                    may_reveal_more=(config.ta_policy == "has_ta"),
                )
        return AnswerDecision(action="skip", note="未识别助教选项")

    # 2. 课后作业 / 学习时长题（例如：超过4小时 / ... / 1小时及以下）
    if _HOMEWORK_STEM_RE.search(norm_stem):
        target_norm = _normalize_opt(config.homework_option)
        for idx, opt in enumerate(norm_opts):
            if opt == target_norm or target_norm in opt:
                return AnswerDecision(
                    action="select_index",
                    index=idx,
                    chosen_label=options[idx],
                    note="作业时长题",
                )
        # 模糊匹配 1h / 1小时以内 / 1小时及以下
        num = _extract_numeric_hours(config.homework_text or config.homework_option)
        for idx, opt in enumerate(norm_opts):
            if f"{num}小时及以下" in opt or f"{num}小时以内" in opt or f"{num}h" in opt.lower():
                return AnswerDecision(
                    action="select_index",
                    index=idx,
                    chosen_label=options[idx],
                    note="作业时长题（模糊匹配）",
                )
        # 若仍未匹配且有包含 "1" 和 "以下/以内" 的项
        for idx, opt in enumerate(norm_opts):
            if num in opt and ("以下" in opt or "以内" in opt or "少于" in opt):
                return AnswerDecision(
                    action="select_index",
                    index=idx,
                    chosen_label=options[idx],
                    note="作业时长题（兜底匹配）",
                )
        # 最保守：若选项看起来从高到低排列（首项含“超过/以上”），选最后一项
        if any(k in norm_opts[0] for k in ("超过", "以上", "大于")):
            last_idx = len(options) - 1
            return AnswerDecision(
                action="select_index",
                index=last_idx,
                chosen_label=options[last_idx],
                note="作业时长题（按最短时长）",
            )

    # 3. 反向/负向敏感是非题安全保护
    if _REVERSE_NEG_STEM_RE.search(norm_stem):
        for safe_label in _REVERSE_SAFE_EXACT:
            for idx, opt in enumerate(norm_opts):
                if opt == safe_label or opt.startswith(safe_label):
                    return AnswerDecision(
                        action="select_index",
                        index=idx,
                        chosen_label=options[idx],
                        note="检测到反向题，已保守选择正向安全项",
                    )
        return AnswerDecision(action="skip", note="检测到疑似反向题，请人工确认")

    # 4. 常规正向评分/推荐题：按精确正向词典打分
    best_idx: int | None = None
    best_score = -1
    for idx, opt in enumerate(norm_opts):
        score = _EXACT_POSITIVE_SCORES.get(opt, -1)
        if score < 0:
            # 含否定词的先排除
            if any(neg in opt for neg in ("不", "差", "无", "否", "较差", "很差")):
                score = -10
            elif any(pos in opt for pos in ("非常", "完全", "极", "很满意", "很符合", "高度")):
                score = 90
            elif any(pos in opt for pos in ("满意", "符合", "同意", "推荐", "优秀", "很好")):
                score = 75
        if score > best_score:
            best_score = score
            best_idx = idx

    if best_idx is not None and best_score >= 70:
        return AnswerDecision(
            action="select_index",
            index=best_idx,
            chosen_label=options[best_idx],
            note="正向好评",
        )

    # 5. 数字/字母打分选项（例如 5, 4, 3, 2, 1 或 A, B, C, D）
    numeric_vals: list[tuple[float, int]] = []
    for idx, opt in enumerate(norm_opts):
        m = re.fullmatch(r"(\d+(?:\.\d+)?)分?", opt)
        if m:
            numeric_vals.append((float(m.group(1)), idx))
    if len(numeric_vals) == len(norm_opts):
        numeric_vals.sort(key=lambda pair: pair[0], reverse=True)
        top_idx = numeric_vals[0][1]
        return AnswerDecision(
            action="select_index",
            index=top_idx,
            chosen_label=options[top_idx],
            note="按最高分值选择",
        )

    # 6. 兜底：若首项不含明显否定词，默认选首项（Element UI 评教表均为正向在前）
    if not any(neg in norm_opts[0] for neg in ("不", "差", "否")):
        return AnswerDecision(
            action="select_index",
            index=0,
            chosen_label=options[0],
            note="默认首项正向选择",
        )

    return AnswerDecision(action="skip", note="未能自动判定最佳选项，请人工确认")


def decide_text_answer(
    stem: str,
    config: EvalFillConfig,
    is_numeric: bool = False,
    unit_hint: str = "",
) -> AnswerDecision:
    """决定填空题/问答题/输入框的填充内容。"""
    norm_stem = clean_stem(stem)
    if _HOMEWORK_STEM_RE.search(norm_stem):
        if is_numeric or any(k in (unit_hint or "") for k in ("小时", "时", "h", "H")):
            val = _extract_numeric_hours(config.homework_text or config.homework_option)
            return AnswerDecision(
                action="fill_text",
                text=val,
                chosen_label=val,
                note="作业时长（数字框适配）",
            )
        val = (config.homework_text or "1h").strip()
        return AnswerDecision(
            action="fill_text",
            text=val,
            chosen_label=val,
            note="作业时长文本",
        )

    val = (config.comment_text or "非常好").strip()
    return AnswerDecision(
        action="fill_text",
        text=val,
        chosen_label=val,
        note="主观填空好评",
    )


def decide_checkbox_answers(
    stem: str,
    options: list[str],
    config: EvalFillConfig,
) -> AnswerDecision:
    """多选题兜底策略（当前模板暂无多选题，提前做健壮性保护）。"""
    del config
    if not options:
        return AnswerDecision(action="skip", note="无多选项")
    norm_stem = clean_stem(stem)
    norm_opts = [_normalize_opt(o) for o in options]

    if _IMPROVEMENT_MULTI_RE.search(norm_stem):
        for idx, opt in enumerate(norm_opts):
            if opt in ("无", "没有", "无不足", "无需改进"):
                return AnswerDecision(
                    action="select_indices",
                    indices=(idx,),
                    chosen_label=options[idx],
                    note="不足类多选选「无」",
                )
        return AnswerDecision(action="skip", note="不足类多选题跳过")

    chosen = [
        idx
        for idx, opt in enumerate(norm_opts)
        if not any(neg in opt for neg in ("不", "差", "其他", "无"))
    ]
    if chosen:
        picks = tuple(chosen[:2])
        label = " / ".join(options[i] for i in picks)
        return AnswerDecision(
            action="select_indices",
            indices=picks,
            chosen_label=label,
            note="多选正向项",
        )
    return AnswerDecision(action="skip", note="未识别正向多选项")

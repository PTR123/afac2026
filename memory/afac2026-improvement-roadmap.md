---
name: afac2026-improvement-roadmap
description: AFAC2026 金融长文本QA比赛的已实施和待实施改进路线图
metadata:
  type: project
---

AFAC2026 FinSight Agent 比赛系统（/Users/steveyu/afac2026）的改进路线。

**比赛要点**：100题金融长文本QA（5域×20题），题型 mcq/multi/tf；只用Qwen API；token预算5M；FinalScore = Accuracy × (0.7 + 0.3 × TokenScore)。官方baseline 16.62%准确率/353K tokens。

**数据链路（已验证合规）**：用户PDF(public_dataset_upload/raw) → raw_docs → pymupdf4llm解析 → chunks_enhanced.json → jieba关键词检索 → Qwen答题。

**已实施改进**（2026-06-16）：
1. qwen3.6-plus via OpenAI兼容端点 + enable_thinking=False（关键：thinking模型默认烧100-200推理token/调用）
2. U型prompt（问题+选项放开头结尾，证据放中间）— 利用LLM对上下文首尾的注意力
3. 多采样+多数投票（N_SAMPLES可配，token预算仅用<5%，富裕）
4. 多选题逐选项yes/no判断（解决单次调用只选1个的召回问题）
5. 跨文档证据多样性（多文档题每文档各取证quota）
6. jieba分词关键词提取（替代垃圾4字正则切片）
7. HTML文档处理（补全3个regulatory的csrc_xxxx.html）
8. 准确token计数（删除硬编码假数据，summary行真实汇总）

**待实施改进**（按ROI排序）：
- BM25评分升级（替代当前TF计数，更标准的检索即压缩）
- 高价值题自检：对低置信度答案二次验证

**计算题代码执行路由（已实现，但未采用为最终提交）**：
- 实现：`agent/calc.py`(safe_eval白名单算术) + `agent/llm.py:answer_calculation`(提取公式→Python计算→选匹配项) + 逃避选项护栏(选"无法确定"→回退直接答)
- 实测(2026-06-19)：9计算题中，calc有护栏版本与基线答案**100%一致**(0差异)，但多花~1% token。当前数据集无净收益，故最终提交用基线(qwen3.7-max无calc)。
- 价值场景：若实际测试集出现模型算错的精确计算题，该管线会发挥作用；保留为可用能力。

**合规红线（必须保持）**：纯关键词检索（无embedding）；只用Qwen做判断/答题；预处理只做文本切分（无语义摘要/FAQ/知识库）。

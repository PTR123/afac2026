# FinSight Agent 完整使用指南

## 🎯 系统概述

FinSight Agent 是一个轻量级金融长文档问答系统，专为 AFAC2026 比赛设计。核心特点是：

- **极简架构**：Keyword检索 + Qwen API答题
- **Token高效**：Top-K控制（k=3~5）
- **稳定输出**：逐选项判断（multi-choice）
- **Evidence约束**：基于证据，减少幻觉

## 🚀 快速开始

### 1. 环境准备

```bash
# 克隆项目
git clone <repo_url>
cd FinSightAgent

# 安装依赖
pip install -r requirements.txt

# 配置环境变量
cp .env.example .env
vim .env  # 添加你的 Qwen API Key
```

### 2. 数据准备

#### 文档数据（raw_docs/）

支持的格式：
- `.txt` - 纯文本文件
- `.pdf` - PDF文档（使用 PyPDF2 或 pdfplumber）

放置你的金融文档在 `raw_docs/` 目录：

```bash
raw_docs/
├── insurance_law.txt
├── insurance_regulation.txt
├── financial_report.pdf
└── ...
```

#### 题目数据（data/questions.json）

标准格式：

```json
[
  {
    "qid": "Q001",
    "question": "保险公司注册资本最低限额是多少亿元？",
    "option_A": "1亿元",
    "option_B": "2亿元",
    "option_C": "5亿元",
    "option_D": "10亿元",
    "type": "single",
    "doc_ids": ["insurance_law"]
  }
]
```

字段说明：
- `qid`: 题目ID（必须）
- `question`: 题目文本（必须）
- `option_A/B/C/D`: 选项内容（必须）
- `type`: `"single"`（单选）或 `"multi"`（多选）
- `doc_ids`: 可选，指定文档ID（缩小检索范围）

### 3. 构建Chunks

```bash
python script/build_data.py \
  --input raw_docs \
  --output processed_data/chunks.json \
  --chunk-size 500 \
  --overlap 100
```

参数：
- `--input`: 文档目录
- `--output`: 输出chunks文件
- `--chunk-size`: Chunk大小（默认500字符）
- `--overlap`: 重叠大小（默认100字符）

### 4. 运行系统

```bash
python script/run.py \
  --questions data/questions.json \
  --chunks processed_data/chunks.json \
  --top-k 3
```

参数：
- `--questions`: 题目文件
- `--chunks`: Chunks文件
- `--top-k`: 检索chunks数量（默认3）
- `--output-csv`: 输出CSV文件（默认answer.csv）
- `--output-evidence`: 输出证据文件（默认evidence.json）

### 5. 查看结果

#### answer.csv

```csv
qid,answer,prompt_tokens,completion_tokens,total_tokens
Q001,B,500,50,550
Q002,ABC,800,80,880
```

#### evidence.json

```json
{
  "Q001": {
    "chunks": ["保险公司的注册资本最低限额为人民币二亿元。"],
    "reasoning": "证据明确指出注册资本最低限额为二亿元",
    "answer": "B"
  }
}
```

## 🧪 测试系统

```bash
# 运行测试
pytest tests/ -v --cov=agent

# 测试覆盖率要求：80%+
```

测试覆盖：
- `test_llm.py` - Qwen API测试
- `test_retriever.py` - 检索器测试
- `test_solver.py` - 答题器测试
- `test_build_data.py` - 数据构建测试
- `test_export_csv.py` - 输出测试

## 🔧 核心模块详解

### 1. Qwen API Wrapper (agent/llm.py)

**核心功能**：
- `build_prompt()` - 构建高效prompt
- `call_api()` - 调用Qwen API，追踪token
- `judge_option()` - 逐选项判断（multi-choice关键）
- `answer_question()` - 答题主函数

**Token优化**：
- Prompt短（500-800 chars）
- Max_tokens限制（50-200）
- Judgment模式（单选项判断，节省token）

### 2. Keyword Retriever (agent/retriever.py)

**核心策略**：
- 关键词匹配（Chinese + numbers）
- 数字/比例优先（70%、8亿元等）
- Top-K限制（k=3~5）
- 无需embedding（降低复杂度）

**关键函数**：
- `extract_keywords()` - 提取关键词
- `score_chunk()` - Chunk评分
- `retrieve()` - 检索Top-K chunks

### 3. Solver (agent/solver.py)

**核心流程**：
- `parse_question()` - 解析题目
- `retrieve_evidence()` - 检索证据
- `answer_single_choice()` - 单选题答题
- `answer_multi_choice()` - 多选题答题（逐选项判断）
- `solve()` - 完整答题流程

**关键策略**：
- Multi-choice逐选项判断（提升稳定性）
- Evidence约束（减少幻觉）
- 错误处理（graceful degradation）

## 📊 性能优化

### Token控制策略

1. **Chunk数量控制**
   - Top-K = 3~5（默认3）
   - Evidence长度限制（500 chars/chunk）

2. **Prompt精简**
   - 规则明确（"必须基于证据"、"不允许猜测"）
   - 输出格式简洁（"仅输出答案字母"）

3. **API调用优化**
   - Single-choice: 一次调用
   - Multi-choice: 逐选项判断（每题约4次调用）

### 正确性提升策略

1. **Evidence约束**
   - 无证据时fallback（默认答案）
   - Evidence-based reasoning

2. **逐选项判断**
   - Multi-choice每选项独立判断
   - 减少整体幻觉

3. **Keyword强化**
   - 数字/比例优先
   - 公司名/法规名匹配

## 🎯 比赛策略

### A榜策略（MVP）

1. **Keyword Retrieval**
   - 简单快速
   - 覆盖基础检索需求

2. **Single-pass Answering**
   - 一次调用
   - Token高效

3. **Token控制**
   - Top-K=3
   - Prompt短

**目标**：
- 正确率 >70%
- Token <1000/question

### B榜策略（进阶）

1. **Option-by-option Judgment**
   - Multi-choice稳定性提升
   - 减少整体错误

2. **Number/Ratio强化**
   - 金融数字优先匹配
   - 70%、8亿元等关键信息

3. **Evidence.json**
   - 可追溯性
   - 加分项

4. **Domain Prompt**
   - 保险/法规/财报分类
   - 专业prompt优化

**目标**：
- 正确率 >85%
- Token <1500/question

## 🐛 常见问题

### 1. Qwen API调用失败

**原因**：
- API Key未配置
- API超时
- Token超额

**解决**：
```bash
# 检查.env
cat .env

# 增加timeout
export QWEN_API_TIMEOUT=60

# 减少top-k
python script/run.py --top-k 2
```

### 2. 检索无证据

**原因**：
- Chunk未构建
- Keyword不匹配
- Doc_ids过滤错误

**解决**：
```bash
# 重新构建chunks
python script/build_data.py --chunk-size 300

# 检查chunks.json
cat processed_data/chunks.json

# 不指定doc_ids（全文档检索）
```

### 3. Multi-choice错误率高

**原因**：
- 选项判断不准确
- Evidence不足
- Prompt不明确

**解决**：
```bash
# 增加top-k
python script/run.py --top-k 5

# 检查evidence.json
cat evidence.json
```

## 📈 后续优化方向

1. **Chunk Reranking**
   - 简单规则版（length + keyword density）
   - 无需embedding

2. **Domain Prompt**
   - Insurance / Regulation / Financial Report
   - 专业术语prompt

3. **Evidence Chain**
   - 多chunk拼接
   - 逻辑推理链

4. **Confidence Score**
   - 答案置信度
   - 低置信题目人工审查

## 🎯 测试数据说明

当前提供了测试数据：
- `data/questions.json` - 3个示例题目
- `raw_docs/insurance_law.txt` - 保险法示例文档
- `raw_docs/insurance_regulation.txt` - 偿付能力规定

测试题目覆盖：
- Q001: Single-choice（注册资本）
- Q002: Multi-choice（资金运用）
- Q003: Single-choice（偿付能力）

运行测试：

```bash
python script/build_data.py
python script/run.py
cat answer.csv
```

## 📞 支持

遇到问题：
1. 查看logs/目录
2. 运行pytest诊断
3. 检查.env配置
4. 验证文档格式

## 🏆 比赛提交

最终提交：
- `answer.csv` - 必须提交
- `evidence.json` - 加分项
- 代码仓库 - 评审要求

提交前检查：
```bash
# 运行测试
pytest tests/ -v

# 验证输出
cat answer.csv
wc -l answer.csv  # 检查题目数量

# 检查evidence
cat evidence.json
```

---

**祝比赛顺利！** 🎉
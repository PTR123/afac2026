# FinSight Agent - AFAC2026

A lightweight financial long-document QA system that retrieves evidence from multi-domain financial texts and answers questions using Qwen API with strict token efficiency.

## 🎯 System Overview

This is a **financial exam system + evidence retrieval + LLM answerer**, NOT a generic RAG system.

### Core Objectives
1. Find evidence from long financial documents
2. Judge options (single/multi-choice)
3. Control token costs
4. Output standard `answer.csv`

## 🧱 Architecture

```
FinSightAgent/
│
├── agent/
│   ├── llm.py              # Qwen API wrapper
│   ├── retriever.py       # Retrieval logic (keyword-based)
│   ├── solver.py          # Answer logic (core)
│
├── script/
│   ├── run.py             # Main entry
│   ├── build_data.py      # Chunk processing
│   ├── export_csv.py      # Output generation
│
├── processed_data/
│   ├── chunks.json        # Chunked documents
│
├── data/
│   ├── questions.json     # Input questions
│
├── raw_docs/
│   ├── *.pdf/*.txt        # Raw documents
│
├── answer.csv             # Final output
├── evidence.json          # Evidence records
└── README.md
```

## 🔄 Core Flow

```
Question Input
    ↓
Parse question + options
    ↓
Keyword retrieval (chunks)
    ↓
Top-K evidence
    ↓
Qwen option-by-option judgment
    ↓
Generate answer
    ↓
Write CSV + evidence
```

## ⚙️ Setup

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure Environment

```bash
cp .env.example .env
# Edit .env with your Qwen API key
```

### 3. Prepare Data

Place documents in `raw_docs/` (PDF/txt)
Place questions in `data/questions.json`

### 4. Build Chunks

```bash
python script/build_data.py
```

### 5. Run System

```bash
python script/run.py
```

## 🎯 Core Strategies

### MVP Strategy (A-Board)
- Keyword retrieval
- Chunk + prompt QA
- Single-pass answer

### Advanced Strategy (B-Board)
1. **Option-by-option judgment** (critical for stability)
2. **Number/ratio-enhanced retrieval** (70%, 8亿, etc.)
3. **Evidence-constrained output** (reduce hallucination)
4. **Top-K control** (k=3~5 for token optimization)

## 💰 Token Optimization Rules

- Limit chunk count (k=3~5)
- No redundant LLM calls
- Short prompts
- Evidence-first reasoning

## 🧪 Prompt Template

```
你是金融考试系统，只能基于证据回答。

证据：
{chunks}

问题：
{question}

选项：
{options}

规则：
- 必须基于证据
- 不允许猜测
- 多选题按字母排序

输出：
仅输出答案字母
```

## 📊 Output Format

### answer.csv

```csv
qid,answer,prompt_tokens,completion_tokens,total_tokens
Q001,A,500,50,550
Q002,ABC,800,80,880
```

### evidence.json

```json
{
  "Q001": {
    "chunks": ["chunk1...", "chunk2..."],
    "reasoning": "..."
  }
}
```

## 🚀 Development Roadmap

### Phase 1: MVP (Current)
- ✅ Document chunking
- ✅ Keyword retrieval
- ✅ Qwen API answering
- ✅ CSV output

### Phase 2: Advanced Features
- Evidence.json generation
- Option-by-option reasoning
- Chunk reranking
- Domain-specific prompts

## 📝 Testing

```bash
pytest tests/ -v --cov=agent
```

## 🎯 Performance Targets

- Correctness: >70% (A-Board)
- Token Efficiency: <1000 tokens per question
- Stability: No crashes, clear error messages

## 📖 License

MIT

## 🤝 Contributing

This is a competition project. See AFAC2026 official rules.
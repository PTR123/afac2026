# 🚀 FinSight Agent 快速启动指南

## 一句话启动

```bash
bash quick_start.sh
```

或使用Makefile：

```bash
make all
```

## 详细步骤

### 1️⃣ 安装依赖（首次运行）

```bash
make install
```

### 2️⃣ 配置环境（首次运行）

```bash
make setup-env
vim .env  # 添加你的Qwen API Key
```

### 3️⃣ 构建Chunks

```bash
make build
```

### 4️⃣ 运行系统

```bash
make run
```

### 5️⃣ 检查结果

```bash
make check-results
```

### 6️⃣ 运行测试（可选）

```bash
make test
```

## 快速命令列表

| 命令 | 功能 | 时间 |
|------|------|------|
| `make all` | Clean + Build + Run | ~5分钟 |
| `make quick-start` | 快速启动脚本 | ~5分钟 |
| `make test` | pytest + coverage | ~2分钟 |
| `make check-results` | 查看结果 | ~10秒 |

## 核心文件

### 输入文件

- `raw_docs/*.txt/*.pdf` - 文档数据
- `data/questions.json` - 题目数据

### 输出文件

- `answer.csv` - 答案输出（提交必需）
- `evidence.json` - 证据记录（加分项）
- `processed_data/chunks.json` - 切分数据

## 测试数据

已提供示例数据：

```bash
# 示例文档
raw_docs/insurance_law.txt          # 保险法
raw_docs/insurance_regulation.txt   # 偿付能力规定

# 示例题目
data/questions.json                 # 3个示例题目
```

运行测试：

```bash
make build  # 构建chunks
make run    # 运行系统
make check-results  # 查看结果
```

预期输出：

```csv
qid,answer,prompt_tokens,completion_tokens,total_tokens
Q001,B,500,50,550
Q002,ABC,800,80,880
Q003,A,600,60,660
```

## 下一步

1. **准备真实数据** - 放置比赛文档和题目
2. **配置API** - 确保.env中QWEN_API_KEY正确
3. **运行系统** - `make all`
4. **检查结果** - `make check-results`
5. **提交比赛** - answer.csv + evidence.json

## 常见问题

### Q: Qwen API调用失败？

**解决**:
```bash
cat .env  # 检查API Key配置
```

### Q: 检索无证据？

**解决**:
```bash
ls processed_data/chunks.json  # 检查chunks是否生成
make build  # 重新构建
```

### Q: Token超标？

**解决**:
```bash
python script/run.py --top-k 2  # 减少top_k
```

## 文档支持

- `README.md` - 项目说明（英文）
- `USAGE.md` - 详细使用指南（中文）
- `DELIVERY.md` - 项目交付清单

---

**项目状态**: ✅ MVP完成，可直接运行

**下一步**: 准备真实数据，运行系统，提交比赛

**祝比赛顺利！** 🏆
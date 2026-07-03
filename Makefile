.PHONY: all clean build run test help

# Default target
all: clean build run

# Clean generated files
clean:
	@echo "🧹 Cleaning generated files..."
	rm -f answer.csv evidence.json
	rm -rf processed_data/*.json
	rm -f logs/*.log
	@echo "✅ Cleaned"

# Build chunks
build:
	@echo "📦 Building chunks..."
	python script/build_data.py --input raw_docs --output processed_data/chunks.json
	@echo "✅ Chunks built"

# Run QA system
run:
	@echo "🚀 Running QA system..."
	python script/run.py --questions data/questions.json --chunks processed_data/chunks.json
	@echo "✅ System run completed"

# Run tests
test:
	@echo "🧪 Running tests..."
	pytest tests/ -v --cov=agent --cov=script --cov-report=term-missing --cov-fail-under=80
	@echo "✅ Tests passed"

# Quick start
quick-start:
	@echo "🚀 Quick start..."
	bash quick_start.sh

# Install dependencies
install:
	@echo "📦 Installing dependencies..."
	pip install -r requirements.txt
	@echo "✅ Dependencies installed"

# Setup environment
setup-env:
	@echo "⚙️  Setting up environment..."
	cp .env.example .env
	@echo "📝 Please edit .env with your Qwen API key"

# Check results
check-results:
	@echo "📊 Checking results..."
	@echo "=== answer.csv ==="
	cat answer.csv
	@echo "\n=== Token efficiency ==="
	@awk -F',' 'NR>1 {sum+=$5; count++} END {print "Avg tokens:", sum/count}' answer.csv
	@echo "\n=== evidence.json ==="
	cat evidence.json

# View logs
logs:
	@echo "📋 Viewing logs..."
	tail -f logs/run.log

# Help
help:
	@echo "FinSight Agent - Makefile Commands"
	@echo "===================================="
	@echo "all          - Clean + build + run (default)"
	@echo "clean        - Clean generated files"
	@echo "build        - Build chunks from documents"
	@echo "run          - Run QA system"
	@echo "test         - Run pytest with coverage"
	@echo "quick-start  - Run quick_start.sh"
	@echo "install      - Install dependencies"
	@echo "setup-env    - Setup .env file"
	@echo "check-results- Check answer.csv and evidence.json"
	@echo "logs         - View live logs"
	@echo "help         - Show this help message"
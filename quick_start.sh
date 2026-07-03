#!/bin/bash

# FinSight Agent Quick Start Script

echo "🚀 FinSight Agent Quick Start"
echo "=============================="

# Check Python version
echo "✓ Checking Python version..."
python_version=$(python3 --version 2>&1)
if [[ $? -ne 0 ]]; then
    echo "❌ Python 3 not found. Please install Python 3.10+"
    exit 1
fi
echo "  $python_version"

# Install dependencies
echo "✓ Installing dependencies..."
pip3 install -q -r requirements.txt
if [[ $? -ne 0 ]]; then
    echo "❌ Failed to install dependencies"
    exit 1
fi
echo "  Dependencies installed"

# Check .env file
echo "✓ Checking .env configuration..."
if [ ! -f ".env" ]; then
    echo "⚠️  .env file not found"
    echo "  Creating from template..."
    cp .env.example .env
    echo "  📝 Please edit .env with your Qwen API key"
    echo "  Run: vim .env or nano .env"
    exit 0
else
    echo "  .env file exists"
fi

# Build chunks
echo "✓ Building chunks from documents..."
python3 script/build_data.py --input raw_docs --output processed_data/chunks.json
if [[ $? -ne 0 ]]; then
    echo "❌ Failed to build chunks"
    exit 1
fi
echo "  Chunks created"

# Run system
echo "✓ Running QA system..."
python3 script/run.py --questions data/questions.json --chunks processed_data/chunks.json
if [[ $? -ne 0 ]]; then
    echo "❌ Failed to run system"
    exit 1
fi

echo ""
echo "✅ Pipeline completed successfully!"
echo "📊 Results:"
echo "  - answer.csv"
echo "  - evidence.json"
echo ""
echo "📈 Next steps:"
echo "  1. Review answer.csv"
echo "  2. Check evidence.json"
echo "  3. Run tests: pytest tests/ -v"
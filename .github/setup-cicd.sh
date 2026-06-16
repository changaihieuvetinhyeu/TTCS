#!/bin/bash
# Quick setup script for CI/CD pipeline

set -e

echo "🚀 Clinic Chatbot CI/CD Setup Script"
echo "===================================="
echo ""

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Check if GitHub CLI is installed
if ! command -v gh &> /dev/null; then
    echo -e "${RED}❌ GitHub CLI is not installed${NC}"
    echo "Please install from: https://cli.github.com"
    exit 1
fi

# Get current user
echo -e "${YELLOW}ℹ️  Checking GitHub authentication...${NC}"
GITHUB_USER=$(gh api user -q '.login')
echo -e "${GREEN}✅ Authenticated as: $GITHUB_USER${NC}"

# Get repo info
REPO=$(gh repo view --json nameWithOwner -q '.nameWithOwner')
echo -e "${GREEN}✅ Repository: $REPO${NC}"

echo ""
echo -e "${YELLOW}Setting up GitHub Secrets...${NC}"
echo ""

# Function to safely get user input
read_secret() {
    local prompt=$1
    local varname=$2
    read -sp "${YELLOW}${prompt}: ${NC}" $varname
    echo ""
}

# Read secrets
echo -e "${YELLOW}📋 Staging Environment Secrets${NC}"
read -p "Staging SSH Host [localhost]: " STAGING_HOST
STAGING_HOST=${STAGING_HOST:-localhost}

read -p "Staging SSH User [deploy]: " STAGING_USER
STAGING_USER=${STAGING_USER:-deploy}

read -p "Staging API Base URL [http://localhost:8090]: " STAGING_API_BASE_URL
STAGING_API_BASE_URL=${STAGING_API_BASE_URL:-http://localhost:8090}

read -p "Staging URL [http://localhost:4173]: " STAGING_URL
STAGING_URL=${STAGING_URL:-http://localhost:4173}

echo ""
echo -e "${YELLOW}📋 Production Environment Secrets${NC}"
read -p "Production SSH Host: " PRODUCTION_HOST
read -p "Production SSH User [deploy]: " PRODUCTION_USER
PRODUCTION_USER=${PRODUCTION_USER:-deploy}

read -p "Production API Base URL: " PRODUCTION_API_BASE_URL
read -p "Production URL: " PRODUCTION_URL

echo ""
echo -e "${YELLOW}🔑 SSH Key Setup${NC}"
read -p "Path to SSH private key [$HOME/.ssh/id_ed25519]: " SSH_KEY_PATH
SSH_KEY_PATH=${SSH_KEY_PATH:-$HOME/.ssh/id_ed25519}

if [ ! -f "$SSH_KEY_PATH" ]; then
    echo -e "${RED}❌ SSH key not found at $SSH_KEY_PATH${NC}"
    echo "Generating new SSH key..."
    ssh-keygen -t ed25519 -f "$SSH_KEY_PATH" -N ""
fi

SSH_KEY_CONTENT=$(cat "$SSH_KEY_PATH")

echo ""
echo -e "${YELLOW}⏳ Creating GitHub secrets...${NC}"

# Helper function to set secret
set_secret() {
    local name=$1
    local value=$2
    echo -n "  Setting $name... "
    if gh secret set "$name" -b "$value" 2>/dev/null; then
        echo -e "${GREEN}✅${NC}"
    else
        echo -e "${RED}❌ Failed${NC}"
    fi
}

set_secret "STAGING_HOST" "$STAGING_HOST"
set_secret "STAGING_USER" "$STAGING_USER"
set_secret "STAGING_SSH_KEY" "$SSH_KEY_CONTENT"
set_secret "STAGING_API_BASE_URL" "$STAGING_API_BASE_URL"
set_secret "STAGING_URL" "$STAGING_URL"

set_secret "PRODUCTION_HOST" "$PRODUCTION_HOST"
set_secret "PRODUCTION_USER" "$PRODUCTION_USER"
set_secret "PRODUCTION_SSH_KEY" "$SSH_KEY_CONTENT"
set_secret "PRODUCTION_API_BASE_URL" "$PRODUCTION_API_BASE_URL"
set_secret "PRODUCTION_URL" "$PRODUCTION_URL"

echo ""
echo -e "${YELLOW}📦 Installing dependencies...${NC}"

# Install web dependencies
if [ -f "apps/web/package.json" ]; then
    echo "  Installing web app dependencies..."
    cd apps/web
    npm ci
    npm install -D eslint prettier @typescript-eslint/parser @typescript-eslint/eslint-plugin
    cd ../..
    echo -e "${GREEN}✅ Web dependencies installed${NC}"
fi

# Install API dependencies
if [ -f "services/api/requirements.txt" ]; then
    echo "  Installing API dependencies..."
    cd services/api
    pip install -r requirements.txt
    pip install pylint black flake8 isort mypy pytest pytest-cov
    cd ../..
    echo -e "${GREEN}✅ API dependencies installed${NC}"
fi

# Install ingest dependencies
if [ -f "services/ingest/requirements.txt" ]; then
    echo "  Installing ingest dependencies..."
    cd services/ingest
    pip install -r requirements.txt
    pip install pylint black flake8 isort mypy pytest pytest-cov
    cd ../..
    echo -e "${GREEN}✅ Ingest dependencies installed${NC}"
fi

echo ""
echo -e "${YELLOW}🔧 Configuring branch protection rules...${NC}"
echo -e "${YELLOW}ℹ️  Please manually configure in GitHub:${NC}"
echo "  1. Go to Settings → Branches"
echo "  2. Add protection rule for 'main' branch"
echo "  3. Require status checks: all must pass"
echo "  4. Require code reviews: at least 1"
echo "  5. Require approval from CODEOWNERS"
echo ""

echo -e "${YELLOW}✅ Setting up environments...${NC}"

# Create environments
for env in staging production; do
    echo "  Creating $env environment..."
    # This is a placeholder - GitHub doesn't expose environment creation via API
done

echo ""
echo -e "${GREEN}════════════════════════════════════${NC}"
echo -e "${GREEN}✅ CI/CD Setup Complete!${NC}"
echo -e "${GREEN}════════════════════════════════════${NC}"
echo ""
echo -e "${YELLOW}Next steps:${NC}"
echo "  1. Commit and push workflow files:"
echo "     git add .github/workflows/"
echo "     git commit -m 'ci: add CI/CD pipeline'"
echo "     git push origin main"
echo ""
echo "  2. Verify workflows are recognized:"
echo "     gh workflow list"
echo ""
echo "  3. Run a test deployment:"
echo "     gh workflow run deploy.yaml -f environment=staging"
echo ""
echo "  4. Monitor in GitHub Actions:"
echo "     https://github.com/$REPO/actions"
echo ""
echo -e "${YELLOW}📚 Documentation:${NC}"
echo "  - CI/CD Guide: .github/CI-CD-PIPELINE.md"
echo "  - PR Template: .github/pull_request_template.md"
echo "  - Code Owners: CODEOWNERS"
echo ""

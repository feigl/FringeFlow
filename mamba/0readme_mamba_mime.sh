#!/bin/zsh

# --- Configuration ---
SOURCE_ENV="mime"
TARGET_ENV="mime2"
REPO_URL="https://github.com/username/repository.git" # Replace with your repo
STABLE_TAG="v1.0.0"                                  # Replace with your version/tag
TARGET_DIR="$HOME/Developer/my_project"

echo "🚀 Starting migration to $TARGET_ENV..."

# 1. Ensure Homebrew is installed (standard for new Macs)
if ! command -v brew &> /dev/null; then
    echo "🎁 Installing Homebrew..."
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
fi

# 2. Recreate Mamba Environment
echo "🧪 Recreating environment..."
if mamba env export -n $SOURCE_ENV > env_backup.yaml; then
    mamba env create -n $TARGET_ENV -f env_backup.yaml
    rm env_backup.yaml
else
    echo "❌ Error: Could not find source environment '$SOURCE_ENV'."
    exit 1
fi

# 3. Ensure Git is installed
if ! command -v git &> /dev/null; then
    echo "🔧 Installing Git via Homebrew..."
    brew install git
fi

# 4. Clone stable version of the Repository
echo "📂 Cloning stable version ($STABLE_TAG)..."
mkdir -p $(dirname "$TARGET_DIR")

# We use --branch with --single-branch to get ONLY the stable tag history (faster)
git clone --branch "$STABLE_TAG" --single-branch "$REPO_URL" "$TARGET_DIR"

if [ $? -eq 0 ]; then
    echo "✅ Setup Complete!"
    echo "------------------------------------------------"
    echo "Environment:  $TARGET_ENV"
    echo "Location:     $TARGET_DIR"
    echo "Version:      $STABLE_TAG"
    echo "------------------------------------------------"
    echo "Run 'mamba activate $TARGET_ENV' to begin."
else
    echo "❌ Failed to clone repository."
    exit 1
fi
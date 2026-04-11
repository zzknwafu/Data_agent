#!/bin/bash
# Start the Data Agent web dashboard

# Get the directory of this script
DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"

# Create outputs directory if it doesn't exist
OUTPUTS_DIR="$(dirname "$DIR")/outputs"
mkdir -p "$OUTPUTS_DIR"

# Install Flask if not installed
pip3 install -q flask --break-system-packages

echo "Starting Data Agent dashboard..."
echo "Output directory: $OUTPUTS_DIR"
echo ""
echo "After starting, open http://localhost:5000 in your browser"
echo ""

cd "$DIR" && python3 app.py

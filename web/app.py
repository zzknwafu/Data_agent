#!/usr/bin/env python3
"""
Web dashboard for viewing daily Data Agent attribution analysis results.
Supports CSV upload → automatic analysis → display results.
"""

import os
import json
import sys
import subprocess
from datetime import datetime
from flask import Flask, request, jsonify, render_template
from pathlib import Path

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

app = Flask(__name__,
            template_folder='templates',
            static_folder='static')

# Directories
BASE_DIR = Path(__file__).parent.parent
RESULTS_DIR = BASE_DIR / 'outputs'
UPLOADS_DIR = BASE_DIR / 'uploads'

# Create directories
RESULTS_DIR.mkdir(exist_ok=True, parents=True)
UPLOADS_DIR.mkdir(exist_ok=True, parents=True)

def get_result_files():
    """Get all JSON result files sorted by date descending."""
    if not RESULTS_DIR.exists():
        return []

    result_files = []
    for file in RESULTS_DIR.glob('*.json'):
        if file.name.endswith('.json') and not file.name.endswith('_trace.json'):
            try:
                stat = file.stat()
                result_files.append({
                    'filename': file.name,
                    'date': file.stem.split('_')[-1] if '_' in file.stem else file.stem,
                    'modified': datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M'),
                    'size': round(stat.st_size / 1024, 1)
                })
            except:
                continue

    # Sort by date descending
    result_files.sort(key=lambda x: x['date'], reverse=True)
    return result_files

def read_result_file(filename):
    """Read and parse a result file."""
    file_path = RESULTS_DIR / filename
    if not file_path.exists():
        return None

    with open(file_path, 'r', encoding='utf-8') as f:
        return json.load(f)

@app.route('/')
def index():
    """Main dashboard page."""
    return render_template('index.html')

@app.route('/api/results')
def list_results():
    """List all available analysis results."""
    return jsonify(get_result_files())

@app.route('/api/result/<filename>')
def get_result(filename):
    """Get a specific analysis result."""
    data = read_result_file(filename)
    if data is None:
        return jsonify({'error': 'Result not found'}), 404
    return jsonify(data)

@app.route('/api/latest')
def get_latest():
    """Get the latest analysis result."""
    results = get_result_files()
    if not results:
        return jsonify({'error': 'No results found'}), 404

    return get_result(results[0]['filename'])

@app.route('/api/upload', methods=['POST'])
def upload_csv():
    """Upload CSV file and run analysis."""
    if 'file' not in request.files:
        return jsonify({'error': 'No file uploaded'}), 400

    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'No file selected'}), 400

    if not file.filename.endswith('.csv'):
        return jsonify({'error': 'Only CSV files are allowed'}), 400

    # Get target date from request or extract from filename
    target_date = request.form.get('target_date')
    if not target_date:
        # Try to extract YYYY-MM-DD from filename
        import re
        date_match = re.search(r'(\d{4}-\d{2}-\d{2})', file.filename)
        if date_match:
            target_date = date_match.group(1)
        else:
            target_date = datetime.now().strftime('%Y-%m-%d')

    # Save uploaded file
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    safe_filename = f"{timestamp}_{file.filename}"
    csv_path = UPLOADS_DIR / safe_filename
    file.save(csv_path)

    # Prepare output paths
    output_filename = f"result_{target_date}.json"
    output_json = RESULTS_DIR / output_filename
    output_trace = RESULTS_DIR / f"trace_{target_date}.json"

    # Run the agent team analysis
    try:
        # Get environment variables for model, use default if not set
        api_key = os.environ.get('OPENAI_API_KEY') or "c682da6e59f64c1895009070d379e63f.d1vIG9pekW9KGoZO"
        base_url = os.environ.get('OPENAI_BASE_URL') or "https://open.bigmodel.cn/api/paas/v4"
        model = os.environ.get('OPENAI_MODEL') or "glm-4"

        # Prepare environment for subprocess
        env = os.environ.copy()
        env['OPENAI_API_KEY'] = api_key
        env['OPENAI_BASE_URL'] = base_url
        env['OPENAI_MODEL'] = model

        cmd = [
            sys.executable,
            str(BASE_DIR / 'run_agent_team.py'),
            '--csv', str(csv_path),
            '--target-date', target_date,
            '--output-json', str(output_json),
            '--output-trace', str(output_trace)
        ]

        result = subprocess.run(cmd, capture_output=True, text=True, env=env)

        if result.returncode != 0:
            return jsonify({
                'error': 'Analysis failed',
                'stderr': result.stderr,
                'stdout': result.stdout
            }), 500

        # Read the result
        with open(output_json, 'r', encoding='utf-8') as f:
            final_result = json.load(f)

        return jsonify({
            'success': True,
            'message': 'Analysis completed',
            'result': final_result,
            'output_file': output_filename,
            'target_date': target_date
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/delete/<filename>', methods=['DELETE'])
def delete_result(filename):
    """Delete a result file."""
    try:
        result_path = RESULTS_DIR / filename
        if result_path.exists():
            result_path.unlink()

        # Also delete trace file
        trace_path = RESULTS_DIR / f"trace_{filename.split('_', 1)[1]}"
        if trace_path.exists():
            trace_path.unlink()

        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    debug = os.environ.get('DEBUG', 'True').lower() == 'true'
    app.run(host='0.0.0.0', port=port, debug=debug)

# Contributing to MomentSort

Thank you for contributing to MomentSort!

## Development Setup

1. Clone the repository and create a Python 3.11+ virtual environment:
   ```bash
   python -m venv .venv
   # Windows:
   .venv\Scripts\activate
   # macOS / Linux:
   source .venv/bin/activate
   ```
2. Install development dependencies:
   ```bash
   pip install -e ".[dev]"
   ```
3. Run tests:
   ```bash
   pytest -v
   ```
4. Launch the app:
   ```bash
   python -m momentsort
   ```

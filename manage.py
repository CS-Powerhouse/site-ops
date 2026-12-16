import os
import sys

# Ensure the root of the project is in Python's path so we can import src
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.cli.runner import CLIApp

# A page's text can hold characters Windows' default console encoding cannot print (an em dash in an
# About page crashed the preview-vs-live comparison). Print as UTF-8, and replace what still cannot be.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

if __name__ == "__main__":
    CLIApp.main()

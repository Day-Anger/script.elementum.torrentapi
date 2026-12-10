# src/main.py
"""Entry point. Elementum calls the four callbacks; running the plugin directly is a
user error, and saying so is the only thing this file can do about it."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import jackett

if __name__ == "__main__":
    jackett.main(sys.argv[1:])

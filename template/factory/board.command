#!/bin/sh
# Double-click it: starts the factory's board on this computer and opens its page.
# Close the window it opens to stop the board; sessions it started carry on.
cd "$(dirname "$0")/.." && exec python3 factory/serve.py --open

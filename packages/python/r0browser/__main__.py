"""Allow the manager to be started with ``python -m r0browser``."""

from .cli import main

if __name__ == '__main__':
    raise SystemExit(main())

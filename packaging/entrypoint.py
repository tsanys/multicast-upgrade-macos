"""PyInstaller entry point (absolute import works in a frozen executable)."""

from multicast_upgrade.cli import main

if __name__ == "__main__":
    raise SystemExit(main())

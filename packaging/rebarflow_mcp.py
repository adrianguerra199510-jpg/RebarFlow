"""Lanzador de ``RebarFlow-MCP.exe``: el servidor MCP que Claude Desktop arranca para usar RebarFlow.

No se abre a mano: el botón «Claude» de RebarFlow lo registra en Claude Desktop, que lo inicia por stdio.
"""

from mcp_server.server import main

if __name__ == "__main__":
    main()

# MEMORY.md — oracle-mcp

## Décisions
- [2026-11-28] Conception : connections PER-CALL (user/pass/host/service en args d'outils) plutôt qu'`ORACLE_CONNECTION_STRING` figée au démarrage — l'utilisateur veut que le LLM choisisse la base à l'exécution.
- [2026-11-28] Driver `oracledb` thin mode (pur Python) — zéro Oracle Client/Instant Client à installer.
- [2026-11-28] Pinned `mcp>=1.0,<2` — la 2.x renomme `FastMCP` → `MCPServer` et change l'API.
- [2026-11-28] Transport `streamable-http` + `stateless_http=True` — safe derrière LB/reverse proxy, pas de session côté serveur.
- [2026-11-28] Auth Bearer via wrapper ASGI (`MCP_TOKEN`, tokens séparés par virgules, comparaison constant-time) — même convention que mcp-scraping.
- [2026-11-28] Wrapper userland `run.sh` (start/stop/restart/status/logs/install) + `install.sh` — même pattern que `Digit-al/web-scrap` (mcp-scraping).

## Écueils
- [2026-11-28] `pip install mcp` tire la 2.x → `ModuleNotFoundError: mcp.server.fastmcp` → cause : API renommée en 2.0 → solution : `mcp<2` (1.30.0 testé).
- [2026-11-28] Headers ASGI sont des paires `(bytes, bytes)` → `k.lower()` sur un bytes ne produit pas la clé string → le lookup `"authorization"` échouait toujours (tous les tokens → 401) → solution : `k.decode("latin1").lower()`.
- [2026-11-28] `pkill -f "oracle_ro_mcp.py http"` tue aussi le shell courant (pattern match sur sa propre commande) → solution : kill par PID (scan /proc) ou changer de port.
- [2026-11-28] Sur la VM de dev, le port 8000 est déjà occupé par un autre namespace → tester sur 8080.

## État de la tâche
- Objectif : MCP Oracle read-only, HTTP, LLM passe les creds par appel, wrapper userland, poussé sur GitHub comme mcp-scraping.
- Fait : serveur (4 outils, testé : initialize/tools/list/bearer 401/200), run.sh + install.sh testés (start/status/stop), README/.env.example/.gitignore/requirements.
- Prochain : `git init` + push vers GitHub (repo `oracle-mcp`, compte Digit-al).

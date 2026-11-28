# oracle-mcp — serveur MCP Oracle read-only (HTTP)

Serveur **MCP** (Model Context Protocol) au transport **streamable HTTP** pour
accéder en **lecture seule** à des bases **Oracle Database** (11g → 23ai).

Contrairement aux MCP Oracle classiques (qui figent la connexion à l'env var
`ORACLE_CONNECTION_STRING` au démarrage), **chaque outil reçoit
`user`, `password`, `host`, `port`, `service` en arguments** : un seul serveur
peut atteindre n'importe quelle base, et c'est le LLM qui fournit les
coordonnées à chaque appel.

## Outils exposés

| Outil | Description |
|---|---|
| `run_query(sql, user, password, host, service, port, row_limit)` | Exécute une requête `SELECT` / `WITH ... SELECT`. Renvoie colonnes + lignes (JSON), plafond 1000 lignes. |
| `list_tables(user, password, host, service, schema?, name_like?)` | Liste les tables visibles (`ALL_TABLES`), filtre par propriétaire et motif. |
| `describe_table(table, user, password, host, service, schema?)` | Colonnes, types, nullabilité + clé primaire d'une table. |
| `db_info(user, password, host, service, port)` | Vérifie la connexion, renvoie version Oracle et utilisateur courant. |

Lecture seule appliquée en 2 couches :

1. **Côté MCP** : une seule instruction, `SELECT`/`WITH` uniquement, mots-clés
   DML/DDL/`FOR UPDATE` rejetés, plafonds de lignes.
2. **Côté base (recommandé)** : compte Oracle dédié peu privilégier
   (`CREATE SESSION` + `SELECT` sur les schémas nécessaires +
   `SELECT ANY DICTIONARY` pour les outils de métadonnées).

> ⚠️ Les identifiants transitent dans les arguments d'outils (contexte du
> LLM) : utilisez des comptes à faible impact et ne laissez pas de
> privilèges DML/DDL aux comptes exposés.

## Configuration (variables d'environnement)

| Variable | Défaut | Rôle |
|---|---|---|
| `MCP_HOST` | `0.0.0.0` | Bind du serveur |
| `MCP_PORT` | `8000` | Port du serveur |
| `MCP_TOKEN` | *(vide = sans auth)* | Token(s) Bearer séparés par des virgules ; si défini, le client doit envoyer `Authorization: Bearer <token>` |

## Installation userland (venv, sans root ni systemd)

```bash
./install.sh            # venv + .env + logs/  (option : ./install.sh --cron)
./run.sh start          # démarre en arrière-plan (nohup)
./run.sh status         # statut + probe de l'endpoint
./run.sh stop           # arrête
./run.sh restart        # relance (après modification du .env)
./run.sh logs           # suit les logs (Ctrl-C pour quitter)
```

Le serveur tourne en mode **streamable HTTP** sur
`http://<host>:<port>/mcp` (stateless, sans session côté serveur).

## Clients MCP

Transport HTTP — tout client MCP compatible streamable HTTP :

```json
{
  "mcpServers": {
    "oracle": {
      "url": "http://VOTRE-HOTE:8000/mcp",
      "headers": { "Authorization": "Bearer <token>" }
    }
  }
}
```

Mode **stdio** (sans HTTP, ex. Claude Desktop / Cline) :

```json
{
  "mcpServers": {
    "oracle": {
      "command": "python3",
      "args": ["/chemin/vers/oracle_ro_mcp.py"]
    }
  }
}
```

## Notes techniques

- `oracledb` en **thin mode** : driver pur Python, **aucun Oracle Client /
  Instant Client** à installer.
- Pinned `mcp>=1.0,<2` : la 2.x renomme `FastMCP` en `MCPServer` et casse l'API.
- Transport `stateless_http` : pas de store de session, compatible
  reverse proxy / load balancer.
- Auth Bearer : comparaison constant-time, plusieurs tokens possibles
  (rotation).

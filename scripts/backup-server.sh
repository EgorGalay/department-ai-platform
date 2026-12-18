#!/usr/bin/env bash
set -euo pipefail
# Run from the repository root. Stop backend writes for a consistent pair of backups.
umask 077
compose=(sudo docker compose --env-file infrastructure/compose/server.env -f infrastructure/compose/docker-compose.server.yml)
backup_dir="${1:-backups/$(date -u +%Y%m%dT%H%M%SZ)}"
mkdir -p -- "$(dirname -- "$backup_dir")"
mkdir -- "$backup_dir"
running=$("${compose[@]}" ps --status running --services backend)
if [[ "$running" == backend ]]; then
    trap '"${compose[@]}" start backend' EXIT
    "${compose[@]}" stop backend
fi
"${compose[@]}" exec -T database sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$backup_dir/postgres.dump"
"${compose[@]}" exec -T database pg_restore --list < "$backup_dir/postgres.dump" > "$backup_dir/postgres-manifest.txt"
python3 - "$backup_dir" <<'PY'
import json
import pathlib
import shutil
import sys
import urllib.request
base = 'http://127.0.0.1:6333'
target = pathlib.Path(sys.argv[1])
collections = json.load(urllib.request.urlopen(base + '/collections', timeout=15))['result']['collections']
manifest = []
for index, collection in enumerate(collections):
    name = collection['name']
    from urllib.parse import quote
    endpoint = base + '/collections/' + quote(name, safe='') + '/snapshots'
    request = urllib.request.Request(endpoint, data=b'', method='POST')
    snapshot = json.load(urllib.request.urlopen(request, timeout=600))['result']['name']
    filename = f'qdrant-{index}.snapshot'
    with urllib.request.urlopen(endpoint + '/' + quote(snapshot, safe=''), timeout=120) as source:
        with (target / filename).open('xb') as destination:
            shutil.copyfileobj(source, destination)
    manifest.append({'collection': name, 'file': filename})
(target / 'qdrant-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')
PY
python3 scripts/backup.py seal-server "$backup_dir"
printf 'Backup saved to %s\n' "$backup_dir"

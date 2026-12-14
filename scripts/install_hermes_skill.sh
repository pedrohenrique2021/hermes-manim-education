#!/usr/bin/env bash
# Instala as skills deste projeto no Hermes Agent (copia para ~/.hermes/skills).
# Uso: scripts/install_hermes_skill.sh [--force]
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKILLS_SOURCE="$REPO_ROOT/integrations/hermes/skills"
SKILLS_TARGET="${HERMES_HOME:-$HOME/.hermes}/skills"
FORCE=0
[[ "${1:-}" == "--force" ]] && FORCE=1

mkdir -p "$SKILLS_TARGET"
status=0
for dir in "$SKILLS_SOURCE"/*/; do
  name="$(basename "$dir")"
  target="$SKILLS_TARGET/$name"
  if [[ -e "$target" && $FORCE -eq 0 ]]; then
    echo "Pulando '$name': já existe em $target (use --force para substituir)." >&2
    status=1
    continue
  fi
  rm -rf "$target"
  cp -R "$dir" "$target"
  echo "Skill instalada: $target"
done
echo "Reinicie o Hermes Agent e rode, dentro do repositório: /vestibular-video <questão>"
exit $status

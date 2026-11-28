#!/usr/bin/env bash
# Model B: start a data engineer as an independent Claude Code session in its own worktree.
#   scripts/start-agent.sh dp-data-eng-1
set -euo pipefail

id="${1:?uso: scripts/start-agent.sh dp-data-eng-<N>}"
[[ "$id" =~ ^dp-data-eng-[0-9]+$ ]] || { echo "id agente non valido: $id" >&2; exit 2; }

root=$(git rev-parse --show-toplevel)
wt="$(dirname "$root")/agi1-worktrees/$id"

git -C "$root" fetch -q origin
[[ -d "$wt" ]] || git -C "$root" worktree add --detach "$wt" origin/main
# Local settings (GCP impersonation) are not versioned: share them with the worktree
[[ -f "$root/.claude/settings.local.json" ]] && cp "$root/.claude/settings.local.json" "$wt/.claude/settings.local.json"

cd "$wt"
AGI1_ROLE=data-eng AGI1_AGENT_ID="$id" exec claude --agent data-engineer \
  "Sei $id. Segui il ciclo di lavoro del tuo agente: digest, scegli la card assegnata a te, claim, implementa, PR, rapporto."

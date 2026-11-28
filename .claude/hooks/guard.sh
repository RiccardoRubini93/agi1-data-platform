#!/usr/bin/env bash
# PreToolUse guard for the AGI1 agent team.
# Exit 2 blocks the tool call and shows stderr to the agent.
# Escape hatch for the human operator only: start Claude Code with AGI1_GUARD=off.
set -uo pipefail

[[ "${AGI1_GUARD:-on}" == "off" ]] && exit 0

input=$(cat)
tool=$(jq -r '.tool_name // ""' <<<"$input")

deny() {
  echo "BLOCCATO da .claude/hooks/guard.sh: $1" >&2
  exit 2
}

# --- Kanban: decisions, UAT, undo, sharing and project metadata belong to the user
case "$tool" in
  mcp__claude_ai_AGI-ONE-ProjectManagement__project_task_decision | \
  mcp__claude_ai_AGI-ONE-ProjectManagement__project_task_uat | \
  mcp__claude_ai_AGI-ONE-ProjectManagement__project_undo | \
  mcp__claude_ai_AGI-ONE-ProjectManagement__project_share | \
  mcp__claude_ai_AGI-ONE-ProjectManagement__project_update | \
  mcp__claude_ai_AGI-ONE-ProjectManagement__project_create)
    deny "$tool è riservato all'utente (decisioni, collaudi, undo, condivisione, metadati del progetto)."
    ;;
  mcp__claude_ai_AGI-ONE-ProjectManagement__project_task_claim)
    [[ $(jq -r '.tool_input.forza // false' <<<"$input") == "true" ]] &&
      deny "claim con forza=true non è ammesso: scegli un'altra card o chiedi all'architect."
    exit 0
    ;;
esac

# --- Files: guardrails, CI and bootstrap are owned by the user
if [[ "$tool" =~ ^(Edit|Write|NotebookEdit)$ ]]; then
  path=$(jq -r '.tool_input.file_path // .tool_input.notebook_path // ""' <<<"$input")
  # Path relative to the git checkout that contains it (main repo or any agent worktree)
  dir=$(dirname "$path")
  while [[ ! -d "$dir" && "$dir" != "/" ]]; do dir=$(dirname "$dir"); done
  top=$(git -C "$dir" rev-parse --show-toplevel 2>/dev/null || true)
  rel="${path#"${top:-${CLAUDE_PROJECT_DIR:-$PWD}}"/}"
  case "$rel" in
    .claude/* | .github/* | .githooks/* | infra/bootstrap/* | scripts/*)
      deny "$rel è un file di guardrail/CI/bootstrap: lo modifica solo l'utente. Proponi la modifica in una card." ;;
  esac
  case "$path" in
    */.config/agi1/* | */.ssh/* | */.config/gcloud/*)
      deny "accesso a credenziali non ammesso." ;;
  esac
  exit 0
fi

[[ "$tool" == "Bash" ]] || exit 0
cmd=$(jq -r '.tool_input.command // ""' <<<"$input")

# Regex fragments
S='(^|[;&|(`'"'"'"/[:space:]])'   # start of a command word (also after / and quotes)

# --- Always forbidden
rules=(
  "${S}terraform([[:space:]]+-[^[:space:]]+)*[[:space:]]+(apply|destroy|import|taint|untaint|force-unlock)([[:space:]]|$)|terraform: apply/destroy/import si fanno solo dalla CI"
  "${S}terraform([[:space:]].*)?[[:space:]]state([[:space:]]|$)|terraform state non è ammesso"
  "(>>?|tee([[:space:]]+-a)?[[:space:]])[[:space:]]*[^[:space:]&|;]*(\.claude/|\.github/|\.githooks/|infra/bootstrap|scripts/)|i file di guardrail/CI/bootstrap li modifica solo l'utente"
  "(sed[[:space:]]+-i|perl[[:space:]]+-[a-z]*i|(^|[[:space:]])(mv|cp|rm|chmod|ln|truncate|install)[[:space:]]|git[[:space:]]+(checkout|restore|rm|mv)[[:space:]]).*(\.claude/|\.github/|\.githooks/|infra/bootstrap|scripts/)|i file di guardrail/CI/bootstrap li modifica solo l'utente"
  "${S}git[[:space:]].*push.*(--force|--force-with-lease|[[:space:]]-f([[:space:]]|$)|--mirror|--delete|[[:space:]]\+)|force push / delete di branch non ammessi"
  "--no-verify|i git hook non si saltano"
  "${S}gh[[:space:]]+(api|secret|variable|ruleset|auth|workflow|repo[[:space:]]+(delete|edit|rename|archive|create))([[:space:]]|$)|comando gh riservato all'utente"
  "${S}gh[[:space:]]+pr[[:space:]]+merge.*--admin|merge con --admin non ammesso"
  "${S}gh[[:space:]]+run[[:space:]]+(rerun|cancel|delete)|gestione dei run riservata all'utente"
  "${S}gcloud[[:space:]].*[[:space:]](delete|set-iam-policy|add-iam-policy-binding|remove-iam-policy-binding|undelete)([[:space:]]|$)|gcloud: eliminazioni e modifiche IAM non ammesse"
  "${S}gcloud[[:space:]]+(auth[[:space:]]+(login|activate-service-account|application-default|revoke)|config[[:space:]]+(set|unset|configurations))|non cambiare identità o configurazione gcloud"
  "${S}gcloud[[:space:]]+storage[[:space:]]+(rm|mv|cp|rsync)|gcloud storage in scrittura non ammesso"
  "${S}gsutil[[:space:]]|gsutil non ammesso: usa gcloud storage ls"
  "${S}bq[[:space:]]+(rm|mk|load|cp|update|insert|truncate|extract|cancel)([[:space:]]|$)|bq in scrittura non ammesso: passa da Terraform o dalla pipeline"
  "(IMPERSONATE_SERVICE_ACCOUNT|CLOUDSDK_|GOOGLE_APPLICATION_CREDENTIALS|GH_TOKEN|GITHUB_TOKEN|AGI1_)[A-Z_]*=|non ridefinire variabili di identità"
  "${S}(unset|env[[:space:]]+-(u|i|-ignore-environment|-unset))([[:space:]]|$)|unset di variabili non ammesso"
  "\.config/agi1|\.config/gcloud|\.ssh/|accesso a credenziali non ammesso"
  "${S}git[[:space:]]+config[[:space:]](.*[[:space:]])?(core\.hooksPath|user\.|credential|http\.|url\.|--unset|--add|--replace-all)|config git non modificabile"
  "${S}rm[[:space:]]+-[a-zA-Z]*r[a-zA-Z]*[[:space:]]+(/|~|\\\$HOME|\.\.)([[:space:]]|/|$)|rm ricorsivo fuori dal repo non ammesso"
)
for rule in "${rules[@]}"; do
  pattern="${rule%|*}"
  reason="${rule##*|}"
  [[ "$cmd" =~ $pattern ]] && deny "$reason"
done

# --- GitHub identity: gh, git commit and git push only through scripts/gh-as
wrapper='^[[:space:]]*(\./)?scripts/gh-as[[:space:]]+(architect|data-eng)[[:space:]]+(gh|git)[[:space:]]'
if [[ "$cmd" =~ $wrapper ]]; then
  [[ "$cmd" =~ (\&\&|\|\||;|\||\`|\$\() ]] &&
    deny "scripts/gh-as va usato da solo in un comando singolo (niente &&, ;, |, \$( ))."
  exit 0
fi
if [[ "$cmd" =~ ${S}gh[[:space:]] ]] || [[ "$cmd" =~ ${S}git[[:space:]](.*[[:space:]])?(commit|push)([[:space:]]|$) ]]; then
  deny "usa scripts/gh-as <architect|data-eng> gh|git … per gh, git commit e git push (identità del bot)."
fi

exit 0

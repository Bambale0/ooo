#!/usr/bin/env bash
# No network: the real example runs with a stubbed cURL function.
set -euo pipefail
cd "$(dirname "$0")"

curl() {
  local all=" $* " line
  [[ $all != *'Bearer test-key'* ]] || return 17
  case "$all" in
    *'/v1/models'*) [[ $all != *'--header @-'* ]] || return 18 ;;
    *'/v1/videos/demo-id-1234'*)
      read -r line && [[ "$line" == "Authorization: Bearer test-key" ]] || return 19 ;;
    *) return 20 ;;
  esac
}
export -f curl
export NEURONYCH_API_KEY=test-key

bash live_request.sh models
bash live_request.sh status demo-id-1234
if bash live_request.sh video 2>/dev/null; then
  printf '%s\n' 'Paid request without explicit opt-in should fail.' >&2
  exit 1
fi
printf '%s\n' 'cURL examples: mocked GET and opt-in guard passed.'

#!/usr/bin/env bash
# Neuronych API via cURL. A POST requires explicit --allow-paid.
set -euo pipefail

fail() { printf '%s\n' "$*" >&2; exit 2; }

[[ $# -ge 1 ]] || fail 'Choose models, text, image, edit, video, status or content.'
base=${NEURONYCH_API_BASE:-https://api.xn--e1aikcel5c5a.online}
base=${base%/}
export LC_ALL=C
[[ $base =~ ^https://[a-zA-Z0-9.-]+(:[0-9]{1,5})?$ ]] || fail 'Use an HTTPS origin without /v1.'
safe_id='^[A-Za-z0-9._:-]{8,160}$'
curl_args=(-q --proto '=https' --max-redirs 0 --fail-with-body --silent --show-error --max-time 120)
case $1 in
  models)
    [[ $# -eq 1 ]] || fail 'models takes no argument.'
    curl "${curl_args[@]}" --url "$base/v1/models"
    exit
    ;;
  status|content)
    [[ $# -eq 2 && $2 =~ $safe_id ]] || fail 'Pass the original video request_id.'
    path="/v1/videos/$2"
    [[ $1 == content ]] && path+='/content'
    ;;
  text|image|edit|video)
    [[ $# -eq 4 && $2 == --allow-paid && $3 =~ $safe_id && -f $4 ]] ||
      fail 'POST requires --allow-paid, a saved idempotency key and a JSON file.'
    case $1 in
      text) path=/v1/chat/completions ;;
      image) path=/v1/images/generations ;;
      edit) path=/v1/images/edits ;;
      video) path=/v1/videos/generations ;;
    esac
    curl_args+=(--request POST --header "Idempotency-Key: $3" --header 'Content-Type: application/json' --data-binary "@$4")
    ;;
  *) fail 'Unknown operation.' ;;
esac
key=${NEURONYCH_API_KEY:-}
[[ $key =~ ^[[:graph:]]+$ ]] || fail 'Set NEURONYCH_API_KEY in the process environment.'
# The API key is piped to curl as a header file rather than passed in argv.
printf 'Authorization: Bearer %s\n' "$key" |
  curl "${curl_args[@]}" --write-out '%{stderr}HTTP %{http_code}. Request ID: %header{x-request-id}\n' --header @- --url "$base$path"

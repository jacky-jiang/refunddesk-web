#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $DEPLOY_USER == rdweb && $TARGET_DIR == /srv/refunddesk/web ]]
[[ $DEPLOY_HOST =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*$ && $DEPLOY_PORT =~ ^[0-9]{1,5}$ ]]
[[ $KEEP_RELEASES =~ ^[1-9][0-9]?$ ]] && (( KEEP_RELEASES >= 2 )) || exit 2
[[ $DEPLOY_URL == https://jiangyimy.com/refunddesk/ ]]
dir=$(mktemp -d)
trap 'rm -f "$dir/key" "$dir/hosts"; rmdir "$dir"' EXIT
printf '%s\n' "$DEPLOY_KEY" | tr -d '\r' > "$dir/key"
printf '%s\n' "$DEPLOY_KNOWN_HOSTS" | tr -d '\r' > "$dir/hosts"
unset DEPLOY_KEY DEPLOY_KNOWN_HOSTS
opts=(-i "$dir/key" -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes
      -o UserKnownHostsFile="$dir/hosts" -o HostKeyAlgorithms=ssh-ed25519 -o ConnectTimeout=15
      -o ServerAliveInterval=15 -o ServerAliveCountMax=5)
host="$DEPLOY_USER@$DEPLOY_HOST"
digest=none
case "$1" in
  deploy)
    VERSION="$(date -u +%Y%m%d-%H%M%SZ)-${GITHUB_SHA:0:12}"
    [[ $VERSION =~ ^[0-9]{8}-[0-9]{6}Z-[a-f0-9]{12}$ ]]
    digest=$(sha256sum build.tar.gz | cut -d' ' -f1)
    scp -P "$DEPLOY_PORT" "${opts[@]}" build.tar.gz "$host:$TARGET_DIR/incoming/$VERSION.tar.gz"
    ;;
  rollback)
    [[ $VERSION == list || $VERSION =~ ^[0-9]{8}-[0-9]{6}Z-[a-f0-9]{7,40}$ ]]
    ;;
  *) exit 2 ;;
esac
# All interpolated arguments above are restricted to a fixed format.
ssh -T -p "$DEPLOY_PORT" "${opts[@]}" "$host" \
  "cd $TARGET_DIR && python3 - $1 $VERSION $digest $KEEP_RELEASES $DEPLOY_URL" < scripts/web-release.py

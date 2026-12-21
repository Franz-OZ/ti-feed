#!/bin/bash
# Run once: lets the daily job save full articles to the private archive.
# Makes a key that opens only that one repository, stores it as a GitHub secret, and keeps no copy.
set -euo pipefail
feed=Franz-OZ/ti-feed archive=Franz-OZ/ti-feed-archive
[ "$(gh repo view "$archive" --json visibility -q .visibility)" = PRIVATE ] || { echo "$archive is not private, stopping"; exit 1; }
dir=$(mktemp -d); trap 'rm -rf "$dir"' EXIT
ssh-keygen -q -t ed25519 -N "" -C "ti-feed daily job" -f "$dir/key"
gh repo deploy-key add "$dir/key.pub" --repo "$archive" --title "ti-feed daily job" --allow-write
gh secret set ARCHIVE_KEY --repo "$feed" < "$dir/key"
gh variable set ARCHIVE --body on --repo "$feed"
echo "Done: the daily job can now save articles to $archive"

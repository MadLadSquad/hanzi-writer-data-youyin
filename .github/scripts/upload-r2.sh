#!/usr/bin/env bash
#
# Uploads the files that changed since the last successful upload to Cloudflare R2.
#
# The last uploaded commit is stored in the bucket. Comparing against it, rather than against the
# previous commit, covers pushes and PRs with any number of commits, as well as runs that failed or were
# skipped. Delete the .last-uploaded-commit object from the bucket to force a full upload.
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

BUCKET="s3://${R2_BUCKET}"
# R2_ENDPOINT is only meant for testing against another S3 server
ENDPOINT="${R2_ENDPOINT:-https://${R2_ACCOUNT_ID:-}.r2.cloudflarestorage.com}"
MARKER=".last-uploaded-commit"
MANIFEST="character-map-chunks.json"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
stage="$work/stage"
mkdir "$stage"

s3()
{
	aws s3 "$@" --endpoint-url "$ENDPOINT"
}

# Find the commit to compare against. Without one, compare against an empty tree, which lists every file
head="$(git rev-parse HEAD)"
base="$(git hash-object -t tree /dev/null)"
full=1
if error="$(s3 cp "$BUCKET/$MARKER" "$work/marker" 2>&1)"; then
	last="$(cat "$work/marker")"
	if [[ ! "$last" =~ ^[0-9a-f]{40}$ ]]; then
		echo "::warning::$MARKER does not contain a commit, uploading everything"
	elif git cat-file -e "$last^{commit}" 2>/dev/null || git fetch --quiet origin "$last"; then
		base="$last"
		full=0
	else
		echo "::warning::The last uploaded commit $last no longer exists, uploading everything"
	fi
elif [[ "$error" == *"(404)"* ]]; then
	echo "Nothing was uploaded by this script yet, uploading everything"
else
	echo "::error::Could not read $MARKER from the bucket: $error"
	exit 1
fi

# File names can contain any character, including quotes and wildcards, so they are always NUL separated
git diff -z --name-only --no-renames --diff-filter=d "$base" "$head" \
	-- . ':(exclude).github' ':(exclude)ThirdParty' > "$work/changed"
# Only these directories get files removed from the bucket
git diff -z --name-only --no-renames --diff-filter=D "$base" "$head" \
	-- data character-map-chunks > "$work/deleted"

count() { tr -cd '\0' < "$1" | wc -c; }
echo "Comparing $base to $head: $(count "$work/changed") to upload, $(count "$work/deleted") to delete"

git checkout-index -z --stdin --prefix="$stage/" < "$work/changed"

# This file is too large for git, so it never shows up as changed. It is all of the chunks put together
if grep -qz '^character-map-chunks/' "$work/changed" "$work/deleted"; then
	echo "The chunks changed, rebuilding character-map-all.json"
	python3 - "$stage/character-map-all.json" <<-'PY'
		import json, sys
		with open("character-map-chunks.json", encoding="utf-8") as f:
		    num = json.load(f)["num"]
		characters = []
		for i in range(num):
		    with open(f"character-map-chunks/character-map-full-{i}.json", encoding="utf-8") as f:
		        characters += json.load(f)
		with open(sys.argv[1], "w", encoding="utf-8") as f:
		    json.dump(characters, f, ensure_ascii=False, separators=(",", ":"))
	PY
fi

# The manifest goes after the files it refers to, and deletions go after the manifest
s3 cp "$stage" "$BUCKET" --no-progress --recursive --exclude "$MANIFEST"
if [ -f "$stage/$MANIFEST" ]; then
	s3 cp "$stage/$MANIFEST" "$BUCKET/$MANIFEST" --no-progress
fi

xargs -0 -r -P 8 -I{} aws s3 rm "$BUCKET/{}" --endpoint-url "$ENDPOINT" < "$work/deleted"

# There is no list of deleted files without a commit to compare against, so look for stale ones in the bucket
if [ "$full" = 1 ]; then
	for dir in data character-map-chunks; do
		s3 sync "$dir" "$BUCKET/$dir" --no-progress --delete --size-only
	done
fi

# Last, so that a run that fails before this point is picked up by the next one
echo "$head" > "$work/marker"
s3 cp "$work/marker" "$BUCKET/$MARKER" --no-progress --content-type text/plain

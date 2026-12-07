#!/bin/sh
# Build a standalone git history of a terp-framework checkout's template/.
#
# Usage: build_template_repo.sh <framework-checkout> <output-dir>
#
# Walks the checkout's first-parent history (oldest first) and, for every
# commit that changed template/, synthesizes a commit whose tree IS that
# template/ subtree — reusing the original author/committer identity, raw
# dates and subject, plus a `terp-framework-commit: <sha>` trailer that keeps
# the provenance auditable per template version.
#
# Every input comes from the framework history itself, so the synthesized
# hashes are DETERMINISTIC: rebuilding from a later framework commit
# reproduces the earlier chain bit-identically as a prefix. That determinism
# is what makes `copier update` work from one release to the next -- an app
# records its template commit in .copier-answers.yml at render time, and every
# later build still resolves that exact hash: the published template
# repository the release workflow pushes (ADR 0237), and a template an image
# bakes for itself from a pinned framework checkout.
#
# The output directory is a normal (non-bare) clone of the synthesized
# history: copier.yml at its root, ready to be pushed or baked, and used by
# copier as a VCS-backed template.
#
# Every release tag (vX.Y.Z) whose commit has template/, short of the ones newer
# than the checkout's HEAD, is carried over onto a commit whose tree is template/
# as of that tag. A release commit the first-parent walk never visits gets a
# commit of its own beside the chain (see the re-tag step below), and a release
# tag that cannot be carried fails the build: a missing tag is an app that
# `copier update` cannot move. No other tag is carried.
set -eu

SRC="${1:?usage: build_template_repo.sh <framework-checkout> <output-dir>}"
OUT="${2:?usage: build_template_repo.sh <framework-checkout> <output-dir>}"

git -C "$SRC" rev-parse --verify -q HEAD:template/copier.yml >/dev/null || {
    echo "build_template_repo: $SRC HEAD carries no template/copier.yml" >&2
    exit 1
}

# Framework-commit -> synthesized-template-commit map, so release tags can be
# carried onto the synthesized history (see the re-tag step below).
map=$(mktemp)
# Tag -> the template/ tree it must carry, checked once the tags are in $OUT.
placed=$(mktemp)
trap 'rm -f "$map" "$placed"' EXIT

tip=""
parent_args=""
for sha in $(git -C "$SRC" rev-list --reverse --first-parent HEAD -- template); do
    # Skip commits where template/ does not exist (e.g. its deletion).
    tree=$(git -C "$SRC" rev-parse --verify -q "$sha:template") || continue
    subject=$(git -C "$SRC" log -1 --format=%s "$sha")
    tip=$(
        GIT_AUTHOR_NAME="$(git -C "$SRC" log -1 --format=%an "$sha")" \
        GIT_AUTHOR_EMAIL="$(git -C "$SRC" log -1 --format=%ae "$sha")" \
        GIT_AUTHOR_DATE="$(git -C "$SRC" log -1 --format=%ad --date=raw "$sha")" \
        GIT_COMMITTER_NAME="$(git -C "$SRC" log -1 --format=%cn "$sha")" \
        GIT_COMMITTER_EMAIL="$(git -C "$SRC" log -1 --format=%ce "$sha")" \
        GIT_COMMITTER_DATE="$(git -C "$SRC" log -1 --format=%cd --date=raw "$sha")" \
        git -C "$SRC" commit-tree "$tree" $parent_args \
            -m "$subject" -m "terp-framework-commit: $sha"
    )
    printf '%s %s\n' "$sha" "$tip" >> "$map"
    parent_args="-p $tip"
done

[ -n "$tip" ] || {
    echo "build_template_repo: no template/ history found in $SRC" >&2
    exit 1
}

git -C "$SRC" branch -f template-history "$tip"

# Carry each release tag onto a synthesized commit that captures template/
# as of that tag, so `v0.1.0` in the template repo is the template SUBTREE at
# framework v0.1.0 (copier renders project/) rather than the framework root,
# and copier's recorded `_commit` stays resolvable for `copier update`. With no
# tags at all, copier falls back to rendering template-history HEAD.
#
# Where the walk above visited a tag's template state, the tag lands on that
# chain commit, as it always has. But a release commit can sit where a
# first-parent walk never goes: when a feature branch merges main in and main
# then moves to that branch's tip, the release commits main held before are
# reachable only through that merge's SECOND parent. Their template state has
# no chain commit, and their tags used to be skipped without a word, leaving
# every app that recorded one with a `_commit` no later template repo could
# resolve. Such a tag now gets a side commit: its tree is the tag's template/,
# its parent the newest chain commit the tag descends from (no parent if it
# descends from none), and its identity, raw dates, subject and trailer come
# from the tagged commit, just as each chain commit's come from its own. It is
# as deterministic as the chain and on no branch, so template-history -- every
# hash on it, and HEAD -- is exactly what it would be without it.
#
# The decisions are written as refs under $carry in $SRC, because the clone
# below copies template-history only: the side commits reach $OUT by fetching
# that namespace into its tags. It starts empty, so a run that died halfway
# cannot leave a tag behind for this one to carry.
carry=refs/template-tags
git -C "$SRC" for-each-ref --format='delete %(refname)' "$carry/" | git -C "$SRC" update-ref --stdin
head=$(git -C "$SRC" rev-parse HEAD)
refused=""
for tag in $(git -C "$SRC" tag); do
    # Only a release tag is a template version. Another tag here, such as the
    # contracts' spec-vX.Y.Z (ADR 0235), can stand on a release's own commit, and
    # copier records an app's version with `git describe --tags`, which may name
    # that tag instead: the app records a `_commit` that names no release, which
    # the release's own check refuses, and once the tag leaves this repository
    # `copier update` cannot find the version the app came from. The pattern is
    # RELEASE_TAG in tools/check_template_history.py.
    if ! printf '%s\n' "$tag" | grep -Eqx 'v[0-9]+\.[0-9]+\.[0-9]+'; then
        echo "build_template_repo: not carrying $tag: it is not a release tag (vX.Y.Z)" >&2
        continue
    fi
    # A tag that names no commit, or whose commit has no template/ at all, has
    # no template version to carry.
    tagged=$(git -C "$SRC" rev-parse --verify -q "$tag^{commit}") || continue
    want=$(git -C "$SRC" rev-parse --verify -q "$tagged:template") || continue
    # A tag newer than HEAD is a template this build does not ship. Carried, it
    # would be the newest version, and copier renders the newest tag by default --
    # the image's own framework would no longer be what a new app gets. That holds
    # whether or not the release changed template/: one that left it alone still
    # names a version this image is not, so this is asked before the walk's map,
    # where such a tag finds a chain commit. A full clone checked out at a pin has
    # these whenever a release has followed it.
    if [ "$tagged" != "$head" ] && git -C "$SRC" merge-base --is-ancestor "$head" "$tagged"; then
        echo "build_template_repo: not carrying $tag: it is newer than $SRC HEAD" >&2
        continue
    fi
    src_sha=$(git -C "$SRC" rev-list -1 --first-parent "$tagged" -- template)
    synth=$(awk -v s="$src_sha" '$1 == s { print $2 }' "$map")
    if [ -z "$synth" ]; then
        # A template/ this checkout holds no directory for (a submodule, a file)
        # has no tree to commit. For a release tag that is the very gap this step
        # closes, so the build is refused below.
        if [ "$(git -C "$SRC" cat-file -t "$want" 2>/dev/null)" != tree ]; then
            refused="$refused $tag"
            echo "build_template_repo: cannot carry $tag: template/ at $tagged is not a directory this checkout holds" >&2
            continue
        fi
        # $map is in chain order, so the last of its framework commits that the
        # tag descends from is the newest.
        base=$(git -C "$SRC" rev-list "$tagged" \
            | awk 'NR == FNR { seen[$1] = 1; next } ($1 in seen) { base = $2 } END { print base }' - "$map")
        side_parent=""
        [ -z "$base" ] || side_parent="-p $base"
        side_subject=$(git -C "$SRC" log -1 --format=%s "$tagged")
        synth=$(
            GIT_AUTHOR_NAME="$(git -C "$SRC" log -1 --format=%an "$tagged")" \
            GIT_AUTHOR_EMAIL="$(git -C "$SRC" log -1 --format=%ae "$tagged")" \
            GIT_AUTHOR_DATE="$(git -C "$SRC" log -1 --format=%ad --date=raw "$tagged")" \
            GIT_COMMITTER_NAME="$(git -C "$SRC" log -1 --format=%cn "$tagged")" \
            GIT_COMMITTER_EMAIL="$(git -C "$SRC" log -1 --format=%ce "$tagged")" \
            GIT_COMMITTER_DATE="$(git -C "$SRC" log -1 --format=%cd --date=raw "$tagged")" \
            git -C "$SRC" commit-tree "$want" $side_parent \
                -m "$side_subject" -m "terp-framework-commit: $tagged"
        )
    fi
    git -C "$SRC" update-ref "$carry/$tag" "$synth"
    printf '%s %s\n' "$tag" "$want" >> "$placed"
done
[ -z "$refused" ] || {
    echo "build_template_repo: release tag(s) this build cannot carry:$refused" >&2
    echo "build_template_repo: an app that recorded one could never be updated, so the build stops;" \
        "carrying it needs template/ at that tag as a directory this checkout holds," \
        "or this script taught the shape it has" >&2
    exit 1
}

# Clone WITHOUT the framework's own tags. A framework release tag (e.g. v0.1.0)
# points at a framework-ROOT commit whose tree is the whole monorepo and carries
# NO root copier.yml (copier.yml lives at template/copier.yml). copier renders
# the LATEST tag by default, so an inherited framework tag makes every render
# check out the entire framework instead of template/project -- producing a
# broken "scaffold" that is really the framework repo. The release tags arrive
# from $carry instead, on the synthesized commits chosen above.
#
# `--no-tags` is not trusted to have held. A local clone shares the source's
# object store, and a newer git (seen with 2.56) leaves the framework's own tags
# in $OUT anyway. The previous re-tag loop forced over the ones it carried and
# left the rest standing on framework-root commits, the broken render above;
# fetching the carried tags without force then refused every one it would
# overwrite, and `-q` made that a bare exit 1. So whatever tags the clone left
# are removed first, and the read-back below holds $OUT to exactly the tags this
# build placed.
git clone -q --no-tags --branch template-history "$SRC" "$OUT"
git -C "$OUT" for-each-ref --format='delete %(refname)' refs/tags/ | git -C "$OUT" update-ref --stdin
git -C "$OUT" fetch -q --no-tags origin "+$carry/*:refs/tags/*"
git -C "$SRC" for-each-ref --format='delete %(refname)' "$carry/" | git -C "$SRC" update-ref --stdin
# The source path is build-stage-local; nothing may ever fetch from it.
git -C "$OUT" remote remove origin

# Read back what $OUT holds rather than trust the steps above: each carried tag
# must name exactly its framework tag's template/ tree. A tag that never arrived,
# or arrived on another tree, is the same missing version, only quieter.
while read -r tag want; do
    got=$(git -C "$OUT" rev-parse --verify -q "refs/tags/$tag^{tree}") || got=""
    [ "$got" = "$want" ] || {
        refused="$refused $tag"
        echo "build_template_repo: $tag in $OUT is not template/ as of framework $tag" >&2
    }
done < "$placed"
# ...and no tag beside them: one this build did not place names a commit it did
# not make, which copier would render as the newest version if it sorts last.
for tag in $(git -C "$OUT" tag); do
    awk -v t="$tag" '$1 == t { found = 1 } END { exit !found }' "$placed" || {
        refused="$refused $tag"
        echo "build_template_repo: $OUT holds $tag, which this build did not carry" >&2
    }
done
[ -z "$refused" ] || {
    echo "build_template_repo: the template repo does not hold the tags this build placed:$refused" >&2
    echo "build_template_repo: an image baked with it would render or update apps from the wrong template version," \
        "so the build stops; this git ($(git --version)) did not clone or fetch the way the steps above expect," \
        "and they need teaching what it does" >&2
    exit 1
}

echo "template repo: $(git -C "$OUT" rev-list --count HEAD) commit(s), HEAD $(git -C "$OUT" rev-parse --short HEAD), tags: $(git -C "$OUT" tag | tr '\n' ' ')(framework $(git -C "$SRC" rev-parse HEAD))"

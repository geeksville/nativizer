# Privacy Rules (PII must never enter git)

Learned the hard way on 2026-12-12: a Steam account ID was pasted into recon
docs and memory-bank notes, committed, and pushed to the public repo. Fixing it
cost a history rewrite. Read this before writing any "captured value" into a doc.

## What counts as PII here

- **Steam identity:** account IDs, SteamID64 / SteamID3 / SteamID2 forms, login
  names, profile URLs, friend lists, the `LastOwner` field of an `appmanifest_*.acf`.
- Anything else tied to a person or a specific machine: email addresses, real
  names in paths (e.g. `/var/home/<user>/...`), hostnames, SSH keys, serial
  numbers, device identifiers, MAC/IP addresses.

**Not PII — keep them verbatim:** Steam *content* identifiers — `appid 1169040`,
Linux depot `1169045`, `buildid 27112537`, game version `1.4.0`, achievement /
stat names, workshop item IDs, file hashes, ELF symbol and dependency dumps.

**Also not covered: git identity.** The owner's own name and e-mail in git
metadata — commit author/committer, patch headers, `Signed-off-by` — are
**wanted**, not to be redacted: patches go upstream under
`Kevin Hester <kevinh@geeksville.com>`. Rules 1–3 are about *other people's*
identifiers captured from Steam and game logs; the guard does not (and must not)
flag the owner's own git identity.

## Rules

1. **Redact at capture time.** Never commit an account identifier, not even in a
   "captured verbatim" recon artifact. Write `LastOwner <redacted>` instead.
2. **Keep the evidence, drop the identity.** Verification facts are fine without
   who ran them: "`init=true`, `AppBuildId=27112537`, 51 achievements, 2 UGC
   items, language `english`" is exactly as useful as the version with an ID.
3. **Never put a real identifier into a scanner, deny-list, test fixture or
   commit message.** That re-publishes it. `tools/check-no-pii.sh` matches
   regexes (SteamID shapes, `account <digits>` phrasing) for this reason.
4. **Runtime artifacts stay out of the repo.** `necesse-sim` prints the logged-in
   identity into `result.json`/console logs on purpose (it is a Steam probe), and
   `bin/run-necesse.sh` keeps the game's console output under
   `~/.local/state/nativizer/necesse-run/`; the game's own
   `latest-log.txt` records it too. Those land in `~/.local/state/nativizer/...`
   and `artifacts/` (git-ignored). Never paste them into a doc without redacting.
5. **If PII lands in a commit, a follow-up "remove it" commit is not enough** —
   the object is in history and, if pushed, in the public repo. Fix the files,
   then rewrite the affected refs and force-push.

## Guard

```bash
tools/check-no-pii.sh             # staged + working tree (run before committing)
tools/check-no-pii.sh --staged    # index only (usable as a pre-commit hook)
tools/check-no-pii.sh --history   # every commit reachable from any ref
```

Exit status is non-zero when something matches. While a redaction is still
pending a force-push, it will also flag the old `origin/main` commits — that is
correct, not a false positive.

A scanner cannot recognise a bare login name; rule 1 is the real control.

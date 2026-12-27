---
name: privacy-check
description: Check outgoing text for the owner's private details and for credentials before it leaves the machine. Use before every commit, push, pull request (create or edit), issue, comment or other post to an external service.
metadata:
  internal: true
---

# Privacy check

Private details live in `AGENTS.local.md` (or `CLAUDE.local.md`, usually a symlink to it) and `docs/private/`, all git-ignored. They must never reach a commit, a PR or issue body, a comment, or a committed doc unless the owner approves the exact details (step 4). A recording's level measurements, device names and room description count as private too. Credentials must never leave the machine at all, whether or not the notes mention them.

1. **Collect the private terms.** Read `AGENTS.local.md`, `CLAUDE.local.md` and `docs/private/` if they exist: host aliases and hostnames, hardware and driver versions, the mic and room setup, names, email addresses, usernames in home paths, and anything marked private. Done when you have the list in your context; never write it to a file.
2. **Collect the outgoing text.** All of it: `git diff --cached` (or the branch diff against its base), commit messages, and the draft PR, issue or comment body.
3. **Search it.** Grep the outgoing text for each term, plus these patterns:
   - absolute home paths (`/Users/<name>/`, `/home/<name>/`), IP addresses, and email addresses other than the git author;
   - measurements or descriptions of the owner's own recordings, voice or room, and the contents of `.qc.json` reports;
   - machine-specific facts copied from the private notes into docs, even reworded;
   - credentials: a filled-in value for anything named like a key, token, secret or password, in any format (`.env`, JSON, YAML, code, a command, a URL with a login in it), private key blocks, and strings with a known token prefix (`hf_`, `sk-`, `ghp_`, `github_pat_`, `AKIA`). Also look at the list of added files for ones that exist to hold credentials (`kaggle.json`, `config.env`, `.env`, `*.pem`). Empty values, obvious placeholders and references such as `${{ secrets.NAME }}` are fine.
   Context lines that are already on the base branch don't count; only what this change adds.
4. **Ask about requested details.** When the owner asked you to include details from their private notes, show them the exact text you would send, say which kinds of private detail it holds (such as the GPU model), and wait for their yes before sending. A yes covers only the details they saw or named; a general request to include something from the notes is not a yes. Credentials can't be approved: they always come out.
5. **Fix and report.** Replace each remaining hit with generic wording ("the GPU host", "a USB mic", "real recordings"). If it was already pushed or posted, fix it there too: amend and force-push your own branch, edit the PR or comment, and tell the owner that GitHub keeps edit history (they can delete old revisions) and may keep replaced commits reachable. For a credential, remove the value (or unstage the file and add it to `.gitignore`), and tell the owner which file and which service it was for, never the value. If it was already pushed or posted, tell them to revoke it first: rewriting history doesn't make it safe again. Done when a fresh search finds nothing except what they approved; tell the owner what you changed, without quoting the private terms.

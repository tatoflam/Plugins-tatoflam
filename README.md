# Plugins-tatoflam

Personal Claude Code plugin marketplace by [@tatoflam](https://github.com/tatoflam).

## Plugins

| Name | Description |
|---|---|
| [dev-standards](./dev-standards) | Coding standards by tools: a PostToolUse hook runs ruff (bandit rules), shellcheck and gitleaks on each edit and reports only what the edit added. `sync-repo.sh` copies it into repos for Claude Code on the web. |
| [openspec-review](./openspec-review) | Adversarial review of an OpenSpec change by OpenAI Codex: before apply, a read-only review of the plan for missing and over-scoped requirements (scope decisions go to the human); after apply, a review in a disposable git worktree with schema-bound findings that Claude reproduces before fixing or rejecting. Bounded rounds, allow-listed repos only. |
| [claude-wiki](./claude-wiki) | Karpathy-style LLM wiki. SessionEnd hook + `/wiki-ingest` skill turn conversations across every project into an 8-category Obsidian vault. |

## Install

```bash
/plugin marketplace add tatoflam/Plugins-tatoflam
/plugin install <plugin-name>@plugins-tatoflam
```

Or locally:

```jsonc
// ~/.claude/settings.json
{
  "extraKnownMarketplaces": {
    "plugins-tatoflam": {
      "source": {
        "source": "directory",
        "path": "$HOME/repo/github/tatoflam/Plugins-tatoflam"
      }
    }
  }
}
```

## License

MIT.

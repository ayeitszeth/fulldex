# Code changes and evidence

- Agents may write and edit code. Leave existing code comments as written and do not add new ones.
- Capture the before state before making each change. Attach before-and-after evidence to each change using a performance trace, video, or screenshots. Use comparable conditions for both captures.

The Codex and Claude Code project hooks check these rules. In the final reply, put each attachment on its own line using `- Before [description](/absolute/path)` and `- After [description](/absolute/path)`. Repeat the pair for independent changes. If an attachment is missing, capture it and try finishing again. If the before capture was missed, reproduce the baseline in an isolated checkout or copy. Keep the active working tree intact.

When work is complete, open a pull request for the change. Include the before-and-after evidence in the pull request description and share the pull request link when handing back the work.

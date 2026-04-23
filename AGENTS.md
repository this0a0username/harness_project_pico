# Agent Safety Rules

These rules are mandatory for all agent work in this repository:

- Never open or read `.env` files.
- Never print environment variables.
- Never include secrets in logs, outputs, or commits.
- Never access system files outside the task scope.

Operational guidance:

- Treat `.env`, `.env.*`, API keys, tokens, credentials, and secret-bearing runtime state as off-limits.
- Use templates such as `.env.example` for documentation, but never copy real secret values into tracked files.
- When verifying configuration, confirm presence or behavior without displaying secret values.
- Keep file reads and writes scoped to the current repository unless the user explicitly authorizes a broader task scope.

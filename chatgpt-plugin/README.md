# getmatics ChatGPT plugin package

What OpenAI's plugin directory receives: `plugin.json` (listing, review test cases,
release notes), `mcp.json` (the MCP server URL and OAuth endpoints, CIMD client) and
`assets/` (logo and composer icon). URLs and the developer name are `${...}`
placeholders, filled by `build.py`, which also checks the submission limits.

See [docs/chatgpt-directory.md](../docs/chatgpt-directory.md) for the whole process.

# Security policy

This is an alpha-stage, locally operated, read-only SEO audit server. It is not designed as a public,
multi-tenant service or a general-purpose network scanner.

## Reporting vulnerabilities

When the repository is published, enable private vulnerability reporting in GitHub repository
settings and use its Security tab to send a private report. Include a minimal reproduction,
affected version, impact and suggested mitigation. Avoid publishing exploit details or sensitive
credentials in issues. Until a reporting channel is enabled, do not disclose secrets publicly.

## Boundaries

- No private network targets, URL credentials, nonstandard ports, proxy settings or ambient cookies.
- Validate DNS answers and pin the TCP connection to an approved public address; check redirects.
- Limit payload sizes, redirects, audit requests and crawl depth by page count.
- Respect robots rules and operator authorization.
- GSC access tokens stay in local environment variables; only configured properties are permitted.
  Use read-only scope and a short-lived token. Do not commit any secrets.
- Untrusted text returned from websites is data, not instructions. An MCP client operator should
  review requests and not allow remote site text to drive unwanted tool actions.
- Local process only. Security safeguards have automated unit coverage, but no independent audit
  has been performed. Do not expose this server to untrusted users or networks.

Supported version: latest 0.1.x development release.

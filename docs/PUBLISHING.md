# Publish SEOScore MCP on GitHub

## Before publishing

1. Review the code and run the tests on your own machine.
2. Confirm that you want to release the original source under MIT and that the
   author name in LICENSE and pyproject.toml is correct.
3. Audit a website you own and record the actual results. The fixture and CSV are fictional.
4. Review the project's stated limits; do not present this alpha as a complete SEO platform.

## Create a new repository (not a fork)

1. Sign in to your own GitHub account and visit https://github.com/new.
2. Name it `seoscore-mcp`; select Public.
3. Description: "Evidence-first SEO audits for AI assistants — local MCP server and CLI."
4. Do not initialize with a README, license, or gitignore if pushing an existing folder.
5. Choose Create repository. Copy the HTTPS remote URL.
6. In PowerShell inside the extracted project folder:

```powershell
git init -b main
git config user.name "Danish Khan"
git config user.email "YOUR_VERIFIED_GITHUB_EMAIL"
git add .
git status
git commit -m "Initial original SEOScore MCP alpha"
git remote add origin https://github.com/YOUR_USERNAME/seoscore-mcp.git
git push -u origin main
```

Replace the placeholders with your own verified GitHub username and commit email
(or GitHub's configured no-reply email). GitHub may require sign-in through a credential manager.
Review `git status` before committing; never add tokens, virtual environments, or client reports.
If you use GitHub Desktop, add the local folder and publish it as a **public** repository instead.

## Release

Watch Actions for CI results. Fix any failures (Windows CI has not been executed yet).
After confirming the public repository contents, open Releases > Draft a new release,
create tag `v0.1.0` from main, summarize features and limitations, and publish it as a pre-release.
Only publish a stable version after further live testing. Optionally build a distribution:

```bash
python -m pip install build twine
python -m build
python -m twine check dist/*
```

Before publishing to PyPI, independently check the package name availability and review metadata.
Use a PyPI account, trusted publishing or a scoped token as appropriate. Never commit credentials.
Do not publish under a conflicting name. The project is not currently registered on PyPI.

## Maintain and build adoption

- Ask SEO peers to test specific use cases, gather consented feedback, and resolve real issues.
- Post useful walkthroughs with actual outputs, disclose limitations and encourage contributions.
- Track genuine GitHub issues, merged pull requests, package downloads, dependent packages,
  and adoption. Preserve links to verifiable evidence. Stars alone do not meet the program thresholds.
- Use small meaningful commits and release notes. Avoid fake stars, fake contributors, backdated
  activity or low-value automated pull requests.
- Enable private vulnerability reporting and maintain a real contact channel.

When you have genuine contributions or measurable impact, review the current eligibility at
https://claude.com/contact-sales/claude-for-oss. Connect your account and describe your own work
accurately. Starting a repository does not guarantee approval; do not claim adoption not yet earned.

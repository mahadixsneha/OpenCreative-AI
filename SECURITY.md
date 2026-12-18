# Security Policy

## Reporting
Please report vulnerabilities privately to the maintainer instead of opening
a public issue. Include reproduction steps and impact.

## Design commitments
- API keys live in environment variables; only the variable name is stored.
- Secrets are masked in displays and redacted from logs.
- The dashboard binds to 127.0.0.1 by default; non-local binding requires
  `OPENCREATIVE_DASHBOARD_TOKEN`.
- FFmpeg is invoked with argument lists, never shell strings from user input.
- Generated media is validated before being recorded as an asset.

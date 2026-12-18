# Contributing

Thanks for helping build OpenCreative AI.

## Ground rules
- Real functionality only — no placeholder success responses or fake data.
- Never commit API keys or secrets; providers read keys from env vars.
- Keep the core dependency-free so Termux keeps working; heavy stacks go in
  optional extras.
- Every feature ships with tests (mock providers; no paid accounts needed).
- Update `docs/DEVELOPMENT_STATUS.md` in the same change.

## Development
```bash
pip install -e .
python -m unittest discover -s tests -v
opencreative doctor
```

## Pull requests
Describe what changed, how it was tested, and any provider/license impact.

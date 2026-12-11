# Security policy

## Scope

This staging directory is intended for material that may eventually be released publicly. It is not an approved destination for production data or credentials.

## Never commit

- API keys, access tokens, cookies, private keys or environment files.
- Upstox data or any data whose terms restrict redistribution.
- Historical or current market-data records, watchlists, predictions, rankings or paper-trading records.
- Production logs, dashboard exports, workflow artifacts or private service URLs.
- Proprietary model code, weights, thresholds or internal operating configuration.

## Reporting

Do not open a public issue containing credentials, private data or sensitive operational details. Rotate any credential that may have been exposed, then report the incident through a private channel to the repository owner.

## Release rule

A successful boundary check is necessary but not sufficient for release. A human source/IP and data-license review of the complete export and its Git history is still required.

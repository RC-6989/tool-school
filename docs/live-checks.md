# Live API checks

[Recorded run](live-results.json) · [Source](../scripts/check_live.py) · [Specification hashes](coverage.md#sha-256-of-the-measured-files)

On 29 December 2026 UTC, Tool School 0.4.1 checked one read operation per provider. Four returned the expected data. Stripe required authentication. All five rejected their invalid input locally.

| Service | Request | Required evidence in the response | Result |
| --- | --- | --- | --- |
| GitHub | [Get repository](https://api.github.com/repos/RC-6989/tool-school) | Exact full name and public visibility | 200, passed |
| National Weather Service | [Look up a point](https://api.weather.gov/points/38.8951,-77.0364) | Point geometry with the submitted coordinates, grid LWX | 200, passed |
| Cloudflare | [List JD Cloud networks](https://api.cloudflare.com/client/v4/ips?networks=jdcloud) | Success flag and a nonempty list of valid IP networks | 200, passed |
| Vercel | [Get .com registration metadata](https://api.vercel.com/v1/registrar/tlds/com) | English in the supported language map | 200, passed |
| Stripe | [Get US country specification](https://docs.stripe.com/api/country_specs/retrieve) | US country specification, default currency USD | 401, access blocked |

## Run from a checkout

First [save the OpenAPI documents](coverage.md#reproduce) under `runs/interop`. Only the files corresponding to the selected services are needed. For the public checks, use the 2026 GitHub document and the weather, Cloudflare and Vercel documents.

```sh
python3 -S -m scripts.check_live runs/interop \
  --service github --service weather --service cloudflare --service vercel
```

Run all five without credentials to reproduce the recorded check. Expect exit 1 if Stripe denies access. A failed response check, missing document or network error also returns 1. The JSON identifies the stage where each check stopped.

```sh
python3 -S -m scripts.check_live runs/interop
```

To verify Stripe separately, use a terminal with a [Stripe test key](https://docs.stripe.com/api/authentication) authorized to read country specs. Enter it at the hidden prompt. Keep keys out of commands, logs and issues.

```sh
python3 -S -m scripts.check_live runs/interop --service stripe --stripe-test
```

## Scope

For each service, the script compiles the requested operation, rejects warnings, exports a Responses function definition and loads the serialized JSON into `Toolset`. Validation must accept the proposed arguments and reject a specific invalid variation. For example, the weather check changes latitude to 91. Invalid inputs stay local.

The script builds the path and query from the operation and validated arguments, checks the result against a fixed GET destination, then checks the response content type, JSON and fields above. It ignores server URLs in the specifications, follows no redirects and reads no ambient credentials. Only the separate Stripe option can send a test key. The report omits response bodies and headers.

This exercises five request paths. It leaves writes, authorization scopes, other operations, model behavior and full response schemas unverified. A service outage or changed public data can affect a rerun. Normal validation and the unit test suite stay offline.

# Checks against public OpenAPI documents

Tool School 0.3.0 compiled the input schema for each operation in six documents. For each supported operation, the [verification script](../scripts/check_specs.py) generated all four tool formats and checked that the JSON could be written and read without changes. It also validated inline request body examples and exercised nine pairs of accepted and rejected inputs. All nine pairs behaved as expected.

| API document | Operations compiled | Inline body examples accepted |
| --- | ---: | ---: |
| GitHub 2022-11-28 | 1,307 / 1,307 | 440 / 455 |
| GitHub 2026-03-10 | 1,307 / 1,307 | 439 / 455 |
| Stripe 2026-09-30.endive | 612 / 612 | None supplied at the checked location |
| National Weather Service 3.15.0 | 71 / 71 | None supplied at the checked location |
| Vercel | 549 / 554 | 5 / 5 |
| Cloudflare | 4,106 / 4,159 | 189 / 196 |

The checks run locally. They do not measure server behavior, provider acceptance of the schemas or a model’s ability to call the tools. The input pairs are deliberately constructed tests. They include numeric precision and feature flags in weather requests, Stripe payment amounts and metadata, Cloudflare pagination, Vercel project identifiers, and GitHub Markdown and binary bodies.

## Investigate a mismatch

A document can compile and still contain examples that fail its generated contract. GitHub’s newer team-creation example includes `permission` even though the field is absent from the request schema. Other cases involve placeholder uploads, extra fields and overlapping alternatives. Tool School closes top-level object bodies by default and requires base64 for binary inputs. Those choices can reject examples an API server would accept. Inspect the [input rules](openapi.md) and the source before treating an example mismatch as an API defect.

For Vercel, five operations failed because of contradictory enum types, fields required outside a closed object’s declared properties, or bounds on the wrong type. For Cloudflare, 29 operations exceeded the supported reference model and 24 had incompatible constraints or required properties. Select a supported subset with `-o` for a deployment. Review failed operations individually before using them.

## Reproduce

The [GitHub instructions](../examples/github/README.md) explain the API version comparison. To retrieve all six **public data files** from the project root, run the commands below. The CLI itself operates offline. Stripe, Cloudflare and GitHub URLs use fixed commits. The National Weather Service and Vercel publish rolling documents, so compare the hashes before comparing counts.

```sh
mkdir -p runs/interop
base=https://raw.githubusercontent.com/github/rest-api-description/969698b2f8d0d511d3ed208a3868d0772d4f5df6/descriptions/api.github.com
for v in 2022-11-28 2026-03-10; do
  curl -fsSL "$base/api.github.com.$v.json" -o "runs/interop/$v.json"
done
curl -fsSL https://raw.githubusercontent.com/stripe/openapi/2b75040c793dde22a3382eed6054a4bdbcf6e028/openapi/spec3.json -o runs/interop/stripe.json
curl -fsSL https://api.weather.gov/openapi.json -o runs/interop/weather.json
curl -fsSL https://openapi.vercel.sh -o runs/interop/vercel.json
curl -fsSL https://raw.githubusercontent.com/cloudflare/api-schemas/af8642a19274fa0433c04b412c1144eb6d77ba13/openapi.json -o runs/interop/cloudflare.json
python3 -S -m scripts.check_specs runs/interop
```

The script prints counts and hashes and fails on unexpected behavior in the paired input checks or serialization. It reports coverage gaps and example mismatches without treating them as script errors. For a strict CI gate use `python3 -m tool_school catalog runs/interop/stripe.json --check`. For detailed example failures use `python3 -m tool_school catalog runs/interop/2026-03-10.json --check --examples --json` (expected exit 1).

### SHA-256 of the measured files

```text
cd5e8999815ddd9e98e711615dce3003cf3a2bf1fda851f11e607829c42fe809  2022-11-28.json
8a634bfb82cca96f3daf1bd69f1af36d3970b68568c035f8d4b5c8111e945e54  2026-03-10.json
7cff4cc46d0654101a36a3302f7544640f5f73e4f3cad6f264f0e23c19fa1776  stripe.json
0e2f7a9579e26062da8011de3a93d431beb57acfa611b986963ea522660d06d8  weather.json
553baf425da02c457822035253420f6e4bb65bb5cd3ab898fcebd349c8129223  vercel.json
90b168abf757c18c3b4994a925c65bbf5150eba2424c37392edd9c6bd4ce27cf  cloudflare.json
```

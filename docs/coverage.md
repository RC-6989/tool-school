# Checks against public OpenAPI documents

Tool School 0.4.1 compiled **100% of operations in each of the five tested APIs**. The two GitHub rows use different versions of the same API. The [verification script](../scripts/check_specs.py) generated all four output formats, serialized every definition to JSON, parsed it again and loaded each tool into the Python validator.

| Specification | Operations compiled | Operations with warnings | Input pairs passed | Inline body examples accepted |
| --- | ---: | ---: | ---: | ---: |
| GitHub 2022-11-28 | 1,307 / 1,307 | 2 | 3 / 3 | 440 / 455 |
| GitHub 2026-03-10 | 1,307 / 1,307 | 2 | 3 / 3 | 439 / 455 |
| Stripe 2026-09-30.endive | 612 / 612 | 0 | 2 / 2 | None supplied at checked location |
| National Weather Service 3.15.0 | 71 / 71 | 0 | 3 / 3 | None supplied at checked location |
| Vercel | 554 / 554 | 5 | 6 / 6 | 5 / 5 |
| Cloudflare | 4,159 / 4,159 | 25 | 58 / 58 | 189 / 196 |

An operation counts as compiled when Tool School generates its input contract. Each input pair tests one accepted request and one rejected request. All 75 pairs ran against the original contracts and again after reloading each format. They include every one of the 58 operations excluded in version 0.3.0. These are constructed regression cases, separate from vendor-supplied examples.

The tests run offline after obtaining the documents. They measure local compilation and validation. They do not establish that every possible input works, that a live model provider accepts each schema, or that the remote services execute the calls successfully.

The [live checks](live-checks.md) separately sent one GET per service. See the [operation-by-operation warning inventory](schema-warnings.md) for the difference between a compiler error, a missing field type and an impossible request variant.

## Where the coverage changed

- [Recursive cases](../scripts/recursive_cases.py) cover 29 Cloudflare operations. Nested filters, conditions, metadata and field definitions can refer back to their own schemas. Tool School retains those links and checks nested values. Where an API permits arbitrary JSON, the negative case exercises a constrained field in the surrounding request.
- [Constraint cases](../scripts/constraint_cases.py) cover 28 other Cloudflare operations and five Vercel operations. They exercise array limits, object requirements, type checks and contradictory alternatives. Warnings can also arise in operations that compiled in earlier versions.
- Some published schemas leave fields underspecified or put limits on the wrong type. Review the [normalization rules](openapi.md#schema-warnings) before relying on these inputs. In particular, Vercel’s DNS creation operation has valid alternatives alongside three impossible alternatives. SRV, TXT and HTTPS branches require a field their own closed schemas prohibit. Those branches still reject calls. A successful operation count does not imply every variant works.

## Investigate a mismatch

A document can compile and still contain examples that fail its generated contract. GitHub’s newer team-creation example includes `permission` even though the field is absent from the request schema. All seven rejected Cloudflare examples come from `connectivity-services-post` and `connectivity-services-put`. Each matches both alternatives where `oneOf` requires exactly one. The validator reports `failed oneOf: matched 2 of 2 alternatives`. Other cases involve placeholder uploads and extra fields. Tool School closes top-level object bodies by default and requires base64 for binary inputs. Those choices can reject examples an API server would accept. Inspect the [input rules](openapi.md) and the source before treating an example mismatch as an API defect.

Use `python3 -m tool_school catalog runs/interop/vercel.json --check --json` to see the affected operations and field paths. Add `--fail-on-warning` for a release check that treats unresolved assumptions as failures.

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

The script prints counts and hashes. It fails on an uncompiled operation, a serialization or reload error, or an unexpected result in a paired input check. It reports inline example mismatches separately. For a strict CI gate use `python3 -m tool_school catalog runs/interop/stripe.json --check`. For detailed example failures use `python3 -m tool_school catalog runs/interop/2026-03-10.json --check --examples --json` (expected exit 1).

### SHA-256 of the measured files

```text
cd5e8999815ddd9e98e711615dce3003cf3a2bf1fda851f11e607829c42fe809  2022-11-28.json
8a634bfb82cca96f3daf1bd69f1af36d3970b68568c035f8d4b5c8111e945e54  2026-03-10.json
7cff4cc46d0654101a36a3302f7544640f5f73e4f3cad6f264f0e23c19fa1776  stripe.json
0e2f7a9579e26062da8011de3a93d431beb57acfa611b986963ea522660d06d8  weather.json
553baf425da02c457822035253420f6e4bb65bb5cd3ab898fcebd349c8129223  vercel.json
90b168abf757c18c3b4994a925c65bbf5150eba2424c37392edd9c6bd4ce27cf  cloudflare.json
```

# Which requests need review?

The [0.4.0 audit](https://github.com/RC-6989/tool-school/blob/4a5082fc7276a4395d6eb0f61dbaf6d870d85671/docs/coverage.md) counted **32 operations** with **57 warnings**. Multiple fields in the same request can trigger the same rule. The count includes four false alarms from Tool School.

Version 0.4.1 resolves those four warnings. Three operations now have no warning. One still has a misplaced array bound. Checks of alternative request shapes also identified three previously unflagged operations and two more fields in an existing one. That leaves **29 of the original operations plus 3 new ones**, with **58 warnings** across 25 Cloudflare, 5 Vercel and 2 GitHub operations. Both GitHub snapshots have the same two warnings. These counts include GitHub once.

Treat a warning as a decision about input validation. If the cost of accepting the wrong request is high, block the affected tool until the contract has been reviewed. The [live read checks](live-checks.md) do not exercise these write operations.

## Original 27 Cloudflare operations

Each row groups operations that share a rule. Bounds describe what Tool School enforces locally. A limit attached to the wrong type leaves the provider’s intent uncertain.

| Operations | Issue and handling |
| --- | --- |
| `dns-views-for-an-account-create-internal-dns-views` | **Fixed.** An `allOf` branch defines `name` and `zones`. Both are checked against those definitions. |
| `generated:patch:/account_or_zone/account_or_zone_id/firewall/access_rules/rules/rule_id`<br>`ip-access-rules-for-an-account-update-an-ip-access-rule` | **Fixed.** The compiler used to require fields that another branch marked read-only. Requests require `mode` and `configuration`. They must omit `id`, `allowed_modes` and `scope`. |
| `dns-firewall-create-dns-firewall-cluster`<br>`dns-firewall-update-dns-firewall-cluster` | **Fixed on create.** The compiler now recognizes the declarations of `name` and `upstream_ips`. Both operations still put `minLength` on the IP array. Require at least one item when supplied. |
| `accounts-turnstile-widget-create`<br>`accounts-turnstile-widget-update` | `domains` uses `maxLength` on an array. Limit the array to 10 entries. |
| `devices-revoke-devices`<br>`devices-unrevoke-devices` | The request array uses `maxLength`. Limit the array to 200 devices. |
| `keyless-ssl-for-a-zone-create-keyless-ssl-configuration`<br>`keyless-ssl-for-a-zone-edit-keyless-ssl-configuration` | Numeric `port` uses `maxLength`. Apply 65,535 as the upper bound. |
| `magic-gre-tunnels-update-multiple-gre-tunnels`<br>`magic-interconnects-update-multiple-interconnects`<br>`magic-ipsec-tunnels-update-multiple-ipsec-tunnels` | Each request requires `id` without declaring a value schema. Check presence only. |
| `notification-policies-create-a-notification-policy`<br>`notification-policies-update-a-notification-policy` | Each puts `minItems` on the elements of nine filters. Require at least one element per supplied array for `enabled`, `environment`, `event`, `limit`, `product`, `project_id`, `services`, `status` and `traffic_exclusions`. |
| `smart-shield-update-health-check`<br>`worker-script-environment-patch-settings` | Request schemas resemble response envelopes. Apply `uniqueItems` to the `errors` and `messages` arrays instead of individual objects. Verify the expected request envelope before use. |
| `waiting-room-create-waiting-room`<br>`waiting-room-patch-waiting-room`<br>`waiting-room-update-waiting-room` | `uniqueItems` appears on individual strings. Reject duplicates in `enabled_origin_commands`. |
| `wor-batch-create-workflow-instance`<br>`wor-create-new-workflow-instance` | Numeric bounds on string `instance_id` become a length range of 1–100. |
| `zero-trust-lists-create-zero-trust-list`<br>`zero-trust-lists-patch-zero-trust-list`<br>`zero-trust-lists-update-zero-trust-list` | The string `description` uses `minimum: 0`. A minimum length of zero allows an empty string. |
| `zero-trust-seats-update-a-user-seat` | The array repeats its object item’s `required` list. Enforce the list on each object. |

## Original 5 Vercel operations

| Operation | Issue and handling |
| --- | --- |
| `createAiGatewayByokCredential` | `credential` is required without a value schema. Even null meets the presence check. Validate the provider’s credential format separately. |
| `createRecord` | SRV, TXT and HTTPS alternatives require `name` while their closed objects omit it. Those three alternatives remain impossible. Other variants retain their own checks. |
| `createSharedEnvVariable` | Numeric bounds on `evs` become 1–50 entries. The new checks also flag `applyToAllCustomEnvironments` and `customEnvironmentIds` in separate branches that require the keys without defining their types. |
| `deleteSharedEnvVariable` | Numeric bounds on the `ids` array become 1–50 entries. |
| `updateAccessGroupProject` | The `role` enum includes null but its string type excludes null. Accept only the listed strings. |

## Three additional operations found in 0.4.1

| Service and operation | Issue and handling |
| --- | --- |
| Cloudflare `zero-trust-gateway-proxy-endpoints-create-proxy-endpoint` | The IP branch requires `ips` without a value schema. Check presence in that branch. |
| GitHub `campaigns/create-campaign` | A branch requires `secret_scanning_alerts` but the enclosing object forbids it. Reject that variant. The `code_scanning_alerts` branch remains usable. |
| GitHub `repos/update-information-about-pages-site` | One branch requires `public` without a type. Check presence for that branch. |

## Inspect before enabling a tool

After saving the [public specifications](coverage.md#reproduce), inspect the warning paths or block the operation. The second command exits 1 and emits no definitions.

```sh
python3 -m tool_school build runs/interop/vercel.json -o createRecord --format contract
python3 -m tool_school build runs/interop/vercel.json -o createRecord --format responses --fail-on-warning
```

Use a reviewed local specification to supply a missing type or resolve a contradiction. Keep the original document and its hash so the change can be checked against the next upstream release. See [schema warnings](openapi.md#schema-warnings) for the compiler rules.

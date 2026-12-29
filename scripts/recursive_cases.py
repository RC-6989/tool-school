"""Synthetic Cloudflare requests for operations with recursive input schemas.

Each rejection changes one value. Arbitrary JSON fields (KV metadata, flag
context and Rego data) accept every nested JSON type, so their negative cases
exercise constraints on the enclosing request instead.
"""
from copy import deepcopy

CASES = {}
_ACCOUNT = {"account_id": "a" * 32}
_UUID = "00000000-0000-4000-8000-000000000001"


def _case(operation, body, location, invalid, path=_ACCOUNT):
    """Use dot-separated body keys and array indices to identify the mutation."""
    good = {"path": deepcopy(path), "body": deepcopy(body)}
    bad = deepcopy(good)
    node = bad["body"]
    *parents, last = location.split(".")
    for part in parents:
        node = node[int(part) if isinstance(node, list) else part]
    node[int(last) if isinstance(node, list) else last] = invalid
    CASES[operation] = good, bad


for op in ("patch_TagCategoryUpdate", "post_TagCategoryCreate", "patch_LegacyTagCategoryUpdate"):
    fields = [{"key": "regions", "kind": "array", "element": {"key": "region", "kind": "string"}}]
    _case(op, {"name": "Locations", "schema": fields}, "schema.0.element.kind", "text",
          _ACCOUNT if op.startswith("post") else dict(_ACCOUNT, category_uuid=_UUID))

_leaf = {"type": "scalar", "field": "subject", "operator": "==", "value": "Notice"}
_nested = {"type": "group", "operator": "or", "conditions": [_leaf]}
_rule = {"name": "Notices", "condition": {"type": "group", "operator": "and", "conditions": [_nested]}}
for suffix in ("create-email-rule", "validate-email-rule", "update-email-rule",
               "update-pending-email-rule-approval", "resubmit-email-rule-approval"):
    _case("cloudforce-one-" + suffix, _rule, "condition.conditions.0.conditions.0.operator", "invalid",
          _ACCOUNT if suffix.startswith(("create", "validate")) else dict(_ACCOUNT, id=_UUID))

_rego = {"name": "Regions", "import_path": "metadata.regions", "data": {"allowed": [{"region": "west"}]}}
_case("cws-create-rego-metadata", _rego, "data", None)
_case("cws-update-rego-metadata", _rego, "import_path", "regions", dict(_ACCOUNT, rego_metadata_id=_UUID))

_app = dict(_ACCOUNT, app_id="demo")
_flag = dict(_app, flag_key="preview")
_context = {"context": {"user": {"teams": ["docs", "design"]}}}
_case("flagship_evaluate_flag_post", dict(_context, flagKey="preview"), "flagKey", "bad key", _app)
_case("flagship_ofrep_evaluate_flags", _context, "context", ["docs"], _app)
_case("flagship_ofrep_evaluate_flag", _context, "context", "docs", _flag)
_condition = {"attribute": "team", "operator": "equals", "value": "docs"}
_target = {"priority": 1, "serve_variation": "on",
           "conditions": [{"logical_operator": "AND", "clauses": [_condition]}]}
_definition = {"key": "preview", "enabled": True, "default_variation": "off",
               "variations": {"on": True, "off": False}, "rules": [_target]}
for op, route in (("flagship_create_flag", _app), ("flagship_update_flag", _flag)):
    _case(op, _definition, "rules.0.conditions.0.clauses.0.operator", "invalid", route)

_schema = {"fields": [{"name": "event", "type": "struct", "fields": [{"name": "id", "type": "int64"}]}]}
for kind in ("Sinks", "Streams"):
    body = {"name": "events", "schema": _schema}
    if kind == "Sinks":
        body["type"] = "r2"
    _case("postV4AccountsByAccount_idPipelinesV1" + kind, body, "schema.fields.0.fields.0.type", "unknown")

_kv = dict(_ACCOUNT, namespace_id="b" * 32)
_entry = {"value": "visible", "metadata": [["preview", 1], {"active": True}]}
_case("workers-kv-namespace-write-multiple-key-value-pairs", [dict(_entry, key="banner")], "0.value", 1, _kv)
_case("workers-kv-namespace-write-key-value-pair-with-metadata", _entry, "value", False,
      dict(_kv, key_name="banner"))

_filter = {"kind": "filter", "key": "message", "type": "string", "operation": "includes", "value": "demo"}
_filters = {"filters": [{"kind": "group", "filterCombination": "and", "filters": [_filter]}]}
_bad_op = "filters.0.filters.0.operation"
_time = {"from": 1700000000000, "to": 1700000060000}
_query = {"name": "Demo logs", "description": "Find demo events", "parameters": _filters}
_case("queries.post", _query, "parameters." + _bad_op, "invalid")
_case("queries.patch", _query, "parameters." + _bad_op, "invalid", dict(_ACCOUNT, queryId=_UUID))
for op in ("shared.query.post", "telemetry.query"):
    _case(op, {"queryId": _UUID, "timeframe": _time, "parameters": _filters}, "parameters." + _bad_op, "invalid")
for op in ("telemetry.keys.list", "telemetry.live-tail.post"):
    _case(op, _filters, _bad_op, "invalid")
_case("telemetry.values.list", dict(_filters, datasets=["workers"], key="message", type="string",
                                    timeframe=_time), _bad_op, "invalid")

_org = {"organization_id": "c" * 32}
_scope = {"key": "com.cloudflare.api.tenant.unit." + _org["organization_id"],
          "subset_of": [{"key": "com.cloudflare.api.account." + _ACCOUNT["account_id"]}]}
_policy = {"roles": [{"id": "d" * 32}], "scopes": [_scope]}
_member = {"user": {"email": "tester@example.com"}, "policies": [_policy]}
_bad_scope = "policies.0.scopes.0.subset_of.0.key"
_case("Members_create", {"member": _member}, "member." + _bad_scope, 42, _org)
_case("Members_update", {"policies": [_policy]}, _bad_scope, 42, dict(_org, member_id="e" * 32))
_case("Members_batchCreate", {"members": [_member]}, "members.0." + _bad_scope, 42, _org)

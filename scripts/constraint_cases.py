"""Synthetic request pairs for public schema edge cases. No requests are sent.

Each case follows the published input schema, including response-shaped bodies
and misplaced keywords. A schema acceptance is no promise of API acceptance.
"""
from copy import deepcopy

CASES = {}
ACCOUNT = {"account_id": "a" * 32}
ZONE = {"zone_id": "b" * 32}
RESOURCE = "c" * 32
DEVICE = "00000000-0000-4000-8000-000000000001"


def _pair(operation, path, body, rejected):
    def arguments(payload):
        args = {"body": payload}
        if path:
            args["path"] = path
        return deepcopy(args)

    CASES[operation] = (arguments(body), arguments(rejected))


# Vercel. A string enum containing null still intersects the string type.
_pair("updateAccessGroupProject", {"accessGroupIdOrName": "engineering", "projectId": "prj_demo"},
      {"role": "PROJECT_VIEWER"}, {"role": None})
_gateway = {"providerSlug": "example", "name": "offline fixture"}
_pair("createAiGatewayByokCredential", {}, dict(_gateway, credential={"example": "demo"}), _gateway)

# The SRV branch requires name but omits it from its explicitly closed properties.
_pair("createRecord", {"domain": "example.org"},
      {"type": "A", "name": "www", "value": "192.0.2.10"},
      {"type": "SRV", "name": "_sip._tcp",
       "srv": {"weight": 1, "priority": 10, "port": 5060, "target": "sip.example.org"}})
_vars = {"evs": [{"key": "THEME", "value": "light"}]}
_pair("createSharedEnvVariable", {}, dict(_vars, target=["preview"]), _vars)
_pair("deleteSharedEnvVariable", {}, {"ids": ["env_demo"]}, {"ids": [42]})

# Cloudflare. The root array has a redundant object-only required keyword.
_seat = {"seat_uid": DEVICE, "gateway_seat": True}
_pair("zero-trust-seats-update-a-user-seat", ACCOUNT, [dict(_seat, access_seat=False)], [_seat])

_policy = {"name": "Usage", "alert_type": "billing_usage_alert", "enabled": True,
           "mechanisms": {"email": [{"id": "ops@example.org"}]}, "filters": {"enabled": ["true"]}}
_widget = {"name": "Login", "mode": "managed", "domains": ["example.org"]}
_firewall = {"name": "Primary", "upstream_ips": ["192.0.2.4"]}
_list_path = dict(ACCOUNT, list_id=DEVICE)
for _action in ("create", "update"):
    _create = _action == "create"
    _pair(f"notification-policies-{_action}-a-notification-policy",
          ACCOUNT if _create else dict(ACCOUNT, policy_id=RESOURCE),
          _policy, dict(_policy, filters={"enabled": [True]}))
    _pair(f"accounts-turnstile-widget-{_action}", ACCOUNT if _create else dict(ACCOUNT, sitekey=RESOURCE),
          _widget, dict(_widget, domains=[123]))
    _pair(f"dns-firewall-{_action}-dns-firewall-cluster",
          ACCOUNT if _create else dict(ACCOUNT, dns_firewall_id=RESOURCE),
          _firewall, dict(_firewall, upstream_ips=[False]))

for _action in ("revoke", "unrevoke"):
    _pair(f"devices-{_action}-devices", ACCOUNT, [DEVICE], [DEVICE + "0"])

for _action in ("create", "update", "patch"):
    _field = "append" if _action == "patch" else "items"
    _body = {} if _action == "patch" else {"name": "Offices"}
    if _action == "create":
        _body["type"] = "IP"
    _entry = {"value": "192.0.2.10", "description": "Office"}
    _pair(f"zero-trust-lists-{_action}-zero-trust-list", ACCOUNT if _action == "create" else _list_path,
          {**_body, _field: [_entry]}, {**_body, _field: [dict(_entry, description=1)]})

    _room = {"name": "checkout", "host": "shop.example.org", "new_users_per_minute": 250,
             "total_active_users": 1000, "enabled_origin_commands": ["revoke"]}
    _pair(f"waiting-room-{_action}-waiting-room",
          ZONE if _action == "create" else dict(ZONE, waiting_room_id=RESOURCE),
          _room, dict(_room, enabled_origin_commands=["unknown"]))

# These three bodies require id without declaring a property schema for it.
for _resource in ("interconnects", "gre-tunnels", "ipsec-tunnels"):
    _pair(f"magic-{_resource}-update-multiple-{_resource}", ACCOUNT, {"id": RESOURCE}, {})

# The specs actually declare response envelopes as request bodies for these two.
_envelope = {"success": True, "errors": [], "messages": []}
_pair("worker-script-environment-patch-settings",
      dict(ACCOUNT, service_name="demo", environment_name="staging"),
      dict(_envelope, result={"logpush": False}),
      dict(_envelope, result={"logpush": False}, errors=[{"code": 999, "message": "error"}]))
_pair("smart-shield-update-health-check", dict(ZONE, healthcheck_id=RESOURCE),
      dict(_envelope, result={"address": "example.org"}),
      dict(_envelope, result={"address": "example.org"}, messages=[{"code": 1001}]))

_workflow = dict(ACCOUNT, workflow_name="daily-report")
_instance = {"instance_id": "report_01"}
_invalid = {"instance_id": "report/01"}
_pair("wor-create-new-workflow-instance", _workflow, _instance, _invalid)
_pair("wor-batch-create-workflow-instance", _workflow, [_instance], [_instance, _invalid])

_keyless = {"host": "keys.example.org", "port": 2407, "certificate": "synthetic certificate"}
_pair("keyless-ssl-for-a-zone-create-keyless-ssl-configuration", ZONE, _keyless, dict(_keyless, port="2407"))
_pair("keyless-ssl-for-a-zone-edit-keyless-ssl-configuration", dict(ZONE, keyless_certificate_id=RESOURCE),
      {"port": 2407}, {"port": True})


# Fields declared through allOf apply to these PATCH bodies. Inherited
# read-only response fields must be absent from input, even if required above.
_rule = {"mode": "block", "configuration": {"target": "ip", "value": "192.0.2.2"}}
_pair("generated:patch:/account_or_zone/account_or_zone_id/firewall/access_rules/rules/rule_id",
      {"account_or_zone": "accounts", "account_or_zone_id": RESOURCE, "rule_id": RESOURCE},
      _rule, dict(_rule, scope={}))
_pair("ip-access-rules-for-an-account-update-an-ip-access-rule", dict(ACCOUNT, rule_id=RESOURCE),
      _rule, dict(_rule, allowed_modes=["block"]))
_pair("dns-views-for-an-account-create-internal-dns-views", ACCOUNT,
      {"name": "internal", "zones": [RESOURCE]}, {"name": "internal", "zones": ["short"]})
_pair("zero-trust-gateway-proxy-endpoints-create-proxy-endpoint", ACCOUNT,
      {"kind": "ip", "name": "Proxy", "ips": ["192.0.2.10"]}, {"kind": "ip", "name": "Proxy"})

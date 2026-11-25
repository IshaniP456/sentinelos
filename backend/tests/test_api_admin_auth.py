"""Admin authentication on the public API (PRD NFR01, FR07, FR10, FR13).

Two layers are checked here:

* ``require_admin`` in prod mode accepts only claims that an API Gateway
  authorizer established, and only for members of the ``admin`` group.
* The deployable template puts a Cognito authorizer on exactly the three admin
  routes, and no grant-all authorizer exists in the repository.
"""

import importlib
import os
import pathlib
import unittest
from unittest import mock

import yaml

REPO = pathlib.Path(__file__).resolve().parents[2]
TEMPLATE = REPO / "backend" / "api" / "template.yaml"

ADMIN_ROUTES = {
    ("/approvals/{approval_id}", "POST"),
    ("/agents/current/revoke", "POST"),
    ("/demo/reset", "POST"),
}


def _cfn_loader():
    """A YAML loader that tolerates CloudFormation short tags (!Ref, !Sub...)."""

    class Loader(yaml.SafeLoader):
        pass

    def construct(loader, suffix, node):
        if isinstance(node, yaml.ScalarNode):
            return {suffix: loader.construct_scalar(node)}
        if isinstance(node, yaml.SequenceNode):
            return {suffix: loader.construct_sequence(node, deep=True)}
        return {suffix: loader.construct_mapping(node, deep=True)}

    Loader.add_multi_constructor("!", construct)
    return Loader


def _template():
    return yaml.load(TEMPLATE.read_text(), Loader=_cfn_loader())


def _prod_auth():
    with mock.patch.dict(os.environ, {"SENTINEL_AUTH_MODE": "prod"}):
        import backend.api.auth as auth

        return importlib.reload(auth)


def _event(claims=None, shape="rest", headers=None):
    """An API Gateway proxy event as the Lambda sees it after the authorizer."""
    if claims is None:
        authorizer = None
    elif shape == "rest":  # REST API + Cognito user-pool authorizer
        authorizer = {"claims": claims}
    elif shape == "http":  # HTTP API + JWT authorizer
        authorizer = {"jwt": {"claims": claims}}
    else:
        raise ValueError(shape)
    ctx = {} if authorizer is None else {"authorizer": authorizer}
    return {"requestContext": ctx, "headers": headers or {}}


class RequireAdminProdTests(unittest.TestCase):
    def setUp(self):
        self.auth = _prod_auth()
        self.ApiError = self.auth.ApiError

    def assertForbidden(self, event):
        with self.assertRaises(self.ApiError) as caught:
            self.auth.require_admin(event)
        self.assertEqual(caught.exception.code, "FORBIDDEN")
        self.assertEqual(caught.exception.status, 403)

    def test_cognito_admin_is_accepted_and_identified_by_email(self):
        event = _event({"cognito:groups": "admin", "email": "mariam@example.com", "sub": "abc"})
        self.assertEqual(self.auth.require_admin(event), "mariam@example.com")

    def test_admin_among_several_groups_rest_shape(self):
        event = _event({"cognito:groups": "ops,admin", "email": "a@example.com"})
        self.assertEqual(self.auth.require_admin(event), "a@example.com")

    def test_admin_among_several_groups_http_api_shape(self):
        event = _event({"cognito:groups": "[ops admin]", "email": "a@example.com"}, shape="http")
        self.assertEqual(self.auth.require_admin(event), "a@example.com")

    def test_single_group_http_api_shape(self):
        event = _event({"cognito:groups": "[admin]", "email": "a@example.com"}, shape="http")
        self.assertEqual(self.auth.require_admin(event), "a@example.com")

    def test_signed_in_user_outside_admin_group_is_refused(self):
        self.assertForbidden(_event({"cognito:groups": "ops", "email": "op@example.com"}))

    def test_signed_in_user_with_no_groups_is_refused(self):
        self.assertForbidden(_event({"email": "op@example.com", "sub": "abc"}))

    def test_group_name_must_match_exactly(self):
        for groups in ("administrators", "not-admin", "admin2", "[administrators]"):
            with self.subTest(groups=groups):
                self.assertForbidden(_event({"cognito:groups": groups, "email": "x@example.com"}))

    def test_no_authorizer_context_is_refused(self):
        self.assertForbidden(_event(None))
        self.assertForbidden({})

    def test_admin_without_a_verified_identity_is_refused(self):
        self.assertForbidden(_event({"cognito:groups": "admin"}))
        self.assertForbidden(_event({"cognito:groups": "admin", "email": "  "}))

    def test_falls_back_to_sub_when_email_is_absent(self):
        event = _event({"cognito:groups": "admin", "sub": "user-123"})
        self.assertEqual(self.auth.require_admin(event), "user-123")

    def test_caller_supplied_headers_and_body_grant_nothing(self):
        event = _event(
            None,
            headers={
                "X-Admin-Token": "devtoken",
                "Authorization": "Bearer forged",
                "cognito:groups": "admin",
                "role": "admin",
            },
        )
        event["body"] = '{"role": "admin", "groups": ["admin"], "admin": "admin"}'
        self.assertForbidden(event)


class HandlerAdminRouteTests(unittest.TestCase):
    """The three admin routes refuse before touching the backend."""

    def setUp(self):
        _prod_auth()
        import backend.api.handlers as handlers

        self.handlers = importlib.reload(handlers)

    def _call(self, path, claims):
        event = _event(claims)
        event.update({"httpMethod": "POST", "path": path, "body": '{"decision": "APPROVED"}'})
        with mock.patch.object(self.handlers, "get_backend") as get_backend:
            response = self.handlers.handler(event)
        return response, get_backend

    def test_admin_routes_refuse_callers_without_admin_claims(self):
        for path in ("/v1/approvals/appr-1", "/v1/agents/current/revoke", "/v1/demo/reset"):
            for claims in (None, {"cognito:groups": "ops", "email": "op@example.com"}):
                with self.subTest(path=path, claims=claims):
                    response, get_backend = self._call(path, claims)
                    self.assertEqual(response["statusCode"], 403)
                    get_backend.assert_not_called()

    def test_admin_identity_reaches_the_backend(self):
        claims = {"cognito:groups": "admin", "email": "mariam@example.com"}
        response, get_backend = self._call("/v1/agents/current/revoke", claims)
        get_backend.return_value.revoke_agent.assert_called_once_with("mariam@example.com")

    def test_responses_allow_the_authorization_header(self):
        response = self.handlers.handler({"httpMethod": "OPTIONS", "path": "/v1/demo/reset"})
        self.assertIn("Authorization", response["headers"]["Access-Control-Allow-Headers"])


class TemplateTests(unittest.TestCase):
    def setUp(self):
        self.template = _template()
        self.resources = self.template["Resources"]
        self.events = self.resources["ApiFunction"]["Properties"]["Events"]

    def _routes(self):
        return {
            (e["Properties"]["Path"], e["Properties"]["Method"]): e["Properties"].get("Auth")
            for e in self.events.values()
        }

    def test_exactly_the_admin_routes_use_the_cognito_authorizer(self):
        protected = {route for route, auth in self._routes().items() if auth}
        self.assertEqual(protected, ADMIN_ROUTES)
        for route in ADMIN_ROUTES:
            self.assertEqual(self._routes()[route], {"Authorizer": "CognitoAdmin"})

    def test_authorizer_is_the_cognito_user_pool(self):
        auth = self.resources["SentinelApi"]["Properties"]["Auth"]
        self.assertNotIn("DefaultAuthorizer", auth)
        self.assertEqual(
            auth["Authorizers"]["CognitoAdmin"]["UserPoolArn"], {"GetAtt": "AdminUserPool.Arn"}
        )

    def test_each_admin_route_has_an_open_preflight(self):
        routes = self._routes()
        for path, _ in ADMIN_ROUTES:
            self.assertIn((path, "OPTIONS"), routes)
            self.assertIsNone(routes[(path, "OPTIONS")])

    def test_read_route_shadowed_by_an_admin_path_is_redeclared(self):
        # /agents/current becomes a declared resource once .../revoke exists,
        # so its GET no longer reaches {proxy+} unless declared.
        self.assertIn(("/agents/current", "GET"), self._routes())
        self.assertIsNone(self._routes()[("/agents/current", "GET")])

    def test_nobody_can_self_register(self):
        pool = self.resources["AdminUserPool"]["Properties"]
        self.assertIs(pool["AdminCreateUserConfig"]["AllowAdminCreateUserOnly"], True)
        self.assertIs(self.resources["AdminUserPoolClient"]["Properties"]["GenerateSecret"], False)
        self.assertEqual(self.resources["AdminGroup"]["Properties"]["GroupName"], "admin")

    def test_deployed_auth_mode_is_fixed_to_prod(self):
        env = self.resources["ApiFunction"]["Properties"]["Environment"]["Variables"]
        self.assertEqual(env["SENTINEL_AUTH_MODE"], "prod")
        self.assertNotIn("SENTINEL_ADMIN_TOKEN", env)
        self.assertNotIn("AuthMode", self.template["Parameters"])
        self.assertNotIn("AdminToken", self.template["Parameters"])

    def test_gateway_errors_carry_cors_headers(self):
        headers = self.resources["SentinelApi"]["Properties"]["GatewayResponses"]["DEFAULT_4XX"][
            "ResponseParameters"
        ]["Headers"]
        self.assertIn("Access-Control-Allow-Origin", headers)

    def test_no_grant_all_authorizer_ships(self):
        self.assertFalse((REPO / "backend" / "api" / "demo_authorizer.py").exists())
        text = TEMPLATE.read_text()
        self.assertNotIn("demo_authorizer", text)
        for resource in self.resources.values():
            self.assertNotEqual(resource["Type"], "AWS::ApiGateway::Authorizer")


if __name__ == "__main__":
    unittest.main()

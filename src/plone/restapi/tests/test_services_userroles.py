from plone import api
from plone.app.testing import logout
from plone.app.testing import SITE_OWNER_NAME
from plone.app.testing import SITE_OWNER_PASSWORD
from plone.restapi.testing import PLONE_RESTAPI_DX_FUNCTIONAL_TESTING
from plone.restapi.testing import RelativeSession

import transaction
import unittest


class TestUserrolesGet(unittest.TestCase):
    layer = PLONE_RESTAPI_DX_FUNCTIONAL_TESTING

    def setUp(self):
        self.portal = self.layer["portal"]
        self.portal_url = self.portal.absolute_url()

        self.api_session = RelativeSession(self.portal_url, test=self)
        self.api_session.headers.update({"Accept": "application/json"})
        self.api_session.auth = (SITE_OWNER_NAME, SITE_OWNER_PASSWORD)
        self.portal.invokeFactory("Document", id="doc", title="My Document")
        self.doc = self.portal.doc
        transaction.commit()

    def tearDown(self):
        self.api_session.close()

    def set_siteadm(self):
        siteadm_username = "siteadm"
        siteadm_password = "siteadmpassword"
        api.user.create(
            email="siteadm@example.com",
            roles=["Site Administrator"],
            username=siteadm_username,
            password=siteadm_password,
        )
        self.api_session = RelativeSession(self.portal_url, test=self)
        self.api_session.headers.update({"Accept": "application/json"})
        self.api_session.auth = (siteadm_username, siteadm_password)
        self.anon_api_session = RelativeSession(self.portal_url, test=self)
        self.anon_api_session.headers.update({"Accept": "application/json"})
        transaction.commit()

    def test_userroles_endpoint_lists_userroles(self):
        response = self.api_session.get("/doc/@userroles")

        expected = ["Authenticated", "Manager", "Owner"]
        result = response.json()
        self.assertEqual(result["items"], expected)

    def test_userroles_endpoint_has_localroles(self):
        self.set_siteadm()
        api.user.grant_roles(username="siteadm", obj=self.doc, roles=["Contributor"])
        transaction.commit()
        response = self.api_session.get("/doc/@userroles")

        expected = ["Authenticated", "Contributor", "Site Administrator"]
        result = response.json()
        self.assertEqual(result["items"], expected)

        response = self.api_session.get("/@userroles")
        expected = ["Authenticated", "Site Administrator"]
        result = response.json()
        self.assertEqual(result["items"], expected)

    def test_userroles_endpoint_anonymous(self):
        api.content.transition(self.doc, "publish")
        transaction.commit()
        self.set_siteadm()
        response = self.anon_api_session.get("/doc/@userroles")

        expected = ["Anonymous"]
        result = response.json()
        self.assertEqual(result["items"], expected)

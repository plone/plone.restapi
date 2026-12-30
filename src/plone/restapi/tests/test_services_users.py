from contextlib import contextmanager
from DateTime import DateTime
from plone import api
from plone.app.testing import setRoles
from plone.app.testing import SITE_OWNER_NAME
from plone.app.testing import SITE_OWNER_PASSWORD
from plone.app.testing import TEST_USER_ID
from plone.app.testing import TEST_USER_PASSWORD
from plone.registry.interfaces import IRegistry
from plone.restapi.bbb import ISecuritySchema
from plone.restapi.testing import PLONE_RESTAPI_DX_FUNCTIONAL_TESTING
from plone.restapi.testing import RelativeSession
from Products.CMFCore.permissions import SetOwnPassword
from Products.CMFCore.utils import getToolByName
from Products.MailHost.interfaces import IMailHost
from unittest.mock import MagicMock
from unittest.mock import patch
from zope.component import getUtility

import base64
import os
import re
import transaction
import unittest


class TestUnit(unittest.TestCase):
    def test_extract_media_type(self):
        from plone.restapi.services.users.get import _extract_media_type as extract

        self.assertIsNone(extract(None))
        self.assertEqual(extract("text/plain"), "text/plain")
        self.assertEqual(extract("TEXT/PLAIN"), "text/plain")
        self.assertEqual(extract("text / plain"), "text/plain")
        self.assertEqual(extract(" text/plain ; charset=utf-8"), "text/plain")

    def test_is_default_portrait_without_default_portrait(self):
        """A missing default portrait must not raise, but report a mismatch."""
        from plone.restapi.services.users import get as users_get

        portal = MagicMock()
        portal.restrictedTraverse.return_value = None
        with patch.object(users_get, "getSite", return_value=portal):
            self.assertFalse(users_get.isDefaultPortrait(MagicMock()))


class TestUsersEndpoint(unittest.TestCase):
    layer = PLONE_RESTAPI_DX_FUNCTIONAL_TESTING

    def setUp(self):
        self.app = self.layer["app"]
        self.portal = self.layer["portal"]
        self.portal_url = self.portal.absolute_url()
        setRoles(self.portal, TEST_USER_ID, ["Manager"])

        self.mailhost = getUtility(IMailHost)

        self.api_session = RelativeSession(self.portal_url, test=self)
        self.api_session.headers.update({"Accept": "application/json"})
        self.api_session.auth = (SITE_OWNER_NAME, SITE_OWNER_PASSWORD)
        self.anon_api_session = RelativeSession(self.portal_url, test=self)
        self.anon_api_session.headers.update({"Accept": "application/json"})

        api.portal.set_registry_record("plone.enable_user_folders", True)
        api.content.create(
            container=self.portal, type="Folder", id="Members", title="Members"
        )

        transaction.commit()
        properties = {
            "email": "noam.chomsky@example.com",
            "username": "noamchomsky",
            "fullname": "Noam Avram Chomsky",
            "home_page": "web.mit.edu/chomsky",
            "description": "Professor of Linguistics",
            "location": "Cambridge, MA",
        }
        api.user.create(
            email="noam.chomsky@example.com",
            username="noam",
            properties=properties,
            password="password",
        )
        properties = {
            "email": "otheruser@example.com",
            "username": "otheruser",
            "fullname": "Other user",
        }
        api.user.create(
            email="otheruser@example.com",
            username="otheruser",
            properties=properties,
            password="otherpassword",
        )
        api.group.add_user(groupname="Reviewers", username="otheruser")

        transaction.commit()

    def tearDown(self):
        self.api_session.close()
        self.anon_api_session.close()

    @contextmanager
    def makeRealImage(self):
        from Products.PlonePAS.tests import dummy

        import Products.PlonePAS as ppas

        pas_path = os.path.dirname(ppas.__file__)
        path = os.path.join(pas_path, "tool.gif")
        with open(path, "rb") as image:
            yield dummy.FileUpload(dummy.FieldStorage(image))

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
        transaction.commit()

    def create_manager(self):
        api.user.create(
            email="manager@example.com",
            roles=["Manager"],
            username="manager",
            password="managerpassword",
        )
        transaction.commit()

    def test_list_users(self):
        response = self.api_session.get("/@users")

        self.assertEqual(200, response.status_code)
        self.assertEqual(4, len(response.json()["items"]))
        user_ids = [user["id"] for user in response.json()["items"]]
        self.assertIn("admin", user_ids)
        self.assertIn("test_user_1_", user_ids)
        self.assertIn("noam", user_ids)
        noam = [x for x in response.json()["items"] if x.get("username") == "noam"][0]
        self.assertEqual("noam", noam.get("id"))
        self.assertEqual(self.portal.absolute_url() + "/@users/noam", noam.get("@id"))
        self.assertEqual("noam.chomsky@example.com", noam.get("email"))
        self.assertEqual("Noam Avram Chomsky", noam.get("fullname"))
        self.assertEqual("web.mit.edu/chomsky", noam.get("home_page"))  # noqa
        self.assertEqual("Professor of Linguistics", noam.get("description"))  # noqa
        self.assertEqual("Cambridge, MA", noam.get("location"))

    def test_list_users_with_non_integer_limit(self):
        """A limit that is not an integer is a client error, not a 500.

        Every other service parses its integer parameters with parse_int,
        which answers 400 with "Invalid <name>: Not an integer".
        """
        for limit in ["abc", "1.5", "10,20"]:
            with self.subTest(limit=limit):
                response = self.api_session.get(f"/@users?query=noam&limit={limit}")
                self.assertEqual(400, response.status_code)
                self.assertIn("Invalid limit", response.json()["message"])

    def test_list_users_with_valid_limit(self):
        """The values that worked before still work."""
        for limit in ["1", "", "-1"]:
            with self.subTest(limit=limit):
                response = self.api_session.get(f"/@users?query=noam&limit={limit}")
                self.assertEqual(200, response.status_code)

    def test_list_users_without_being_manager(self):
        noam_api_session = RelativeSession(self.portal_url, test=self)
        noam_api_session.headers.update({"Accept": "application/json"})
        noam_api_session.auth = ("noam", "password")

        response = noam_api_session.get("/@users")
        self.assertEqual(response.status_code, 401)
        noam_api_session.close()

    def test_list_users_as_anonymous(self):
        response = self.anon_api_session.get("/@users")
        self.assertEqual(response.status_code, 401)

    def test_list_users_filtered(self):
        response = self.api_session.get(
            "/@users?groups-filter:list=Reviewers&groups-filter:list=Administrators"
        )
        self.assertEqual(200, response.status_code)
        self.assertEqual(1, len(response.json()["items"]))
        user_ids = [user["id"] for user in response.json()["items"]]
        self.assertIn("otheruser", user_ids)

        response = self.api_session.get("/@users?groups-filter:list=Administrators")
        self.assertEqual(200, response.status_code)
        user_ids = [user["id"] for user in response.json()["items"]]
        self.assertNotIn("otheruser", user_ids)

    def test_list_users_via_csv(self):
        resp = self.api_session.get("/@users", headers={"Accept": "text/csv"})

        self.assertEqual(resp.status_code, 200)
        self.assertIn("Content-Disposition", resp.headers)
        self.assertEqual(resp.headers["Content-Type"], "text/csv; charset=utf-8")
        content = b'id,username,fullname,email,roles,groups\r\nadmin,admin,,,Manager,AuthenticatedUsers\r\nnoam,noam,Noam Avram Chomsky,noam.chomsky@example.com,Member,AuthenticatedUsers\r\notheruser,otheruser,Other user,otheruser@example.com,"Member, Reviewer","AuthenticatedUsers, Reviewers"\r\ntest_user_1_,test-user,,,Manager,AuthenticatedUsers\r\n'
        self.assertEqual(resp.content, content)

    def set_many_users(self):
        getUtility(IRegistry)["plone.many_users"] = True
        transaction.commit()

    def test_list_users_with_many_users(self):
        self.set_many_users()
        response = self.api_session.get("/@users")
        self.assertEqual(200, response.status_code)
        self.assertEqual([], response.json()["items"])
        self.assertEqual(0, response.json()["items_total"])

        response = self.api_session.get("/@users?limit=10")
        self.assertEqual(200, response.status_code)
        self.assertEqual([], response.json()["items"])

    def test_list_users_via_csv_with_many_users(self):
        self.set_many_users()
        resp = self.api_session.get("/@users", headers={"Accept": "text/csv"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.content, b"id,username,fullname,email,roles,groups\r\n")

    def test_search_users_with_many_users(self):
        self.set_many_users()
        response = self.api_session.get("/@users?search=noam")
        self.assertEqual(200, response.status_code)
        user_ids = [user["id"] for user in response.json()["items"]]
        self.assertEqual(["noam"], user_ids)

        response = self.api_session.get("/@users?query=noa")
        self.assertEqual(200, response.status_code)
        user_ids = [user["id"] for user in response.json()["items"]]
        self.assertEqual(["noam"], user_ids)

        response = self.api_session.get("/@users?groups-filter:list=Reviewers")
        self.assertEqual(200, response.status_code)
        user_ids = [user["id"] for user in response.json()["items"]]
        self.assertEqual(["otheruser"], user_ids)

    def test_add_user(self):
        response = self.api_session.post(
            "/@users",
            json={
                "username": "howard",
                "email": "howard.zinn@example.com",
                "password": "peopleshistory",
                "roles": ["Contributor"],
            },
        )
        transaction.commit()

        self.assertEqual(201, response.status_code)
        howard = api.user.get(userid="howard")
        self.assertEqual("howard.zinn@example.com", howard.getProperty("email"))
        self.assertIn("Contributor", api.user.get_roles(username="howard"))

    def test_add_user_username_is_required(self):
        response = self.api_session.post("/@users", json={"password": "noamchomsky"})
        transaction.commit()

        self.assertEqual(400, response.status_code)
        self.assertTrue("Property 'User Name' is required" in response.text)

    def test_add_user_password_is_required(self):
        response = self.api_session.post("/@users", json={"username": "noamchomsky"})
        transaction.commit()

        self.assertEqual(400, response.status_code)
        self.assertTrue(
            "You have to either send a password or sendPasswordReset" in response.text
        )

    def test_add_user_email_is_required_if_email_login_is_enabled(self):
        # enable use_email_as_login
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.use_email_as_login = True
        transaction.commit()
        response = self.api_session.post(
            "/@users",
            json={"username": "noam", "password": TEST_USER_PASSWORD},
        )

        self.assertEqual(400, response.status_code)
        self.assertTrue("Property 'User Name' is not allowed" in response.text)

    def test_add_user_email_with_email_login_enabled(self):
        # enable use_email_as_login
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.use_email_as_login = True
        transaction.commit()
        response = self.api_session.post(
            "/@users",
            json={
                "email": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        transaction.commit()

        self.assertEqual(201, response.status_code)
        self.assertTrue(api.user.get(userid="howard.zinn@example.com"))

    def test_username_is_not_allowed_with_email_login_enabled(self):
        # enable use_email_as_login
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.use_email_as_login = True
        transaction.commit()
        response = self.api_session.post(
            "/@users",
            json={
                "username": "howard",
                "email": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        transaction.commit()

        self.assertEqual(400, response.status_code)
        self.assertTrue("Property 'User Name' is not allowed" in response.text)

    def test_add_user_with_email_login_enabled(self):
        # enable use_email_as_login
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.use_email_as_login = True
        transaction.commit()
        response = self.api_session.post(
            "/@users",
            json={
                "email": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        transaction.commit()

        self.assertEqual(201, response.status_code)
        user = api.user.get(userid="howard.zinn@example.com")
        self.assertTrue(user)
        self.assertEqual("howard.zinn@example.com", user.getUserName())
        self.assertEqual("howard.zinn@example.com", user.getProperty("email"))

    def test_add_user_with_sendPasswordRest_sends_email(self):
        response = self.api_session.post(
            "/@users",
            json={
                "username": "howard",
                "email": "howard.zinn@example.com",
                "sendPasswordReset": True,
            },
        )
        transaction.commit()

        self.assertEqual(201, response.status_code)
        msg = self.mailhost.messages[0]
        if isinstance(msg, bytes) and bytes is not str:
            # Python 3 with Products.MailHost 4.10+
            msg = msg.decode("utf-8")
        self.assertTrue("To: howard.zinn@example.com" in msg)

    def test_add_user_send_properties(self):
        response = self.api_session.post(
            "/@users",
            json={
                "username": "howard",
                "password": TEST_USER_PASSWORD,
                "email": "howard.zinn@example.com",
                "fullname": "Howard Zinn",
            },
        )
        transaction.commit()

        self.assertEqual(201, response.status_code)
        member = api.user.get(username="howard")
        self.assertEqual(member.getProperty("fullname"), "Howard Zinn")

    def test_add_anon_user_sends_properties_are_saved(self):
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.enable_self_reg = True
        transaction.commit()

        response = self.anon_api_session.post(
            "/@users",
            json={
                "username": "howard",
                "email": "howard.zinn@example.com",
                "fullname": "Howard Zinn",
            },
        )
        transaction.commit()

        self.assertEqual(201, response.status_code)
        member = api.user.get(username="howard")
        self.assertEqual(member.getProperty("fullname"), "Howard Zinn")

    def test_add_anon_no_roles(self):
        """Make sure anonymous users cannot set their own roles.
        Allowing so would make them Manager.
        """
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.enable_self_reg = True
        transaction.commit()

        response = self.anon_api_session.post(
            "/@users",
            json={
                "username": "howard",
                "email": "howard.zinn@example.com",
                "roles": ["Manager"],
            },
        )
        transaction.commit()

        self.assertEqual(400, response.status_code)
        errors = response.json()["error"]["errors"]
        fields = [x["field"] for x in errors]
        self.assertEqual(["roles"], fields)

    def test_add_user_with_uuid_as_userid_enabled(self):
        # enable use_email_as_login
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.use_email_as_login = True
        security_settings.use_uuid_as_userid = True
        transaction.commit()
        response = self.api_session.post(
            "/@users",
            json={
                "email": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        transaction.commit()

        self.assertEqual(201, response.status_code)
        user_id = response.json()["id"]
        user = api.user.get(userid=user_id)
        self.assertTrue(user)
        self.assertEqual("howard.zinn@example.com", user.getUserName())
        self.assertEqual("howard.zinn@example.com", user.getProperty("email"))

    def test_add_users_via_csv(self):
        """Test POST /@users for CSV upload"""

        content = b'username,email,fullname,description,roles,home_page,password\njdoe,jdoe@example.com,John Doe,Software developer from Berlin,"Member, Contributor",https://jdoe.dev,pass1234\nasmith,asmith@example.com,Alice Smith,Frontend engineer and designer,,https://alice.design,alicePwd!\nbwayne,bwayne@example.com,Bruce Wayne,Tech entrepreneur,,https://wayneenterprises.com,batman42\n'

        resp = self.api_session.post(
            "/@users",
            files={"file": ("users.csv", content, "text/csv")},
        )
        transaction.commit()

        self.assertEqual(resp.status_code, 201)
        jdoe = api.user.get(username="jdoe")
        self.assertEqual(jdoe.getProperty("email"), "jdoe@example.com")
        self.assertTrue(api.user.get_roles("jdoe"), "Member")

    def test_get_user(self):
        response = self.api_session.get("/@users/noam")

        self.assertEqual(response.status_code, 200)
        self.assertEqual("noam", response.json().get("id"))
        self.assertEqual(
            self.portal.absolute_url() + "/@users/noam",
            response.json().get("@id"),
        )
        self.assertEqual("noam.chomsky@example.com", response.json().get("email"))
        self.assertEqual("Noam Avram Chomsky", response.json().get("fullname"))
        self.assertEqual(
            "web.mit.edu/chomsky", response.json().get("home_page")
        )  # noqa
        self.assertEqual(
            "Professor of Linguistics", response.json().get("description")
        )  # noqa
        self.assertEqual("Cambridge, MA", response.json().get("location"))

    def test_get_user_as_anonymous(self):
        response = self.anon_api_session.get("/@users/noam")
        self.assertEqual(response.status_code, 401)

    def test_get_other_user_info_when_logged_in(self):
        noam_api_session = RelativeSession(self.portal_url, test=self)
        noam_api_session.headers.update({"Accept": "application/json"})
        noam_api_session.auth = ("noam", "password")

        response = noam_api_session.get("/@users/otheruser")
        self.assertEqual(response.status_code, 401)
        noam_api_session.close()

    def test_get_user_with_portrait_set(self):
        with self.makeRealImage() as image:
            pm = api.portal.get_tool("portal_membership")
            pm.changeMemberPortrait(image, "noam")
            transaction.commit()

        response = self.api_session.get("/@users/noam")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["portrait"].endswith("/@portrait/noam"))

    def test_get_user_with_portrait_set_and_no_default_portrait(self):
        from plone.restapi.services.users import get as users_get

        with self.makeRealImage() as image:
            pm = api.portal.get_tool("portal_membership")
            pm.changeMemberPortrait(image, "noam")
            transaction.commit()

        with patch.object(users_get, "default_portrait", "no-such-default-portrait"):
            response = self.api_session.get("/@users/noam")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["portrait"].endswith("/@portrait/noam"))

    def test_get_search_user_with_filter(self):
        response = self.api_session.post(
            "/@users",
            json={
                "username": "howard",
                "email": "howard.zinn@example.com",
                "password": "peopleshistory",
            },
        )
        transaction.commit()
        response = self.api_session.get("/@users", params={"query": "noa"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["items"]), 1)
        self.assertEqual("noam", response.json()["items"][0].get("id"))
        self.assertEqual(
            self.portal.absolute_url() + "/@users/noam",
            response.json()["items"][0].get("@id"),
        )
        self.assertEqual(
            "noam.chomsky@example.com", response.json()["items"][0].get("email")
        )
        self.assertEqual(
            "Noam Avram Chomsky", response.json()["items"][0].get("fullname")
        )  # noqa

        response = self.api_session.get("/@users", params={"query": "howa"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["items"]), 1)
        self.assertEqual("howard", response.json()["items"][0].get("id"))

    def test_get_search_user_with_filter_as_anonymous(self):
        response = self.api_session.post(
            "/@users",
            json={
                "username": "howard",
                "email": "howard.zinn@example.com",
                "password": "peopleshistory",
            },
        )
        transaction.commit()
        response = self.anon_api_session.get("/@users", params={"query": "howa"})
        self.assertEqual(response.status_code, 401)

    def test_get_search_user_with_filter_as_unauthorized_user(self):
        response = self.api_session.post(
            "/@users",
            json={
                "username": "howard",
                "email": "howard.zinn@example.com",
                "password": "peopleshistory",
            },
        )
        transaction.commit()
        noam_api_session = RelativeSession(self.portal_url, test=self)
        noam_api_session.headers.update({"Accept": "application/json"})
        noam_api_session.auth = ("noam", "password")

        response = noam_api_session.get("/@users", params={"query": "howa"})
        self.assertEqual(response.status_code, 401)
        noam_api_session.close()

    def test_get_non_existing_user(self):
        response = self.api_session.get("/@users/non-existing-user")

        self.assertEqual(response.status_code, 404)

    def test_update_user(self):
        payload = {
            "fullname": "Noam A. Chomsky",
            "username": "avram",
            "email": "avram.chomsky@example.com",
        }
        response = self.api_session.patch("/@users/noam", json=payload)
        transaction.commit()

        self.assertEqual(response.status_code, 204)
        noam = api.user.get(userid="noam")
        self.assertEqual("noam", noam.getUserId())  # user id never changes
        self.assertEqual("avram", noam.getUserName())
        self.assertEqual("Noam A. Chomsky", noam.getProperty("fullname"))
        self.assertEqual("avram.chomsky@example.com", noam.getProperty("email"))

    def test_user_can_update_himself(self):
        payload = {
            "fullname": "Noam A. Chomsky",
            "username": "noam",
            "email": "avram.chomsky@plone.org",
        }
        self.api_session.auth = ("noam", "password")
        response = self.api_session.patch("/@users/noam", json=payload)

        self.assertEqual(response.status_code, 204)
        transaction.commit()

        noam = api.user.get(userid="noam")
        self.assertEqual("noam", noam.getUserId())  # user id never changes
        self.assertEqual("Noam A. Chomsky", noam.getProperty("fullname"))
        self.assertEqual("avram.chomsky@plone.org", noam.getProperty("email"))

    def test_user_can_update_himself_remove_values(self):
        payload = {
            "fullname": "Noam A. Chomsky",
            "username": "noam",
            "email": "avram.chomsky@plone.org",
            "home_page": None,
        }
        self.api_session.auth = ("noam", "password")
        response = self.api_session.patch("/@users/noam", json=payload)

        self.assertEqual(response.status_code, 204)
        transaction.commit()

        noam = api.user.get(userid="noam")

        self.assertEqual(None, noam.getProperty("home_page"))

    def test_update_roles(self):
        self.assertNotIn("Contributor", api.user.get_roles(username="noam"))

        self.api_session.patch("/@users/noam", json={"roles": {"Contributor": True}})
        transaction.commit()
        self.assertIn("Contributor", api.user.get_roles(username="noam"))

        self.api_session.patch("/@users/noam", json={"roles": {"Contributor": False}})
        transaction.commit()
        self.assertNotIn("Contributor", api.user.get_roles(username="noam"))

    def test_update_user_password(self):
        old_password_hashes = dict(self.portal.acl_users.source_users._user_passwords)
        payload = {"password": TEST_USER_PASSWORD}
        response = self.api_session.patch("/@users/noam", json=payload)
        transaction.commit()

        self.assertEqual(response.status_code, 204)

        new_password_hashes = dict(self.portal.acl_users.source_users._user_passwords)
        self.assertNotEqual(old_password_hashes["noam"], new_password_hashes["noam"])

    def test_update_portrait(self):
        payload = {
            "portrait": {
                "filename": "image.gif",
                "encoding": "base64",
                "data": "R0lGODlhAQABAIAAAP///wAAACwAAAAAAQABAAACAkQBADs=",
                "content-type": "image/gif",
            }
        }
        self.api_session.auth = ("noam", "password")
        response = self.api_session.patch("/@users/noam", json=payload)

        self.assertEqual(response.status_code, 204)
        transaction.commit()

    def _update_portrait_with_svg(self):
        here = os.path.dirname(__file__)
        # icon from https://icons.getbootstrap.com/icons/person/
        path = os.path.join(here, "image.svg")
        with open(path, "rb") as image:
            data = base64.encodebytes(image.read())

        payload = {
            "portrait": {
                "filename": "image.svg",
                "encoding": "base64",
                "data": data,
                "content-type": "image/svg+xml",
            }
        }
        self.api_session.auth = ("noam", "password")
        response = self.api_session.patch("/@users/noam", json=payload)

        self.assertEqual(response.status_code, 204)
        transaction.commit()

    def test_update_portrait_with_svg(self):
        self._update_portrait_with_svg()

        user = self.api_session.get("/@users/noam").json()
        self.assertTrue(user.get("portrait").endswith("/@portrait/noam"))

    def test_update_portrait_with_default_plone_scaling(self):
        payload = {
            "portrait": {
                "filename": "image.gif",
                "encoding": "base64",
                "data": "R0lGODlhAQABAIAAAP///wAAACwAAAAAAQABAAACAkQBADs=",
                "content-type": "image/gif",
                "scale": True,
            }
        }
        self.api_session.auth = ("noam", "password")
        response = self.api_session.patch("/@users/noam", json=payload)

        self.assertEqual(response.status_code, 204)
        transaction.commit()

        user = self.api_session.get("/@users/noam").json()
        self.assertTrue(user.get("portrait").endswith("/@portrait/noam"))

    def test_update_portrait_by_manager(self):
        payload = {
            "portrait": {
                "filename": "image.gif",
                "encoding": "base64",
                "data": "R0lGODlhAQABAIAAAP///wAAACwAAAAAAQABAAACAkQBADs=",
                "content-type": "image/gif",
            }
        }
        response = self.api_session.patch("/@users/noam", json=payload)

        self.assertEqual(response.status_code, 204)
        transaction.commit()

        user = self.api_session.get("/@users/noam").json()
        self.assertTrue(user.get("portrait").endswith("/@portrait/noam"))

    def test_delete_portrait(self):
        with self.makeRealImage() as image:
            pm = api.portal.get_tool("portal_membership")
            pm.changeMemberPortrait(image, "noam")
            transaction.commit()

        user = self.api_session.get("/@users/noam").json()
        self.assertTrue(user["portrait"].endswith("/@portrait/noam"))

        payload = {
            "portrait": None,
        }
        self.api_session.auth = ("noam", "password")
        response = self.api_session.patch("/@users/noam", json=payload)

        self.assertEqual(response.status_code, 204)
        transaction.commit()

        user = self.api_session.get("/@users/noam").json()

        self.assertIsNone(user["portrait"])
        self.assertEqual(self.api_session.get("/@portrait/noam").status_code, 404)

    def test_delete_portrait_by_manager(self):
        with self.makeRealImage() as image:
            pm = api.portal.get_tool("portal_membership")
            pm.changeMemberPortrait(image, "noam")
            transaction.commit()

        user = self.api_session.get("/@users/noam").json()
        self.assertTrue(user["portrait"].endswith("/@portrait/noam"))

        payload = {
            "portrait": None,
        }
        response = self.api_session.patch("/@users/noam", json=payload)

        self.assertEqual(response.status_code, 204)
        transaction.commit()

        user = self.api_session.get("/@users/noam").json()

        self.assertIsNone(user["portrait"])
        self.assertEqual(self.api_session.get("/@portrait/noam").status_code, 404)

    def test_delete_unset_portrait(self):
        for auth in (("noam", "password"), (SITE_OWNER_NAME, SITE_OWNER_PASSWORD)):
            with self.subTest(auth=auth):
                self.api_session.auth = auth
                response = self.api_session.patch(
                    "/@users/noam", json={"portrait": None}
                )

                self.assertEqual(response.status_code, 204)
                transaction.commit()

                user = self.api_session.get("/@users/noam").json()
                self.assertIsNone(user["portrait"])

    def test_update_user_with_portrait_set_without_updating_portrait(self):
        payload = {
            "portrait": {
                "filename": "image.gif",
                "encoding": "base64",
                "data": "R0lGODlhAQABAIAAAP///wAAACwAAAAAAQABAAACAkQBADs=",
                "content-type": "image/gif",
            }
        }
        self.api_session.auth = ("noam", "password")
        response = self.api_session.patch("/@users/noam", json=payload)

        self.assertEqual(response.status_code, 204)
        transaction.commit()

        payload = {
            "fullname": "Noam A. Chomsky",
            "username": "noam",
            "email": "avram.chomsky@plone.org",
            "portrait": "http://localhost:55001/plone/@portrait/noam",
        }
        self.api_session.auth = ("noam", "password")
        response = self.api_session.patch("/@users/noam", json=payload)

        self.assertEqual(response.status_code, 204)
        transaction.commit()

        user = self.api_session.get("/@users/noam").json()
        self.assertTrue(user.get("portrait").endswith("/@portrait/noam"))

    def test_anonymous_user_can_not_update_existing_user(self):
        payload = {
            "fullname": "Noam A. Chomsky",
            "username": "noam",
            "email": "avram.chomsky@plone.org",
        }
        self.api_session.auth = ("noam", "password")
        response = self.anon_api_session.patch("/@users/noam", json=payload)

        self.assertEqual(response.status_code, 401)

    def test_user_can_not_update_another_user(self):
        payload = {
            "fullname": "Noam A. Chomsky",
            "username": "noam",
            "email": "avram.chomsky@plone.org",
        }
        self.api_session.auth = ("otheruser", "otherpassword")
        response = self.api_session.patch("/@users/noam", json=payload)

        self.assertEqual(response.status_code, 403)

    def test_user_requests_password_sends_password_via_mail(self):
        self.api_session.auth = ("noam", "password")
        payload = {}
        response = self.api_session.post("/@users/noam/reset-password", json=payload)
        transaction.commit()

        self.assertEqual(response.status_code, 200)
        # FIXME: Test that mail is sent

    def test_user_can_set_her_own_password(self):
        self.api_session.auth = ("noam", "password")
        self.portal.manage_permission(
            SetOwnPassword, roles=["Authenticated", "Manager"], acquire=False
        )
        transaction.commit()

        payload = {"old_password": "password", "new_password": "new_password"}
        response = self.api_session.post("/@users/noam/reset-password", json=payload)
        transaction.commit()

        self.assertEqual(response.status_code, 200)
        authed = self.portal.acl_users.authenticate("noam", "new_password", {})
        self.assertTrue(authed)

    def test_normal_authenticated_user_cannot_set_other_users_password(self):
        self.api_session.auth = ("noam", "password")
        self.portal.manage_permission(
            SetOwnPassword, roles=["Authenticated", "Manager"], acquire=False
        )
        transaction.commit()

        payload = {"old_password": "password", "new_password": "new_password"}
        response = self.api_session.post(
            "/@users/otheruser/reset-password", json=payload
        )
        transaction.commit()

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"]["type"], "Wrong user")

    def test_user_set_own_password_requires_set_own_password_permission(self):
        self.api_session.auth = ("noam", "password")
        self.portal.manage_permission(SetOwnPassword, roles=["Manager"], acquire=False)
        transaction.commit()

        payload = {"old_password": "password", "new_password": "new_password"}
        response = self.api_session.post("/@users/noam/reset-password", json=payload)
        transaction.commit()

        self.assertEqual(response.status_code, 403)

    def test_user_set_own_password_requires_old_and_new_password(self):
        self.api_session.auth = ("noam", "password")
        payload = {"old_password": "password"}
        response = self.api_session.post("/@users/noam/reset-password", json=payload)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["type"], "Invalid parameters")
        payload = {"new_password": "new_password"}
        response = self.api_session.post("/@users/noam/reset-password", json=payload)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["type"], "Invalid parameters")

    def test_user_set_own_password_checks_old_password(self):
        self.api_session.auth = ("noam", "password")
        payload = {
            "new_password": "new_password",
            "old_password": "wrong_password",
        }
        response = self.api_session.post("/@users/noam/reset-password", json=payload)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"]["type"], "Wrong password")

    def test_user_set_reset_token_requires_new_password(self):
        self.api_session.auth = ("noam", "password")
        payload = {"reset_token": "abc"}
        response = self.api_session.post("/@users/noam/reset-password", json=payload)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["type"], "Invalid parameters")

    def test_reset_with_token(self):
        reset_tool = getToolByName(self.portal, "portal_password_reset")
        reset_info = reset_tool.requestReset("noam")
        token = reset_info["randomstring"]
        transaction.commit()

        payload = {"reset_token": token, "new_password": "new_password"}
        response = self.api_session.post("/@users/noam/reset-password", json=payload)
        transaction.commit()

        self.assertEqual(response.status_code, 200)
        authed = self.portal.acl_users.authenticate("noam", "new_password", {})
        self.assertTrue(authed)

    def test_reset_with_token_validates_password(self):
        reset_tool = getToolByName(self.portal, "portal_password_reset")
        reset_info = reset_tool.requestReset("noam")
        token = reset_info["randomstring"]
        transaction.commit()

        payload = {"reset_token": token, "new_password": "foo"}
        response = self.api_session.post("/@users/noam/reset-password", json=payload)
        transaction.commit()

        self.assertEqual(response.status_code, 400)
        authed = self.portal.acl_users.authenticate("noam", "foo", {})
        self.assertFalse(authed)

    def test_reset_with_uuid_as_userid_and_login_email_using_id(self):
        # enable use_email_as_login
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.use_email_as_login = True
        security_settings.use_uuid_as_userid = True
        transaction.commit()

        response = self.api_session.post(
            "/@users",
            json={
                "email": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        transaction.commit()

        self.assertEqual(201, response.status_code)
        user_id = response.json()["id"]
        user = api.user.get(userid=user_id)
        self.assertTrue(user)

        reset_tool = getToolByName(self.portal, "portal_password_reset")
        reset_info = reset_tool.requestReset(user.id)
        token = reset_info["randomstring"]
        transaction.commit()

        payload = {"reset_token": token, "new_password": "new_password"}
        response = self.api_session.post(
            f"/@users/{user.id}/reset-password", json=payload
        )

        self.assertEqual(response.status_code, 200)

    def test_reset_with_uuid_as_userid_and_login_email_using_mail(self):
        # enable use_email_as_login
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.use_email_as_login = True
        security_settings.use_uuid_as_userid = True
        transaction.commit()

        response = self.api_session.post(
            "/@users",
            json={
                "email": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        transaction.commit()

        self.assertEqual(201, response.status_code)
        user_id = response.json()["id"]
        user = api.user.get(userid=user_id)
        self.assertTrue(user)

        reset_tool = getToolByName(self.portal, "portal_password_reset")
        reset_info = reset_tool.requestReset(user.id)
        token = reset_info["randomstring"]
        transaction.commit()

        payload = {"reset_token": token, "new_password": "new_password"}
        response = self.api_session.post(
            f"/@users/{user.getUserName()}/reset-password", json=payload
        )

        self.assertEqual(response.status_code, 200)

    def test_reset_and_login_email_using_mail(self):
        # enable use_email_as_login
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.use_email_as_login = True
        transaction.commit()

        response = self.api_session.post(
            "/@users",
            json={
                "email": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        transaction.commit()

        self.assertEqual(201, response.status_code)
        user_id = response.json()["id"]
        user = api.user.get(userid=user_id)
        self.assertTrue(user)

        reset_tool = getToolByName(self.portal, "portal_password_reset")
        reset_info = reset_tool.requestReset(user.id)
        token = reset_info["randomstring"]
        transaction.commit()

        payload = {"reset_token": token, "new_password": "new_password"}
        response = self.api_session.post(
            f"/@users/{user.getUserName()}/reset-password", json=payload
        )

        self.assertEqual(response.status_code, 200)

    def test_delete_user(self):
        response = self.api_session.delete("/@users/noam")
        transaction.commit()

        self.assertEqual(response.status_code, 204)
        self.assertEqual(None, api.user.get(userid="noam"))

    def test_delete_user_but_not_memberareas(self):
        mtool = getToolByName(self.portal, "portal_membership")
        mtool.createMemberArea("noam")

        response = self.api_session.delete(
            "/@users/noam", data={"delete_memberareas": 0}
        )
        transaction.commit()

        self.assertEqual(response.status_code, 204)
        self.assertEqual(None, api.user.get(userid="noam"))

        memberfolder = self.portal.get("Members", None)
        self.assertIsNotNone(memberfolder)
        if memberfolder is not None:
            self.assertIn("noam", memberfolder)

    def test_delete_user_but_not_localroles(self):
        self.folder = api.content.create(
            container=self.portal,
            type="Folder",
            id="folder",
            title="My Folder",
        )
        api.user.grant_roles(username="noam", roles=["Reviewer"], obj=self.folder)

        self.assertIn("Reviewer", api.user.get_roles(username="noam", obj=self.folder))

        response = self.api_session.delete(
            "/@users/noam", data={"delete_localroles": 0}
        )
        transaction.commit()

        self.assertEqual(response.status_code, 204)
        self.assertEqual(None, api.user.get(userid="noam"))

        user_local_roles = self.folder.get_local_roles_for_userid(userid="noam")
        self.assertIn("Reviewer", user_local_roles)

    def test_delete_deletes_localroles(self):
        response = self.api_session.delete("/@users/noam?delete_localroles=0")
        transaction.commit()

        self.assertEqual(response.status_code, 204)
        self.assertEqual(None, api.user.get(userid="noam"))

    def test_delete_non_existing_user(self):
        response = self.api_session.delete("/@users/non-existing-user")
        transaction.commit()

        self.assertEqual(response.status_code, 404)

    def test_anonymous_requires_enable_self_reg(self):
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.enable_self_reg = False
        transaction.commit()

        response = self.anon_api_session.post(
            "/@users", json={"password": "noamchomsky"}
        )
        transaction.commit()

        self.assertEqual(403, response.status_code)

        security_settings.enable_self_reg = True
        transaction.commit()

        response = self.anon_api_session.post(
            "/@users",
            json={
                "username": "new_user",
                "email": "avram.chomsky@example.com",
            },
        )
        transaction.commit()

        self.assertEqual(201, response.status_code)

    def test_anonymous_without_enable_user_pwd_choice_sends_mail(self):
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.enable_self_reg = True
        transaction.commit()

        response = self.anon_api_session.post(
            "/@users",
            json={
                "username": "new_user",
                "email": "avram.chomsky@example.com",
            },
        )
        transaction.commit()

        self.assertEqual(201, response.status_code)
        msg = self.mailhost.messages[0]
        if isinstance(msg, bytes) and bytes is not str:
            # Python 3 with Products.MailHost 4.10+
            msg = msg.decode("utf-8")
        self.assertTrue("To: avram.chomsky@example.com" in msg)

    def test_anonymous_with_sendPasswordReset_sends_mail(self):
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.enable_self_reg = True
        security_settings.use_email_as_login = True
        transaction.commit()

        response = self.anon_api_session.post(
            "/@users",
            json={
                "fullname": "Jane Doe",
                "email": "avram.chomsky@example.com",
                "sendPasswordReset": True,
            },
        )
        transaction.commit()

        self.assertEqual(201, response.status_code)
        msg = self.mailhost.messages[0]
        if isinstance(msg, bytes) and bytes is not str:
            # Python 3 with Products.MailHost 4.10+
            msg = msg.decode("utf-8")
        self.assertTrue("To: avram.chomsky@example.com" in msg)

    def test_anonymous_can_set_password_with_enable_user_pwd_choice(self):
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.enable_self_reg = True
        transaction.commit()

        response = self.anon_api_session.post(
            "/@users",
            json={
                "username": "new_user",
                "email": "avram.chomsky@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        transaction.commit()

        self.assertEqual(400, response.status_code)
        self.assertTrue("Property 'Password' is not allowed" in response.text)

        security_settings.enable_user_pwd_choice = True
        transaction.commit()

        response = self.anon_api_session.post(
            "/@users",
            json={
                "username": "new_user",
                "email": "avram.chomsky@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        transaction.commit()

        self.assertEqual(201, response.status_code)

    def test_anonymous_with_enable_user_pwd_choice_doent_send_email(self):
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.enable_self_reg = True
        security_settings.enable_user_pwd_choice = True
        transaction.commit()

        response = self.anon_api_session.post(
            "/@users",
            json={
                "username": "new_user",
                "email": "avram.chomsky@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        transaction.commit()

        self.assertEqual(self.mailhost.messages, [])
        self.assertEqual(201, response.status_code)

    def test_anonymous_with_enable_user_sets_only_member_role(self):
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.enable_self_reg = True
        security_settings.enable_user_pwd_choice = True
        transaction.commit()

        response = self.anon_api_session.post(
            "/@users",
            json={
                "username": "new_user",
                "email": "avram.chomsky@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )

        response = response.json()
        self.assertIn("Member", response["roles"])
        self.assertEqual(1, len(response["roles"]))

    def test_add_user_no_roles_sets_member_as_sensible_default(self):
        response = self.api_session.post(
            "/@users",
            json={
                "username": "howard",
                "email": "howard.zinn@example.com",
                "password": "peopleshistory",
            },
        )
        transaction.commit()

        self.assertEqual(201, response.status_code)

        response = response.json()

        self.assertIn("Member", response["roles"])
        self.assertEqual(1, len(response["roles"]))

    def test_get_own_user_portrait(self):
        with self.makeRealImage() as image:
            pm = api.portal.get_tool("portal_membership")
            pm.changeMemberPortrait(image, "noam")
            transaction.commit()

        self.assertEqual("noam", pm.getPersonalPortrait("noam").getId())

        noam_api_session = RelativeSession(self.portal_url, test=self)
        noam_api_session.headers.update({"Accept": "application/json"})
        noam_api_session.auth = ("noam", "password")

        response = noam_api_session.get(
            "/@portrait",
        )

        self.assertEqual(200, response.status_code)
        self.assertEqual(response.headers["Content-Type"], "image/gif")
        noam_api_session.close()

    def test_get_own_user_portrait_with_svg(self):
        self._update_portrait_with_svg()

        noam_api_session = RelativeSession(self.portal_url, test=self)
        noam_api_session.headers.update({"Accept": "application/json"})
        noam_api_session.auth = ("noam", "password")

        response = noam_api_session.get("/@portrait")

        self.assertEqual(200, response.status_code)
        self.assertEqual(response.headers["Content-Type"], "image/svg+xml")
        self.assertEqual(
            response.headers["Content-Disposition"],
            "attachment; filename*=UTF-8''noam.svg",
        )
        noam_api_session.close()

    def test_get_own_user_portrait_logged_out(self):
        response = self.anon_api_session.get(
            "/@portrait",
        )

        self.assertEqual(404, response.status_code)

    def test_get_user_portrait_not_set(self):
        response = self.anon_api_session.get(
            "/@portrait/noam",
        )

        self.assertEqual(404, response.status_code)

    def test_get_user_portrait(self):
        with self.makeRealImage() as image:
            pm = api.portal.get_tool("portal_membership")
            # Note: if you would set an SVG in this way, this would give a
            # PIL.UnidentifiedImageError, which is what happens in ClassicUI
            # as well.
            pm.changeMemberPortrait(image, "noam")
            transaction.commit()

        response = self.api_session.get(
            "/@portrait/noam",
        )

        self.assertEqual(200, response.status_code)
        self.assertEqual(response.headers["Content-Type"], "image/gif")
        self.assertIsNone(response.headers.get("Content-Disposition"))

    def test_get_user_portrait_with_svg(self):
        # If we would upload an SVG in the same way as in
        # test_get_user_portrait, with pm.changeMemberPortrait,
        # this would actually give PIL.UnidentifiedImageError,
        # which is what happens in ClassicUI as well.
        # So update it with a restapi call instead.
        self._update_portrait_with_svg()

        response = self.api_session.get(
            "/@portrait/noam",
        )

        self.assertEqual(200, response.status_code)
        self.assertEqual(response.headers["Content-Type"], "image/svg+xml")
        self.assertEqual(
            response.headers["Content-Disposition"],
            "attachment; filename*=UTF-8''noam.svg",
        )

    def test_get_user_portrait_anonymous(self):
        with self.makeRealImage() as image:
            pm = api.portal.get_tool("portal_membership")
            pm.changeMemberPortrait(image, "admin")
            transaction.commit()

        response = self.anon_api_session.get(
            "/@portrait/admin",
        )

        self.assertEqual(200, response.status_code)
        self.assertEqual(response.headers["Content-Type"], "image/gif")
        self.assertIsNone(response.headers.get("Content-Disposition"))

    def test_get_user_portrait_if_email_login_enabled(self):
        # enable use_email_as_login
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.use_email_as_login = True
        transaction.commit()

        response = self.api_session.post(
            "/@users",
            json={
                "email": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        transaction.commit()

        with self.makeRealImage() as image:
            pm = api.portal.get_tool("portal_membership")
            pm.changeMemberPortrait(image, "howard.zinn@example.com")
            transaction.commit()

        response = self.api_session.get("/@users/howard.zinn@example.com")
        self.assertEqual(200, response.status_code)
        portrait_url = response.json()["portrait"]
        urlre = re.match(r".*/@portrait/(.*)", portrait_url)
        portrait = urlre.group(1)

        response = self.api_session.get(
            f"/@portrait/{portrait}",
        )

        self.assertEqual(200, response.status_code)
        self.assertEqual(response.headers["Content-Type"], "image/gif")

    def test_get_user_default_portrait(self):
        response = self.anon_api_session.get(
            "/@portrait/admin",
        )
        self.assertEqual(404, response.status_code)

    def test_user_with_datetime(self):
        """test that when using a datetime field in the user schema
        the endpoints works correctly
        """
        from plone.app.users.browser.schemaeditor import applySchema

        member_schema = """
            <model xmlns="http://namespaces.plone.org/supermodel/schema"
                xmlns:form="http://namespaces.plone.org/supermodel/form"
                xmlns:users="http://namespaces.plone.org/supermodel/users"
                xmlns:i18n="http://xml.zope.org/namespaces/i18n"
                i18n:domain="plone">
              <schema name="member-fields">
                <field name="birthdate" type="zope.schema.Date"
                         users:forms="In User Profile">
                  <description i18n:translate="help_birthdate">
                    Birthdate
                  </description>
                  <required>False</required>
                  <title i18n:translate="label_birthdate">Birthdate</title>
                </field>
                <field name="registration_datetime" type="zope.schema.Datetime"
                         users:forms="In User Profile">
                  <description i18n:translate="help_registration_datetime">
                    Registration datetime
                  </description>
                  <required>False</required>
                  <title i18n:translate="label_registration_datetime">Registration datetime</title>
                </field>
              </schema>
            </model>
        """
        applySchema(member_schema)
        api.user.create(
            email="donald.duck@example.com",
            username="donald",
            properties={
                "birthdate": DateTime("2022-01-10"),
                "registration_datetime": DateTime("2022-01-10 14:00:00"),
            },
        )
        transaction.commit()

        response = self.api_session.get("/@users/donald")
        self.assertEqual(200, response.status_code)
        self.assertIn("birthdate", response.json())
        self.assertIn("registration_datetime", response.json())

    def test_get_users_filtering(self):
        self.api_session.post(
            "/@users",
            json={
                "username": "user2",
                "password": "secret123",
                "email": "user2@example.com",
            },
        )

        self.api_session.post(
            "/@users",
            json={
                "username": "user1",
                "password": "secret123",
                "email": "user1@example.com",
            },
        )

        self.api_session.post(
            "/@users",
            json={
                "username": "foobar",
                "password": "secret123",
                "email": "foobar@example.com",
            },
        )
        transaction.commit()

        # Test with query parameter (passes id="user" as kwarg to searchUsers)
        response = self.api_session.get("/@users?query=user")

        self.assertEqual(response.status_code, 200)
        data = response.json()

        # Verify only users with "user" in username are returned
        usernames = [item["username"] for item in data["items"]]
        self.assertIn("user1", usernames)
        self.assertIn("user2", usernames)
        self.assertNotIn("foobar", usernames)

        # Verify user1 comes before user2 (sorted by username since no fullname)
        user1_index = usernames.index("user1")
        user2_index = usernames.index("user2")
        self.assertLess(user1_index, user2_index)

    def test_siteadm_not_update_manager(self):
        self.set_siteadm()
        payload = {
            "roles": {
                "Contributor": False,
                "Editor": False,
                "Reviewer": False,
                "Manager": True,
                "Member": True,
                "Reader": False,
                "Site Administrator": False,
            }
        }

        self.api_session.patch("/@users/noam", json=payload)
        transaction.commit()

        noam = api.user.get(userid="noam")
        self.assertNotIn("Manager", noam.getRoles())

    def test_manager_update_manager(self):
        payload = {
            "roles": {
                "Contributor": False,
                "Editor": False,
                "Reviewer": False,
                "Manager": True,
                "Member": True,
                "Reader": False,
                "Site Administrator": False,
            }
        }

        self.api_session.patch("/@users/noam", json=payload)
        transaction.commit()

        noam = api.user.get(userid="noam")
        self.assertIn("Manager", noam.getRoles())

    def test_siteadm_not_delete_manager(self):
        self.set_siteadm()
        api.user.grant_roles(username="noam", roles=["Manager"])
        transaction.commit()
        self.api_session.delete("/@users/noam")
        transaction.commit()

        self.assertIsNotNone(api.user.get(userid="noam"))

    def test_siteadm_not_add_manager(self):
        self.set_siteadm()
        self.api_session.post(
            "/@users",
            json={
                "username": "howard",
                "email": "howard.zinn2@example.com",
                "password": "peopleshistory",
                "roles": ["Manager"],
            },
        )
        transaction.commit()

        self.assertIsNone(api.user.get(userid="howard"))

    def test_siteadm_not_change_manager_password(self):
        self.set_siteadm()
        self.create_manager()
        self.api_session.patch(
            "/@users/manager",
            json={
                "password": "newmanagerpassword",
            },
        )
        transaction.commit()

        response = self.api_session.post(
            "/@login",
            json={
                "login": "manager",
                "password": "newmanagerpassword",
            },
        )

        self.assertEqual(
            "Wrong login and/or password.", response.json()["error"]["message"]
        )

    def test_siteadm_not_change_manager_email(self):
        self.set_siteadm()
        self.create_manager()
        self.api_session.patch(
            "/@users/manager",
            json={
                "email": "newmanageremail@test.com",
            },
        )
        transaction.commit()

        self.assertEqual(
            "manager@example.com", api.user.get(userid="manager").getProperty("email")
        )

    def test_manager_changes_email_when_login_with_email(self):
        """test that when login with email is enabled and a manager changes a user's email
        they can log in with the new email
        """
        # enable use_email_as_login
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.use_email_as_login = True
        transaction.commit()
        # Create a user
        response = self.api_session.post(
            "/@users",
            json={
                "email": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(response.ok)
        userid = response.json()["id"]

        transaction.commit()
        anon_response = self.anon_api_session.post(
            "/@login",
            json={
                "login": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(anon_response.ok)

        email_change_response = self.api_session.patch(
            f"/@users/{userid}",
            json={
                "email": "new_email@example.com",
            },
        )
        self.assertTrue(email_change_response.ok)
        new_login_with_old_email_response = self.anon_api_session.post(
            "/@login",
            json={
                "login": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertFalse(new_login_with_old_email_response.ok)
        new_login_with_new_email_response = self.anon_api_session.post(
            "/@login",
            json={
                "login": "new_email@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(new_login_with_new_email_response.ok)

    def test_user_changes_email_when_login_with_email(self):
        """test that when login with email is enabled and the user changes their email
        they can log in with the new email
        """
        # enable use_email_as_login
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.use_email_as_login = True
        transaction.commit()
        # Create a user
        response = self.api_session.post(
            "/@users",
            json={
                "email": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(response.ok)
        userid = response.json()["id"]

        transaction.commit()
        anon_response = self.anon_api_session.post(
            "/@login",
            json={
                "login": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(anon_response.ok)
        auth_token = anon_response.json().get("token")

        user_api_session = RelativeSession(self.portal_url, test=self)
        user_api_session.headers.update({"Accept": "application/json"})
        user_api_session.headers.update({"Authorization": f"Bearer {auth_token}"})

        email_change_response = user_api_session.patch(
            f"/@users/{userid}",
            json={"email": "new_email@example.com"},
        )

        self.assertTrue(email_change_response.ok)
        new_login_with_old_email_response = self.anon_api_session.post(
            "/@login",
            json={
                "login": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertFalse(new_login_with_old_email_response.ok)
        new_login_with_new_email_response = self.anon_api_session.post(
            "/@login",
            json={
                "login": "new_email@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(new_login_with_new_email_response.ok)

    def test_manager_changes_email_when_login_with_email_and_uuid_userids(self):
        """test that when login with email is enabled and a manager changes a user's email
        they can log in with the new email.

        The site is configured to save userids as uuid

        """
        # enable use_email_as_login
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.use_email_as_login = True
        security_settings.use_uuid_as_userid = True
        transaction.commit()
        # Create a user
        response = self.api_session.post(
            "/@users",
            json={
                "email": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(response.ok)
        userid = response.json()["id"]
        transaction.commit()
        anon_response = self.anon_api_session.post(
            "/@login",
            json={
                "login": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(anon_response.ok)

        email_change_response = self.api_session.patch(
            f"/@users/{userid}",
            json={
                "email": "new_email@example.com",
            },
        )
        self.assertTrue(email_change_response.ok)
        new_login_with_old_email_response = self.anon_api_session.post(
            "/@login",
            json={
                "login": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertFalse(new_login_with_old_email_response.ok)
        new_login_with_new_email_response = self.anon_api_session.post(
            "/@login",
            json={
                "login": "new_email@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(new_login_with_new_email_response.ok)

    def test_user_changes_email_when_login_with_email_and_uuid_userids(self):
        """test that when login with email is enabled and the user changes their email
        they can log in with the new email

        The site is configured to save userids as uuid

        """
        # enable use_email_as_login
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.use_email_as_login = True
        security_settings.use_uuid_as_userid = True

        transaction.commit()
        # Create a user
        response = self.api_session.post(
            "/@users",
            json={
                "email": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(response.ok)
        userid = response.json()["id"]
        transaction.commit()
        anon_response = self.anon_api_session.post(
            "/@login",
            json={
                "login": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(anon_response.ok)
        auth_token = anon_response.json().get("token")

        user_api_session = RelativeSession(self.portal_url, test=self)
        user_api_session.headers.update({"Accept": "application/json"})
        user_api_session.headers.update({"Authorization": f"Bearer {auth_token}"})

        email_change_response = user_api_session.patch(
            f"/@users/{userid}",
            json={"email": "new_email@example.com"},
        )

        self.assertTrue(email_change_response.ok)
        new_login_with_old_email_response = self.anon_api_session.post(
            "/@login",
            json={
                "login": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertFalse(new_login_with_old_email_response.ok)
        new_login_with_new_email_response = self.anon_api_session.post(
            "/@login",
            json={
                "login": "new_email@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(new_login_with_new_email_response.ok)

    def test_manager_changes_email_to_existing_when_login_with_email(self):
        """test that when login with email is enabled and a manager tries to change a user's email
        to a previously existing one
        """
        # enable use_email_as_login
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.use_email_as_login = True
        transaction.commit()

        # Create user 1
        response = self.api_session.post(
            "/@users",
            json={
                "email": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(response.ok)
        userid = response.json()["id"]

        # Create user 2
        response = self.api_session.post(
            "/@users",
            json={
                "email": "second@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(response.ok)

        transaction.commit()

        # Log in
        anon_response = self.anon_api_session.post(
            "/@login",
            json={
                "login": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(anon_response.ok)

        # try to change the email to an existing one, it should fail
        email_change_response = self.api_session.patch(
            f"/@users/{userid}",
            json={
                "email": "second@example.com",
            },
        )
        self.assertFalse(email_change_response.ok)
        self.assertEqual(email_change_response.status_code, 400)
        email_change_response_json = email_change_response.json()
        self.assertEqual(
            email_change_response_json.get("error", {}).get("message"),
            "Cannot update login name of user to 'second@example.com'.",
        )

        # Email was not changed, so log in with the old one
        new_login_with_old_email_response = self.anon_api_session.post(
            "/@login",
            json={
                "login": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(new_login_with_old_email_response.ok)

    def test_user_changes_email_to_existing_one_when_login_with_email(self):
        """test that when login with email is enabled and the user changes their email
        they can log in with the new email
        """
        # enable use_email_as_login
        registry = getUtility(IRegistry)
        security_settings = registry.forInterface(ISecuritySchema, prefix="plone")
        security_settings.use_email_as_login = True
        transaction.commit()

        # Create user 1
        response = self.api_session.post(
            "/@users",
            json={
                "email": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(response.ok)
        userid = response.json()["id"]

        # Create user 2
        response = self.api_session.post(
            "/@users",
            json={
                "email": "second@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(response.ok)
        transaction.commit()

        # log in with email
        anon_response = self.anon_api_session.post(
            "/@login",
            json={
                "login": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(anon_response.ok)
        auth_token = anon_response.json().get("token")

        user_api_session = RelativeSession(self.portal_url, test=self)
        user_api_session.headers.update({"Accept": "application/json"})
        user_api_session.headers.update({"Authorization": f"Bearer {auth_token}"})

        # try to change e-mail to an existing one, it should fail
        email_change_response = user_api_session.patch(
            f"/@users/{userid}",
            json={"email": "second@example.com"},
        )

        self.assertEqual(email_change_response.status_code, 400)
        email_change_response_json = email_change_response.json()
        self.assertEqual(
            email_change_response_json.get("error", {}).get("message"),
            "Cannot update login name of user to 'second@example.com'.",
        )

        # email was not changed, so log in with the old one
        new_login_with_old_email_response = self.anon_api_session.post(
            "/@login",
            json={
                "login": "howard.zinn@example.com",
                "password": TEST_USER_PASSWORD,
            },
        )
        self.assertTrue(new_login_with_old_email_response.ok)

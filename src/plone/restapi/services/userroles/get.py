from plone.restapi.interfaces import IExpandableElement
from plone.restapi.services import Service
from Products.CMFCore.utils import getToolByName
from zope.component import adapter
from zope.interface import implementer
from zope.interface import Interface


@implementer(IExpandableElement)
@adapter(Interface, Interface)
class Userroles:
    def __init__(self, context, request):
        self.context = context
        self.request = request

    def __call__(self, expand=False):
        result = {"userroles": {"@id": f"{self.context.absolute_url()}/@userroles"}}
        if not expand:
            return result

        portal_membership = getToolByName(self.context, "portal_membership")
        if portal_membership.isAnonymousUser():
            result["userroles"]["items"] = ["Anonymous"]
            return result

        user = portal_membership.getAuthenticatedMember()
        result["userroles"]["items"] = sorted(
            list(set(user.getRolesInContext(self.context)))
        )
        return result


class UserrolesGet(Service):
    def reply(self):
        userroles = Userroles(self.context, self.request)
        return userroles(expand=True)["userroles"]

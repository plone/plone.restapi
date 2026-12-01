from plone.restapi.interfaces import IExpandableElement
from plone.restapi.services import Service
from Products.CMFCore.utils import getToolByName
from zope.component import adapter
from zope.interface import implementer
from zope.interface import Interface


@implementer(IExpandableElement)
@adapter(Interface, Interface)
class Localroles:
    def __init__(self, context, request):
        self.context = context
        self.request = request

    def __call__(self, expand=False):
        result = {"localroles": {"@id": f"{self.context.absolute_url()}/@localroles"}}
        if not expand:
            return result

        portal_membership = getToolByName(self.context, "portal_membership")
        if portal_membership.isAnonymousUser():
            return result

        user = portal_membership.getAuthenticatedMember()
        result["localroles"] = sorted(user.getRolesInContext(self.context))
        return result


class LocalrolesGet(Service):

    def reply(self):
        localroles = Localroles(self.context, self.request)
        return localroles(expand=True)["localroles"]

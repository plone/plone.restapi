from AccessControl import getSecurityManager
from plone.app.dexterity.behaviors.constrains import ACQUIRE
from plone.app.dexterity.behaviors.constrains import DISABLED
from plone.app.dexterity.behaviors.constrains import ENABLED
from plone.restapi.bbb import ISelectableConstrainTypes
from Products.CMFCore.permissions import ModifyPortalContent
from zope.i18n import translate

MODE_TO_NAME = {
    ACQUIRE: "acquire",
    DISABLED: "disabled",
    ENABLED: "enabled",
}
NAME_TO_MODE = {name: mode for mode, name in MODE_TO_NAME.items()}


def get_constrain_adapter(context):
    return ISelectableConstrainTypes(context, None)


def _default_addable_types(adapter, request=None):
    addable_types = []
    for fti in sorted(adapter.getDefaultAddableTypes(), key=lambda fti: fti.getId()):
        title = fti.Title()
        if request is not None:
            title = translate(title, context=request)
        addable_types.append({"id": fti.getId(), "title": title})
    return addable_types


def serialize_constraints(context, request=None):
    adapter = get_constrain_adapter(context)
    result = {
        "@id": f"{context.absolute_url()}/@constraints",
        "addable_types": [],
        "can_edit": False,
        "configurable": adapter is not None,
        "immediately_addable_types": [],
        "locally_allowed_types": [],
        "mode": None,
    }
    if adapter is None:
        return result

    # PATCH also requires the service-level Modify portal content permission,
    # on top of Modify constrain types checked by canSetConstrainTypes().
    result["can_edit"] = bool(
        adapter.canSetConstrainTypes()
        and getSecurityManager().checkPermission(ModifyPortalContent, context)
    )
    result["mode"] = MODE_TO_NAME.get(adapter.getConstrainTypesMode())
    result["addable_types"] = _default_addable_types(adapter, request=request)
    result["locally_allowed_types"] = sorted(adapter.getLocallyAllowedTypes())
    result["immediately_addable_types"] = sorted(adapter.getImmediatelyAddableTypes())
    return result

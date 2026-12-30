from functools import reduce
from plone.restapi.exceptions import QueryParsingError
from Products.ZCatalog.Catalog import CatalogError
from Products.ZCTextIndex.ParseTree import ParseError

# Errors for a query the catalog cannot use, for example a value that is not
# a date for a date index, or an index option the index does not know.
# The search services answer them with a 400 Bad Request.
QUERY_ERRORS = (CatalogError, ParseError, QueryParsingError, ValueError)


def unflatten_dotted_dict(dct):
    """Reconstructs nesting for a dict that has been flattened to one level.

    Further nesting is indicated by dots in the key names: Keys will be merged
    together into sub-dicts based on their longest common prefix.

    Example:

    >>> dct = {
    ...     'a.b.X': 1,
    ...     'a.b.Y': 2,
    ...     'a.foo': 3,
    ...     'bar': 4,
    ... }
    >>>
    >>> unflatten_dotted_dict(dct)

    {'a': {'b': {'X': 1,
                 'Y': 2},
           'foo': 3},
     'bar': 4}
    """

    def create_or_get(dct, key):
        value = dct.get(key)
        if value is None:
            value = dct[key] = {}
        elif not isinstance(value, dict):
            value = dct[key] = {"query": value}
        return value

    result = {}

    for key, value in dct.items():
        key_segments = key.split(".")
        # Create nested dicts from parent keys, if any
        inner = reduce(create_or_get, [result] + key_segments[:-1])
        # Assign value to terminal key
        inner[key_segments[-1]] = value

    return result

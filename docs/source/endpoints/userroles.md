---
myst:
  html_meta:
    "description": "Get the current users roles for the current page with plone.restapi."
    "property=og:description": "Get the current users roles for the current page with plone.restapi."
    "property=og:title": "User roles"
    "keywords": "Plone, plone.restapi, REST, API, User roles"
---

(userroles)=

# User roles

Get the current users roles for the current page.
This is a combination of global roles of the user with roles that the user may have on the current page.
User that are not logged in have the role "Anonymous".

```{eval-rst}
..  http:example:: curl httpie python-requests
    :request: ../../../src/plone/restapi/tests/http-examples/userroles.req
```

Example response:

```{literalinclude} ../../../src/plone/restapi/tests/http-examples/userroles.resp
:language: http
```


## Expansion

This endpoint can be used with the {doc}`../usage/expansion` mechanism which allows getting more information about a content item in one query, avoiding unnecessary requests.

If a simple GET request is made on the content item, a new entry will be shown on the @components entry with the URL of the @userroles endpoint.

In a standard site when querying the front-page:

```{eval-rst}
..  http:example:: curl httpie python-requests
    :request: ../../../src/plone/restapi/tests/http-examples/userroles_expander.req
```

Example response:

```{literalinclude} ../../../src/plone/restapi/tests/http-examples/userroles_expander.resp
:language: http
```

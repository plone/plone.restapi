---
myst:
  html_meta:
    "description": "Get the local roles of the current user for the current page with plone.restapi."
    "property=og:description": "Get the local roles of the current user for the current page with plone.restapi."
    "property=og:title": "Local roles"
    "keywords": "Plone, plone.restapi, REST, API, Local roles"
---

(localroles)=

# Local roles

Get the local roles of the current user for the current page:

```{eval-rst}
..  http:example:: curl httpie python-requests
    :request: ../../../src/plone/restapi/tests/http-examples/localroles.req
```

Example response:

```{literalinclude} ../../../src/plone/restapi/tests/http-examples/localroles.resp
:language: http
```


## Expansion

This endpoint can be used with the {doc}`../usage/expansion` mechanism which allows getting more information about a content item in one query, avoiding unnecessary requests.

If a simple GET request is made on the content item, a new entry will be shown on the @components entry with the URL of the @localroles endpoint.

In a standard site when querying the front-page:

```{eval-rst}
..  http:example:: curl httpie python-requests
    :request: ../../../src/plone/restapi/tests/http-examples/localroles_expander.req
```

Example response:

```{literalinclude} ../../../src/plone/restapi/tests/http-examples/localroles_expander.resp
:language: http
```

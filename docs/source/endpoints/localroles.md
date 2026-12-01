---
myst:
  html_meta:
    "description": "Get the local roles of the current user for the current page with plone.restapi."
    "property=og:description": "Get the local roles of the current user for the current page with plone.restapi."
    "property=og:title": "Local roles"
    "keywords": "Plone, plone.restapi, REST, API, Local roles"
---

(breadcrumbs)=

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

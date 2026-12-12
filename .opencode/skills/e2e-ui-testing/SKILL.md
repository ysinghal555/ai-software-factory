---
name: e2e-ui-testing
description: How to write browser end-to-end tests for factory projects (pytest + Playwright, APP_BASE_URL) so every button and form is proven to work, not just the backend.
---

# Browser e2e tests (factory projects)

Backend unit tests cannot catch a button that is never wired to a handler. Every UI
project therefore needs browser tests in `e2e/`, and the factory runs them itself:
`python factory/core/cli.py test run --project <id> --suite e2e`.

## Rules
1. Copy `templates/e2e_conftest.py` to `<workspace>/e2e/conftest.py`. It provides the
   `base_url`, `browser` and `page` fixtures, and fails the test on any uncaught page error.
2. Never start the server yourself and never hard-code a port: the factory starts the app
   from `factory.json` and passes its URL in `APP_BASE_URL`.
3. Write one test per journey in the `## UI Workflows` section of requirements.md.
4. For **every** button or control, assert the network call and the visible result:
   ```python
   def test_add_task(page, base_url):
       page.set_default_timeout(5000)
       page.goto(base_url + "/")
       page.fill("#new-task", "buy milk")
       with page.expect_request(lambda r: r.url.endswith("/api/tasks") and r.method == "POST"):
           page.click("#add-btn")
       page.wait_for_selector("li:has-text('buy milk')")
   ```
5. Include negative cases (empty input shows an error, server error shows a message).
6. Use stable selectors (`#id`, `data-testid`), short timeouts, and no `sleep`.

## Also enforced by the factory
- `ui-check`: a static wiring check that flags controls whose looked-up variable is never used,
  interactive ids nothing references, and JavaScript lookups of ids that don't exist.
- `crawl`: a real browser clicks every visible control and fails any control with no request,
  no DOM change, no handler call and no navigation, and fails on console errors.
- Frontend code must call the API with relative URLs (`fetch('/api/...')`).

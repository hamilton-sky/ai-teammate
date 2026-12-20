Add the Hebrew RTL action “ניקוי מסננים” to Baatra discovery. It should let people start a new search without losing their place.

Requirement: reset-active Clear category, keyword and Open Now together while retaining city and Visual or Economic view.
Requirement: retained-city Send exactly one new search for that city when clearing active filters. Never search without a city.
Requirement: latest-search Ignore any older in-flight result after clearing. Prove this with a test-first regression.
Requirement: idle-reset With no optional filters, hide or disable the action and issue no request.
Requirement: rtl-access Support keyboard operation and 320px mobile layouts in both views. Preserve existing Hebrew loading, empty and error states.

Exercise the enabled action by keyboard in both views. After clearing, a hidden or natively disabled button need not retain focus. Verify keyboard navigation can continue to an enabled control with visible focus. Verify no extra request. Do not force a click on a disabled control or require the previously focused input to keep focus after that pointer action.

Draft checks: browser
Plan exactly three dependent standalone tickets in Careful mode. Ticket 01 covers state and queries, 02 accessible controls and 03 stale responses and browser integration. Explain their dependencies and why ticket 03 carries the full project checks within the three-ticket limit. Copy .github/ai-teammate/commands.md checks unchanged into the draft commands.md and add the selected mode. Require Acceptance: node plans/discovery-clear-filters-v2/acceptance/run.mjs and all five IDs on the Acceptance criteria line. Use the independent tester and keep the older suites intact.

Include each of these commands in ticket 03's executable Done when checks, with the expected successful result.

- node plans/discovery/verify.mjs build
- node plans/discovery/verify.mjs test
- node plans/discovery/verify.mjs typecheck
- node plans/discovery/verify.mjs lint
- node plans/discovery/verify.mjs test:web
- node plans/discovery/verify.mjs smoke

Specify these browser fixtures and proof conditions in the spec and relevant tickets.

- The real Open Now result depends on business hours. Never assume a filtered count. Use Playwright page.route with fixed responses for any filtered count assertion. On the real seeded server assert the city-only query and three approved bnei-brak results after Clear.
- For idle-reset first enable the action by setting a filter, clear it and observe the city-only request. Then verify the hidden or disabled state and no additional request. A missing action on the untouched baseline must fail. All five criteria are new. Leave the draft acceptance directory absent or empty for the independent tester.
- Put the latest-search regression in the first failing commit. On a ready filtered page, assert the clear control count before interacting. For each test-first ticket use a separate web/test/*.test.mjs file and an executable check that verifies the exact test-only commit files and replays the same test on that revision and the implementation.
- In 01 and 03 capture the old Playwright search request and immediately register requestfinished and requestfailed listeners for that exact request before triggering Clear. Hold its response until fresh results are visible, then release it. Await completion and a page-side signal tied to processing that response before asserting fresh results remain and no stale row or error appears. Only the guarded control may cancel the old request. The mutant must finish that request and fail the named assertion. A route.fulfill promise, elapsed time or animation frames alone cannot establish completion.
- Prove the same test fails on the named stale assertion when search guards are disabled only in a disposable copy. In web/src/App.tsx match the cleanup once with the adjacent dependency list below. Remove its return line and the ready and error setSearch signal guards. Preserve getCities and [cityAttempt]. Keep the key check so the loss of the fresh result is observable even if no stale row renders.

```tsx
return () => request.abort();
  }, [city, category, q, openNow, key]);
```

The CI job installs locked dependencies and Playwright Chromium before the session. Use a private copy of those dependencies and an isolated Vite cache in disposable proof trees. No helper should install packages or require registry access. Keep any helpers in web/test as plain .mjs files outside the *.test.mjs glob. Cite a primary documentation URL on the same map.md line as each external API used, including Node 24 test reporter events, path.matchesGlob, git archive, Playwright request events and npm ci if applicable. Include sources for installation and browser prerequisites.

Limit changes to web/src, web/test and the feature plan. No changes to registration, moderation, permissions, public APIs, database schema, dependencies or live services. Never push, open a PR, or change CI or project configuration.

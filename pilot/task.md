Add the Hebrew RTL action “ניקוי מסננים” to Baatra discovery. It should let people start a new search without losing their place.

Requirement: reset-active Clear category, keyword and Open Now together while retaining city and Visual or Economic view.
Requirement: retained-city Send exactly one new search for that city when clearing active filters. Never search without a city.
Requirement: latest-search Ignore any older in-flight result after clearing. Prove this with a test-first regression.
Requirement: idle-reset With no optional filters, hide or disable the action and issue no request.
Requirement: rtl-access Support keyboard operation and 320px mobile layouts in both views. Preserve existing Hebrew loading, empty and error states.

Exercise the enabled action by keyboard in both views. After clearing, a hidden or natively disabled button need not retain focus. Verify keyboard navigation can continue to an enabled control with visible focus. Verify no extra request. Do not force a click on a disabled control or require the previously focused input to keep focus after that pointer action.

Plan three dependent tickets for state and query behavior, accessible controls, and stale responses with browser integration. Use standalone tickets in Careful mode. Explain each dependency. In spec.md start one unbulleted line with `Grouping: tickets ` followed by the reason. Use only comma-separated paths in Touches fields. Put annotations such as (new) in the body. Use an independent tester. Copy the project checks from .github/ai-teammate/commands.md into the draft commands.md and add the selected mode. Require Acceptance: node plans/discovery-clear-filters-v2/acceptance/run.mjs and name all five IDs on the Acceptance criteria line. Follow the existing acceptance runner conventions. Keep the older suites intact.

Make the proof reproducible from Git after a fresh runner restores a handoff. For each test-first ticket, include an executable Done when check that verifies the test-only commit's exact files and reruns the same test against that revision and the implementation. Use named assertions on a ready page. A timeout, a setup error or a note in the Answer cannot prove a regression. Put the latest-search test in the first failing commit and also demonstrate that it catches stale results when the search guards alone are removed in a disposable copy. Preserve city loading. List builder proof helpers in Touches under web/test with plain .mjs filenames outside the *.test.mjs glob. The independent tester owns the feature acceptance directory.

Limit changes to web/src, web/test and the feature plan. No changes to registration, moderation, permissions, public APIs, database schema, dependencies or live services. Never push, open a PR, or change CI or project configuration.

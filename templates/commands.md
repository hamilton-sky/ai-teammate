# Copy into your repo as .github/ai-teammate/commands.md and edit.
# feature-flow runs these after every ticket, on the teammate's runner,
# before anything is pushed. Keep them fast and free of secrets: no
# browsers, databases or paid API calls. Your own workflows run the rest.
Build: `npm run build`
Test: `npm test`
Lint: `npm run lint`
Smoke: `npm run build`

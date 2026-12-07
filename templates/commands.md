# Copy into your repo as .github/ai-teammate/commands.md and edit.
#
# feature-flow runs Build, Lint and Quick after every ticket, and Test every
# few tickets and at the end. A plain command runs on the teammate's own
# machine. `teammate-run <Name>` sends the check to every machine named in
# its "<Name> on <os>:" lines, side by side, and passes only if all pass.
# A line for the teammate's own kind of machine runs there, with no new machine.

# The teammate's own machine: linux (default), windows or macos.
Runs on: linux

Build: `npm run build`
Lint: `npm run lint`
Quick: `npm test -- --changed`
Smoke: `npm run build`

Test: `teammate-run Test`
Test on linux: `npm test`
Test on windows: `npm test`
Setup on windows: `npm ci`

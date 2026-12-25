# Skill costs

## CI
- Pull request checks must finish within 10 minutes, counting time queued for a runner.
- Anything slower, or on runners that can queue that long (macOS), runs only on pushes to `main` and by hand, and `deploy` must not `need` it. See `collector-macos` in `.github/workflows/ci.yml`.
- So a pull request doesn't test the collector on macOS. After merging a collector change, check that `collector-macos` passed on `main`.

## Tickets
- When you start work on a GitHub issue, set its project board Status to "In Progress".
- When it is merged or closed, set its Status to "Done".
- Push your work and merge your own PRs once checks pass, unless Joe asked otherwise. Changes to sign-in, secrets or personal data get a separate review by another agent before merging.

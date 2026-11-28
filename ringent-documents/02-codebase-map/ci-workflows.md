# CI and automation workflows

Generated from `.github/workflows`. Shows each workflow's name and what triggers it.

| File | Name | Triggers |
|---|---|---|
| `api-tests.yml` | API tests | workflow_dispatch, pull_request |
| `docker-image.yml` | Build and Push Docker Images | release, push, workflow_dispatch |
| `e2e.yml` | E2E | workflow_dispatch |
| `load-test.yml` | Load test | workflow_dispatch |
| `pr-conventional-labeler.yml` | PR Conventional Labeler | pull_request_target |
| `pre-pr-drift-check.yml` | Pre-PR drift check | pull_request |
| `regenerate.yml` | Regenerate code | workflow_dispatch |
| `security-scan.yml` | Security scan | workflow_dispatch, schedule, pull_request |
| `ui-checks.yml` | UI checks | workflow_dispatch, pull_request |

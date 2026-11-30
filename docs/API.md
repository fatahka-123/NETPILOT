# API structure

Base URL: `/api/v1/`. Every app is mounted at `/api/v1/<app>/`. Full machine-readable spec: [`openapi.yaml`](openapi.yaml) (OpenAPI 3, regenerated with `python manage.py spectacular --file ../docs/openapi.yaml` against PostgreSQL — integer limits differ on SQLite — and checked in CI). Interactive docs at `/api/docs/` (Swagger UI) and `/api/redoc/`.

## Conventions

- **Auth:** `Authorization: Bearer <access JWT>` (from `POST /api/v1/accounts/login/`; refresh with `POST /api/v1/accounts/refresh/`). Edge agents use `Authorization: Agent <token>`; backup clients `Backup <token>`; Prometheus `Bearer <METRICS_TOKEN>` on `/metrics/`.
- **Lists** are paginated: `?page=`, `?page_size=` (max 200) → `{count, next, previous, results}`. Search with `?search=`, filter with field params, sort with `?ordering=`.
- **Exports:** endpoints named `report`/`export` return CSV by default or PDF with `?format_type=pdf`.
- **Errors:** `{"detail": "…"}` or field errors `{"field": ["…"]}`; 401 unauthenticated, 403 missing permission code, 404 outside owner scope, 429 throttled.
- **Permissions:** each endpoint requires a permission code (see [RBAC.md](RBAC.md)) or owner scope; public endpoints are marked `AllowAny` in the spec.
- **Money** is KES as decimal strings; **phones** are accepted in any Kenyan format and stored as `2547XXXXXXXX`; times are ISO-8601 (Africa/Nairobi).
- **Webhooks in:** M-Pesa `POST /api/v1/payments/mpesa/callback/<kind>/<token>/` (kind = stk | c2b_validation | c2b_confirmation | reversal).
- **WebSockets:** `ws/noc/?token=<jwt>` (staff, network events), `ws/me/?token=<jwt>` (per-user events).

## Endpoints by module

### `academy` (48 paths)

| Path | Methods |
|---|---|
| `/api/v1/academy/admin-report/` | GET |
| `/api/v1/academy/assignments/` | GET POST |
| `/api/v1/academy/assignments/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/academy/categories/` | GET POST |
| `/api/v1/academy/categories/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/academy/certificates/{id}/pdf/` | GET |
| `/api/v1/academy/courses/` | GET POST |
| `/api/v1/academy/courses/my_learning/` | GET |
| `/api/v1/academy/courses/recommended/` | GET |
| `/api/v1/academy/courses/{slug}/` | DELETE GET PATCH PUT |
| `/api/v1/academy/courses/{slug}/ai_tutor/` | POST |
| `/api/v1/academy/courses/{slug}/analytics/` | GET |
| `/api/v1/academy/courses/{slug}/enroll/` | POST |
| `/api/v1/academy/courses/{slug}/review/` | POST |
| `/api/v1/academy/courses/{slug}/save/` | POST |
| `/api/v1/academy/courses/{slug}/submit_for_review/` | POST |
| `/api/v1/academy/earnings/` | GET |
| `/api/v1/academy/earnings/{id}/` | GET |
| `/api/v1/academy/enrollments/` | GET |
| `/api/v1/academy/enrollments/{id}/` | GET |
| `/api/v1/academy/instructors/` | GET POST |
| `/api/v1/academy/instructors/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/academy/instructors/{id}/decide/` | POST |
| `/api/v1/academy/lessons/` | GET POST |
| `/api/v1/academy/lessons/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/academy/lessons/{id}/complete/` | POST |
| `/api/v1/academy/licenses/` | GET POST |
| `/api/v1/academy/licenses/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/academy/live-classes/` | GET POST |
| `/api/v1/academy/live-classes/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/academy/paths/` | GET POST |
| `/api/v1/academy/paths/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/academy/posts/` | GET POST |
| `/api/v1/academy/posts/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/academy/questions/` | GET POST |
| `/api/v1/academy/questions/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/academy/quizzes/` | GET POST |
| `/api/v1/academy/quizzes/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/academy/quizzes/{id}/attempt/` | POST |
| `/api/v1/academy/reports/` | GET POST |
| `/api/v1/academy/reports/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/academy/reports/{id}/resolve/` | POST |
| `/api/v1/academy/submissions/` | GET POST |
| `/api/v1/academy/submissions/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/academy/submissions/{id}/grade/` | POST |
| `/api/v1/academy/threads/` | GET POST |
| `/api/v1/academy/threads/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/academy/verify/{code}/` | GET |

### `accounts` (31 paths)

| Path | Methods |
|---|---|
| `/api/v1/accounts/change-password/` | POST |
| `/api/v1/accounts/departments/` | GET POST |
| `/api/v1/accounts/departments/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/accounts/employees/` | GET POST |
| `/api/v1/accounts/employees/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/accounts/employees/{id}/performance/` | GET |
| `/api/v1/accounts/login-events/` | GET |
| `/api/v1/accounts/login-events/{id}/` | GET |
| `/api/v1/accounts/login/` | POST |
| `/api/v1/accounts/logout/` | POST |
| `/api/v1/accounts/me/` | GET PATCH |
| `/api/v1/accounts/mfa/` | DELETE GET POST |
| `/api/v1/accounts/password-reset/` | POST |
| `/api/v1/accounts/password-reset/confirm/` | POST |
| `/api/v1/accounts/refresh/` | POST |
| `/api/v1/accounts/register/` | POST |
| `/api/v1/accounts/roles/` | GET |
| `/api/v1/accounts/roles/matrix/` | GET |
| `/api/v1/accounts/roles/{id}/` | GET PATCH |
| `/api/v1/accounts/security-history/` | GET |
| `/api/v1/accounts/security-history/{id}/` | GET |
| `/api/v1/accounts/sessions/` | GET |
| `/api/v1/accounts/sessions/{id}/` | GET |
| `/api/v1/accounts/sessions/{id}/revoke/` | POST |
| `/api/v1/accounts/shifts/` | GET POST |
| `/api/v1/accounts/shifts/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/accounts/staff-activities/` | GET |
| `/api/v1/accounts/staff-activities/{id}/` | GET |
| `/api/v1/accounts/users/` | GET POST |
| `/api/v1/accounts/users/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/accounts/verify-phone/` | POST PUT |

### `ai` (12 paths)

| Path | Methods |
|---|---|
| `/api/v1/ai/chat/` | POST |
| `/api/v1/ai/conversations/` | GET |
| `/api/v1/ai/conversations/{id}/` | DELETE GET |
| `/api/v1/ai/forecasts/` | GET |
| `/api/v1/ai/forecasts/{id}/` | GET |
| `/api/v1/ai/knowledge/` | GET POST |
| `/api/v1/ai/knowledge/search/` | GET |
| `/api/v1/ai/knowledge/{slug}/` | DELETE GET PATCH PUT |
| `/api/v1/ai/knowledge/{slug}/vote/` | POST |
| `/api/v1/ai/predictive/{kind}/` | GET |
| `/api/v1/ai/tool-executions/` | GET |
| `/api/v1/ai/tool-executions/{id}/` | GET |

### `analytics` (3 paths)

| Path | Methods |
|---|---|
| `/api/v1/analytics/bi/` | GET |
| `/api/v1/analytics/executive/` | GET |
| `/api/v1/analytics/reports/{kind}/` | GET |

### `business` (16 paths)

| Path | Methods |
|---|---|
| `/api/v1/business/accounts/` | GET POST |
| `/api/v1/business/accounts/dashboard/` | GET |
| `/api/v1/business/accounts/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/business/accounts/{id}/sla/` | GET |
| `/api/v1/business/admins/` | GET POST |
| `/api/v1/business/admins/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/business/branches/` | GET POST |
| `/api/v1/business/branches/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/business/employee-access/` | GET POST |
| `/api/v1/business/employee-access/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/business/guest-networks/` | GET POST |
| `/api/v1/business/guest-networks/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/business/productivity-services/` | GET POST |
| `/api/v1/business/productivity-services/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/business/service-requests/` | GET POST |
| `/api/v1/business/service-requests/{id}/` | DELETE GET PATCH PUT |

### `careers` (30 paths)

| Path | Methods |
|---|---|
| `/api/v1/careers/alerts/` | GET POST |
| `/api/v1/careers/alerts/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/careers/applications/` | GET POST |
| `/api/v1/careers/applications/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/careers/applications/{id}/set_status/` | POST |
| `/api/v1/careers/applications/{id}/withdraw/` | POST |
| `/api/v1/careers/assistant/` | POST |
| `/api/v1/careers/client-inquiries/` | GET POST |
| `/api/v1/careers/client-inquiries/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/careers/employers/` | GET POST |
| `/api/v1/careers/employers/analytics/` | GET |
| `/api/v1/careers/employers/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/careers/employers/{id}/verify/` | POST |
| `/api/v1/careers/freelance-services/` | GET POST |
| `/api/v1/careers/freelance-services/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/careers/jobs/` | GET POST |
| `/api/v1/careers/jobs/recommended/` | GET |
| `/api/v1/careers/jobs/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/careers/jobs/{id}/moderate/` | POST |
| `/api/v1/careers/jobs/{id}/report/` | POST |
| `/api/v1/careers/jobs/{id}/save/` | POST |
| `/api/v1/careers/jobs/{id}/skills_gap/` | GET |
| `/api/v1/careers/profiles/` | GET POST |
| `/api/v1/careers/profiles/me/` | GET PATCH |
| `/api/v1/careers/profiles/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/careers/reports/` | GET POST |
| `/api/v1/careers/reports/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/careers/reports/{id}/handle/` | POST |
| `/api/v1/careers/saved/` | GET POST |
| `/api/v1/careers/saved/{id}/` | DELETE GET PATCH PUT |

### `catalog` (8 paths)

| Path | Methods |
|---|---|
| `/api/v1/catalog/bundles/` | GET POST |
| `/api/v1/catalog/bundles/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/catalog/products/` | GET POST |
| `/api/v1/catalog/products/quote/` | POST |
| `/api/v1/catalog/products/recommend/` | POST |
| `/api/v1/catalog/products/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/catalog/promotions/` | GET POST |
| `/api/v1/catalog/promotions/{id}/` | DELETE GET PATCH PUT |

### `cloud` (24 paths)

| Path | Methods |
|---|---|
| `/api/v1/cloud/access-logs/` | GET |
| `/api/v1/cloud/access-logs/{id}/` | GET |
| `/api/v1/cloud/account/` | GET |
| `/api/v1/cloud/backup-client/report/` | POST |
| `/api/v1/cloud/backups/` | GET POST |
| `/api/v1/cloud/backups/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/cloud/files/` | GET POST |
| `/api/v1/cloud/files/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/cloud/files/{id}/download/` | GET |
| `/api/v1/cloud/files/{id}/restore/` | POST |
| `/api/v1/cloud/files/{id}/restore_version/` | POST |
| `/api/v1/cloud/files/{id}/versions/` | GET |
| `/api/v1/cloud/folders/` | GET POST |
| `/api/v1/cloud/folders/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/cloud/plans/` | GET POST |
| `/api/v1/cloud/plans/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/cloud/report/` | GET |
| `/api/v1/cloud/s/{token}/` | POST |
| `/api/v1/cloud/shared-with-me/` | GET |
| `/api/v1/cloud/shares/` | GET POST |
| `/api/v1/cloud/shares/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/cloud/shares/{id}/revoke/` | POST |
| `/api/v1/cloud/team/` | GET POST |
| `/api/v1/cloud/team/{id}/` | DELETE GET PATCH PUT |

### `community` (31 paths)

| Path | Methods |
|---|---|
| `/api/v1/community/business-reviews/` | GET POST |
| `/api/v1/community/business-reviews/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/community/business-reviews/{id}/moderate/` | POST |
| `/api/v1/community/businesses/` | GET POST |
| `/api/v1/community/businesses/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/community/businesses/{id}/moderate/` | POST |
| `/api/v1/community/businesses/{id}/verify/` | POST |
| `/api/v1/community/comments/` | GET POST |
| `/api/v1/community/comments/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/community/comments/{id}/moderate/` | POST |
| `/api/v1/community/events/` | GET POST |
| `/api/v1/community/events/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/community/events/{id}/moderate/` | POST |
| `/api/v1/community/events/{id}/register/` | POST |
| `/api/v1/community/events/{id}/unregister/` | POST |
| `/api/v1/community/feedback/` | GET POST |
| `/api/v1/community/feedback/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/community/flags/` | GET POST |
| `/api/v1/community/flags/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/community/flags/{id}/handle/` | POST |
| `/api/v1/community/listings/` | GET POST |
| `/api/v1/community/listings/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/community/listings/{id}/contact/` | POST |
| `/api/v1/community/listings/{id}/moderate/` | POST |
| `/api/v1/community/polls/` | GET POST |
| `/api/v1/community/polls/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/community/polls/{id}/moderate/` | POST |
| `/api/v1/community/polls/{id}/vote/` | POST |
| `/api/v1/community/posts/` | GET POST |
| `/api/v1/community/posts/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/community/posts/{id}/moderate/` | POST |

### `core` (24 paths)

| Path | Methods |
|---|---|
| `/api/v1/core/announcements/` | GET POST |
| `/api/v1/core/announcements/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/core/attachments/` | GET POST |
| `/api/v1/core/attachments/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/core/audit-logs/` | GET |
| `/api/v1/core/audit-logs/export/` | GET |
| `/api/v1/core/audit-logs/{id}/` | GET |
| `/api/v1/core/company/` | GET POST |
| `/api/v1/core/company/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/core/integration-logs/` | GET |
| `/api/v1/core/integration-logs/{id}/` | GET |
| `/api/v1/core/integrations/` | GET POST |
| `/api/v1/core/integrations/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/core/integrations/{id}/test/` | POST |
| `/api/v1/core/privacy-requests/` | GET POST |
| `/api/v1/core/privacy-requests/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/core/privacy-requests/{id}/fulfil/` | POST |
| `/api/v1/core/retention-policies/` | GET POST |
| `/api/v1/core/retention-policies/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/core/search/` | GET |
| `/api/v1/core/settings/` | GET POST |
| `/api/v1/core/settings/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/core/testimonials/` | GET POST |
| `/api/v1/core/testimonials/{id}/` | DELETE GET PATCH PUT |

### `coverage` (18 paths)

| Path | Methods |
|---|---|
| `/api/v1/coverage/check/` | POST |
| `/api/v1/coverage/contact/` | POST |
| `/api/v1/coverage/demand/` | GET POST |
| `/api/v1/coverage/demand/progress/` | GET |
| `/api/v1/coverage/demand/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/coverage/expansion/` | GET |
| `/api/v1/coverage/inventory/` | GET POST |
| `/api/v1/coverage/inventory/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/coverage/leads/` | GET POST |
| `/api/v1/coverage/leads/stats/` | GET |
| `/api/v1/coverage/leads/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/coverage/map/` | GET |
| `/api/v1/coverage/projects/` | GET POST |
| `/api/v1/coverage/projects/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/coverage/surveys/` | GET POST |
| `/api/v1/coverage/surveys/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/coverage/zones/` | GET POST |
| `/api/v1/coverage/zones/{id}/` | DELETE GET PATCH PUT |

### `customers` (17 paths)

| Path | Methods |
|---|---|
| `/api/v1/customers/communications/` | GET POST |
| `/api/v1/customers/communications/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/customers/customers/` | GET POST |
| `/api/v1/customers/customers/export/` | GET |
| `/api/v1/customers/customers/import_csv/` | POST |
| `/api/v1/customers/customers/me/` | GET PATCH |
| `/api/v1/customers/customers/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/customers/customers/{id}/activate/` | POST |
| `/api/v1/customers/customers/{id}/overview/` | GET |
| `/api/v1/customers/customers/{id}/suspend/` | POST |
| `/api/v1/customers/documents/` | GET POST |
| `/api/v1/customers/documents/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/customers/documents/{id}/review/` | POST |
| `/api/v1/customers/equipment/` | GET POST |
| `/api/v1/customers/equipment/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/customers/locations/` | GET POST |
| `/api/v1/customers/locations/{id}/` | DELETE GET PATCH PUT |

### `entertainment` (15 paths)

| Path | Methods |
|---|---|
| `/api/v1/entertainment/analytics/` | GET |
| `/api/v1/entertainment/categories/` | GET POST |
| `/api/v1/entertainment/categories/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/entertainment/items/` | GET POST |
| `/api/v1/entertainment/items/recommended/` | GET |
| `/api/v1/entertainment/items/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/entertainment/items/{id}/open/` | POST |
| `/api/v1/entertainment/packages/` | GET POST |
| `/api/v1/entertainment/packages/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/entertainment/partner-links/` | GET POST |
| `/api/v1/entertainment/partner-links/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/entertainment/partners/` | GET POST |
| `/api/v1/entertainment/partners/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/entertainment/watchlist/` | GET POST |
| `/api/v1/entertainment/watchlist/{id}/` | DELETE GET PATCH PUT |

### `home` (22 paths)

| Path | Methods |
|---|---|
| `/api/v1/home/devices/` | GET POST |
| `/api/v1/home/devices/sync/` | POST |
| `/api/v1/home/devices/{id}/` | DELETE GET PATCH |
| `/api/v1/home/devices/{id}/block/` | POST |
| `/api/v1/home/devices/{id}/history/` | GET |
| `/api/v1/home/devices/{id}/unblock/` | POST |
| `/api/v1/home/family/` | GET POST |
| `/api/v1/home/family/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/home/family/{id}/pause/` | POST |
| `/api/v1/home/family/{id}/resume/` | POST |
| `/api/v1/home/filters/` | GET POST |
| `/api/v1/home/filters/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/home/guest-passes/` | GET POST |
| `/api/v1/home/guest-passes/check/` | POST |
| `/api/v1/home/guest-passes/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/home/guest-passes/{id}/revoke/` | POST |
| `/api/v1/home/schedules/` | GET POST |
| `/api/v1/home/schedules/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/home/wifi-requests/` | GET POST |
| `/api/v1/home/wifi-requests/{id}/` | GET |
| `/api/v1/home/wifi-surveys/` | GET POST |
| `/api/v1/home/wifi-surveys/{id}/` | DELETE GET PATCH PUT |

### `hotspot` (22 paths)

| Path | Methods |
|---|---|
| `/api/v1/hotspot/locations/` | GET POST |
| `/api/v1/hotspot/locations/nearby/` | GET |
| `/api/v1/hotspot/locations/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/hotspot/locations/{id}/active_sessions/` | GET |
| `/api/v1/hotspot/locations/{id}/stats/` | GET |
| `/api/v1/hotspot/me/` | GET |
| `/api/v1/hotspot/portal/free/` | POST |
| `/api/v1/hotspot/portal/login/` | POST |
| `/api/v1/hotspot/portal/otp/` | POST |
| `/api/v1/hotspot/portal/purchase/` | POST |
| `/api/v1/hotspot/portal/purchase/{id}/` | GET |
| `/api/v1/hotspot/portal/purchase/{id}/simulate/` | POST |
| `/api/v1/hotspot/portal/verify/` | POST |
| `/api/v1/hotspot/portal/{slug}/` | GET |
| `/api/v1/hotspot/sessions/` | GET |
| `/api/v1/hotspot/sessions/{id}/` | GET |
| `/api/v1/hotspot/voucher-batches/` | GET POST |
| `/api/v1/hotspot/voucher-batches/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/hotspot/voucher-batches/{id}/export/` | GET |
| `/api/v1/hotspot/vouchers/` | GET POST |
| `/api/v1/hotspot/vouchers/{id}/` | GET |
| `/api/v1/hotspot/vouchers/{id}/revoke/` | POST |

### `market` (43 paths)

| Path | Methods |
|---|---|
| `/api/v1/market/ads/` | GET POST |
| `/api/v1/market/ads/active/` | GET |
| `/api/v1/market/ads/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/market/ads/{id}/approve/` | POST |
| `/api/v1/market/categories/` | GET POST |
| `/api/v1/market/categories/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/market/disputes/` | GET POST |
| `/api/v1/market/disputes/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/market/disputes/{id}/resolve/` | POST |
| `/api/v1/market/favorites/` | GET POST |
| `/api/v1/market/favorites/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/market/inquiries/` | GET POST |
| `/api/v1/market/inquiries/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/market/inquiries/{id}/reply/` | POST |
| `/api/v1/market/listings/` | GET POST |
| `/api/v1/market/listings/compare/` | GET |
| `/api/v1/market/listings/{slug}/` | DELETE GET PATCH PUT |
| `/api/v1/market/listings/{slug}/favorite/` | POST |
| `/api/v1/market/listings/{slug}/moderate/` | POST |
| `/api/v1/market/listings/{slug}/unfavorite/` | POST |
| `/api/v1/market/orders/` | GET POST |
| `/api/v1/market/orders/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/market/orders/{id}/cancel/` | POST |
| `/api/v1/market/orders/{id}/confirm_delivery/` | POST |
| `/api/v1/market/orders/{id}/dispatch/` | POST |
| `/api/v1/market/orders/{id}/mark_processing/` | POST |
| `/api/v1/market/orders/{id}/pay/` | POST |
| `/api/v1/market/payouts/` | GET POST |
| `/api/v1/market/payouts/{id}/` | GET |
| `/api/v1/market/quotes/` | GET POST |
| `/api/v1/market/quotes/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/market/quotes/{id}/accept/` | POST |
| `/api/v1/market/quotes/{id}/respond/` | POST |
| `/api/v1/market/reviews/` | GET POST |
| `/api/v1/market/reviews/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/market/reviews/{id}/moderate/` | POST |
| `/api/v1/market/reviews/{id}/respond/` | POST |
| `/api/v1/market/stats/` | GET |
| `/api/v1/market/vendors/` | GET POST |
| `/api/v1/market/vendors/dashboard/` | GET |
| `/api/v1/market/vendors/terms/` | GET |
| `/api/v1/market/vendors/{slug}/` | DELETE GET PATCH PUT |
| `/api/v1/market/vendors/{slug}/verify/` | POST |

### `network` (55 paths)

| Path | Methods |
|---|---|
| `/api/v1/network/access-points/` | GET POST |
| `/api/v1/network/access-points/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/network/agent-tokens/` | GET POST |
| `/api/v1/network/agent-tokens/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/network/alert-rules/` | GET POST |
| `/api/v1/network/alert-rules/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/network/alerts/` | GET POST |
| `/api/v1/network/alerts/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/network/alerts/{id}/acknowledge/` | POST |
| `/api/v1/network/alerts/{id}/resolve/` | POST |
| `/api/v1/network/config-changes/` | GET POST |
| `/api/v1/network/config-changes/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/network/config-changes/{id}/apply/` | POST |
| `/api/v1/network/config-changes/{id}/approve/` | POST |
| `/api/v1/network/config-changes/{id}/rollback/` | POST |
| `/api/v1/network/connection-events/` | GET |
| `/api/v1/network/connection-events/{id}/` | GET |
| `/api/v1/network/incidents/` | GET POST |
| `/api/v1/network/incidents/report/` | GET |
| `/api/v1/network/incidents/status_page/` | GET |
| `/api/v1/network/incidents/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/network/incidents/{id}/add_update/` | POST |
| `/api/v1/network/incidents/{id}/notify/` | POST |
| `/api/v1/network/ingest/` | POST |
| `/api/v1/network/interfaces/` | GET |
| `/api/v1/network/interfaces/{id}/` | GET |
| `/api/v1/network/nodes/` | GET POST |
| `/api/v1/network/nodes/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/network/overview/` | GET |
| `/api/v1/network/pppoe/` | GET |
| `/api/v1/network/pppoe/{id}/` | GET |
| `/api/v1/network/pppoe/{id}/credentials/` | GET |
| `/api/v1/network/provisioning-jobs/` | GET POST |
| `/api/v1/network/provisioning-jobs/{id}/` | GET |
| `/api/v1/network/provisioning-jobs/{id}/retry/` | POST |
| `/api/v1/network/radius/` | GET |
| `/api/v1/network/radius/{id}/` | GET |
| `/api/v1/network/reports/` | GET |
| `/api/v1/network/routers/` | GET POST |
| `/api/v1/network/routers/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/network/routers/{id}/metrics/` | GET |
| `/api/v1/network/routers/{id}/ping/` | POST |
| `/api/v1/network/routers/{id}/poll/` | POST |
| `/api/v1/network/routers/{id}/sessions/` | GET |
| `/api/v1/network/routers/{id}/test_connection/` | POST |
| `/api/v1/network/starlink/` | GET POST |
| `/api/v1/network/starlink/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/network/starlink/{id}/history/` | GET |
| `/api/v1/network/subnets/` | GET POST |
| `/api/v1/network/subnets/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/network/topology/` | GET |
| `/api/v1/network/usage/` | GET |
| `/api/v1/network/usage/{id}/` | GET |
| `/api/v1/network/vlans/` | GET POST |
| `/api/v1/network/vlans/{id}/` | DELETE GET PATCH PUT |

### `notifications` (20 paths)

| Path | Methods |
|---|---|
| `/api/v1/notifications/broadcasts/` | GET POST |
| `/api/v1/notifications/broadcasts/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/notifications/broadcasts/{id}/approve/` | POST |
| `/api/v1/notifications/broadcasts/{id}/audience/` | GET |
| `/api/v1/notifications/broadcasts/{id}/send/` | POST |
| `/api/v1/notifications/broadcasts/{id}/submit/` | POST |
| `/api/v1/notifications/deliveries/` | GET |
| `/api/v1/notifications/deliveries/{id}/` | GET |
| `/api/v1/notifications/inbox/` | GET POST |
| `/api/v1/notifications/inbox/mark_all_read/` | POST |
| `/api/v1/notifications/inbox/unread_count/` | GET |
| `/api/v1/notifications/inbox/{id}/` | GET |
| `/api/v1/notifications/inbox/{id}/mark_read/` | POST |
| `/api/v1/notifications/preferences/` | GET PATCH |
| `/api/v1/notifications/push-subscriptions/` | GET POST |
| `/api/v1/notifications/push-subscriptions/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/notifications/templates/` | GET POST |
| `/api/v1/notifications/templates/defaults/` | GET |
| `/api/v1/notifications/templates/preview/` | POST |
| `/api/v1/notifications/templates/{id}/` | DELETE GET PATCH PUT |

### `partners` (17 paths)

| Path | Methods |
|---|---|
| `/api/v1/partners/commissions/` | GET |
| `/api/v1/partners/commissions/statement/` | GET |
| `/api/v1/partners/commissions/{id}/` | GET |
| `/api/v1/partners/partners/` | GET POST |
| `/api/v1/partners/partners/apply/` | POST |
| `/api/v1/partners/partners/dashboard/` | GET |
| `/api/v1/partners/partners/my_leads/` | GET |
| `/api/v1/partners/partners/refer/` | POST |
| `/api/v1/partners/partners/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/partners/partners/{id}/approve/` | POST |
| `/api/v1/partners/settlements/` | GET POST |
| `/api/v1/partners/settlements/{id}/` | GET |
| `/api/v1/partners/settlements/{id}/mark_paid/` | POST |
| `/api/v1/partners/tiers/` | GET POST |
| `/api/v1/partners/tiers/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/partners/training/` | GET POST |
| `/api/v1/partners/training/{id}/` | DELETE GET PATCH PUT |

### `payments` (38 paths)

| Path | Methods |
|---|---|
| `/api/v1/payments/callbacks/` | GET |
| `/api/v1/payments/callbacks/{id}/` | GET |
| `/api/v1/payments/cash-flow/` | GET |
| `/api/v1/payments/expenses/` | GET POST |
| `/api/v1/payments/expenses/export/` | GET |
| `/api/v1/payments/expenses/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/payments/invoices/` | GET POST |
| `/api/v1/payments/invoices/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/payments/invoices/{id}/issue/` | POST |
| `/api/v1/payments/invoices/{id}/pdf/` | GET |
| `/api/v1/payments/invoices/{id}/void/` | POST |
| `/api/v1/payments/mpesa/callback/{kind}/{token}/` | POST |
| `/api/v1/payments/payments/` | GET POST |
| `/api/v1/payments/payments/export/` | GET |
| `/api/v1/payments/payments/pay/` | POST |
| `/api/v1/payments/payments/record_manual/` | POST |
| `/api/v1/payments/payments/{id}/` | GET |
| `/api/v1/payments/payments/{id}/refulfil/` | POST |
| `/api/v1/payments/payments/{id}/simulate/` | POST |
| `/api/v1/payments/payments/{id}/status/` | GET |
| `/api/v1/payments/payments/{id}/verify/` | POST |
| `/api/v1/payments/receipts/` | GET |
| `/api/v1/payments/receipts/{id}/` | GET |
| `/api/v1/payments/receipts/{id}/pdf/` | GET |
| `/api/v1/payments/reconciliations/` | GET POST |
| `/api/v1/payments/reconciliations/{id}/` | GET |
| `/api/v1/payments/refunds/` | GET POST |
| `/api/v1/payments/refunds/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/payments/refunds/{id}/approve/` | POST |
| `/api/v1/payments/refunds/{id}/reject/` | POST |
| `/api/v1/payments/statement/` | GET |
| `/api/v1/payments/summary/` | GET |
| `/api/v1/payments/suppliers/` | GET POST |
| `/api/v1/payments/suppliers/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/payments/wallet/` | GET POST |
| `/api/v1/payments/wallet/adjust/` | POST |
| `/api/v1/payments/wallet/balance/` | GET |
| `/api/v1/payments/wallet/{id}/` | GET |

### `quality` (12 paths)

| Path | Methods |
|---|---|
| `/api/v1/quality/diagnostics/` | GET |
| `/api/v1/quality/diagnostics/{id}/` | GET |
| `/api/v1/quality/health-score/` | GET |
| `/api/v1/quality/history/` | GET |
| `/api/v1/quality/servers/` | GET POST |
| `/api/v1/quality/servers/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/quality/speed-tests/` | GET POST |
| `/api/v1/quality/speed-tests/report/` | GET |
| `/api/v1/quality/speed-tests/{id}/` | GET |
| `/api/v1/quality/speedtest/download/` | GET |
| `/api/v1/quality/speedtest/ping/` | GET |
| `/api/v1/quality/speedtest/upload/` | POST |

### `rewards` (19 paths)

| Path | Methods |
|---|---|
| `/api/v1/rewards/campaigns/` | GET POST |
| `/api/v1/rewards/campaigns/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/rewards/dashboard/` | GET |
| `/api/v1/rewards/items/` | GET POST |
| `/api/v1/rewards/items/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/rewards/points/` | GET POST |
| `/api/v1/rewards/points/{id}/` | GET |
| `/api/v1/rewards/points/{id}/approve/` | POST |
| `/api/v1/rewards/redeem/` | POST |
| `/api/v1/rewards/redemptions/` | GET |
| `/api/v1/rewards/redemptions/{id}/` | GET |
| `/api/v1/rewards/referral-qr/` | GET |
| `/api/v1/rewards/referrals/` | GET POST |
| `/api/v1/rewards/referrals/flagged/` | GET |
| `/api/v1/rewards/referrals/{id}/` | GET |
| `/api/v1/rewards/referrals/{id}/reject/` | POST |
| `/api/v1/rewards/report/` | GET |
| `/api/v1/rewards/rules/` | GET POST |
| `/api/v1/rewards/rules/{id}/` | DELETE GET PATCH PUT |

### `secure` (21 paths)

| Path | Methods |
|---|---|
| `/api/v1/secure/access-grants/` | GET POST |
| `/api/v1/secure/access-grants/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/secure/cameras/` | GET POST |
| `/api/v1/secure/cameras/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/secure/cameras/{id}/access_log/` | GET |
| `/api/v1/secure/cameras/{id}/stream/` | POST |
| `/api/v1/secure/check/` | POST |
| `/api/v1/secure/devices/` | GET POST |
| `/api/v1/secure/devices/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/secure/devices/{id}/arm/` | POST |
| `/api/v1/secure/devices/{id}/disarm/` | POST |
| `/api/v1/secure/events/` | GET POST |
| `/api/v1/secure/events/{id}/` | GET |
| `/api/v1/secure/events/{id}/acknowledge/` | POST |
| `/api/v1/secure/incident-reports/` | GET POST |
| `/api/v1/secure/incident-reports/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/secure/recordings/` | GET |
| `/api/v1/secure/recordings/{id}/` | DELETE GET |
| `/api/v1/secure/sites/` | GET POST |
| `/api/v1/secure/sites/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/secure/webhook/` | POST |

### `smartliving` (19 paths)

| Path | Methods |
|---|---|
| `/api/v1/smartliving/automations/` | GET POST |
| `/api/v1/smartliving/automations/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/smartliving/automations/{id}/run/` | POST |
| `/api/v1/smartliving/devices/` | GET POST |
| `/api/v1/smartliving/devices/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/smartliving/devices/{id}/command/` | POST |
| `/api/v1/smartliving/devices/{id}/history/` | GET |
| `/api/v1/smartliving/devices/{id}/refresh/` | POST |
| `/api/v1/smartliving/groups/` | GET POST |
| `/api/v1/smartliving/groups/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/smartliving/groups/{id}/command/` | POST |
| `/api/v1/smartliving/hub-webhook/` | POST |
| `/api/v1/smartliving/members/` | GET POST |
| `/api/v1/smartliving/members/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/smartliving/properties/` | GET POST |
| `/api/v1/smartliving/properties/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/smartliving/properties/{id}/dashboard/` | GET |
| `/api/v1/smartliving/rooms/` | GET POST |
| `/api/v1/smartliving/rooms/{id}/` | DELETE GET PATCH PUT |

### `subscriptions` (21 paths)

| Path | Methods |
|---|---|
| `/api/v1/subscriptions/cancellations/` | GET POST |
| `/api/v1/subscriptions/cancellations/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/subscriptions/cancellations/{id}/accept_offer/` | POST |
| `/api/v1/subscriptions/cancellations/{id}/approve/` | POST |
| `/api/v1/subscriptions/cancellations/{id}/withdraw/` | POST |
| `/api/v1/subscriptions/scheduled-changes/` | GET POST |
| `/api/v1/subscriptions/scheduled-changes/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/subscriptions/subscriptions/` | GET POST |
| `/api/v1/subscriptions/subscriptions/export/` | GET |
| `/api/v1/subscriptions/subscriptions/subscribe/` | POST |
| `/api/v1/subscriptions/subscriptions/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/subscriptions/subscriptions/{id}/cancel/` | POST |
| `/api/v1/subscriptions/subscriptions/{id}/change_package/` | POST |
| `/api/v1/subscriptions/subscriptions/{id}/diagnose/` | POST |
| `/api/v1/subscriptions/subscriptions/{id}/events/` | GET |
| `/api/v1/subscriptions/subscriptions/{id}/manual_activate/` | POST |
| `/api/v1/subscriptions/subscriptions/{id}/renew/` | POST |
| `/api/v1/subscriptions/subscriptions/{id}/restore/` | POST |
| `/api/v1/subscriptions/subscriptions/{id}/schedule_change/` | POST |
| `/api/v1/subscriptions/subscriptions/{id}/suspend/` | POST |
| `/api/v1/subscriptions/subscriptions/{id}/toggle_auto_renew/` | POST |

### `support` (38 paths)

| Path | Methods |
|---|---|
| `/api/v1/support/analytics/` | GET |
| `/api/v1/support/chats/` | GET POST |
| `/api/v1/support/chats/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/support/chats/{id}/accept/` | POST |
| `/api/v1/support/chats/{id}/close/` | POST |
| `/api/v1/support/chats/{id}/messages/` | GET |
| `/api/v1/support/chats/{id}/send/` | POST |
| `/api/v1/support/installations/` | GET POST |
| `/api/v1/support/installations/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/support/installations/{id}/approve/` | POST |
| `/api/v1/support/installations/{id}/cancel/` | POST |
| `/api/v1/support/installations/{id}/estimate/` | GET |
| `/api/v1/support/installations/{id}/reject/` | POST |
| `/api/v1/support/installations/{id}/schedule/` | POST |
| `/api/v1/support/maintenance-schedules/` | GET POST |
| `/api/v1/support/maintenance-schedules/generate_due/` | POST |
| `/api/v1/support/maintenance-schedules/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/support/sla-policies/` | GET POST |
| `/api/v1/support/sla-policies/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/support/tickets/` | GET POST |
| `/api/v1/support/tickets/report/` | GET |
| `/api/v1/support/tickets/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/support/tickets/{id}/assign/` | POST |
| `/api/v1/support/tickets/{id}/escalate/` | POST |
| `/api/v1/support/tickets/{id}/rate/` | POST |
| `/api/v1/support/tickets/{id}/reopen/` | POST |
| `/api/v1/support/tickets/{id}/reply/` | POST |
| `/api/v1/support/tickets/{id}/request_technician/` | POST |
| `/api/v1/support/tickets/{id}/set_status/` | POST |
| `/api/v1/support/work-orders/` | GET POST |
| `/api/v1/support/work-orders/{id}/` | DELETE GET PATCH PUT |
| `/api/v1/support/work-orders/{id}/add_photo/` | POST |
| `/api/v1/support/work-orders/{id}/ai_help/` | POST |
| `/api/v1/support/work-orders/{id}/assign/` | POST |
| `/api/v1/support/work-orders/{id}/complete/` | POST |
| `/api/v1/support/work-orders/{id}/en_route/` | POST |
| `/api/v1/support/work-orders/{id}/start/` | POST |
| `/api/v1/support/work-orders/{id}/update_checklist/` | POST |

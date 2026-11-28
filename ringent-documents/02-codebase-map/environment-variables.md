# Environment variables

Generated from `os.getenv`, `os.environ` and `process.env` reads. Names only, never values or defaults. Local values live in git-ignored `api/.env` and `ui/.env`; `api/.env.example` lists the documented ones.

| Variable | Read in |
|---|---|
| `ADMIN_EMAIL` | `api/constants.py` |
| `ADMIN_PASSWORD` | `api/constants.py` |
| `ALLOW_PLAINTEXT_CREDENTIAL_READS` | `api/constants.py` |
| `ASGI_WORKER_ID` | `api/utils/worker.py` |
| `AUTH_PROVIDER` | `api/constants.py` |
| `BACKEND_API_ENDPOINT` | `api/constants.py` |
| `BACKEND_URL` | `ui/src/lib/apiClient.ts` |
| `BILLING_CURRENCY` | `api/services/billing/config.py` |
| `BILLING_ENABLED` | `api/services/billing/config.py` |
| `BILLING_PROVIDER_PRICES` | `api/services/billing/costs.py` |
| `BILLING_TEST_MODE_ENABLED` | `api/services/billing/config.py` |
| `BILLING_TOPUP_BONUS_TIERS` | `api/services/billing/config.py` |
| `BILLING_USD_INR` | `api/services/billing/costs.py` |
| `BUILDER_LLM_MODEL` | `api/services/workflow_generator/blueprint_ai.py` |
| `CALCOM_API_URL` | `api/services/workflow/tools/calendar.py` |
| `CLAMAV_HOST` | `api/services/knowledge_security/ingestion_guard.py` |
| `CLAMAV_PORT` | `api/services/knowledge_security/ingestion_guard.py` |
| `CLAMAV_REQUIRED` | `api/services/knowledge_security/ingestion_guard.py` |
| `CLAMAV_TIMEOUT_SECONDS` | `api/services/knowledge_security/ingestion_guard.py` |
| `CORS_ALLOWED_ORIGINS` | `api/constants.py` |
| `DATABASE_URL` | `api/conftest.py`, `api/constants.py`, `api/db/database.py` |
| `DATA_ENCRYPTION_KEY` | `api/constants.py` |
| `DATA_ENCRYPTION_KEYS_PREVIOUS` | `api/constants.py` |
| `DEFAULT_ORG_CONCURRENCY_LIMIT` | `api/constants.py` |
| `DEFAULT_PHONE_COUNTRY_CODE` | `api/services/compliance/phone.py` |
| `DEPLOYMENT_MODE` | `api/constants.py` |
| `DOCLING_ENABLE_OCR` | `api/services/document_processing/processor.py` |
| `EMAIL_FROM` | `api/constants.py` |
| `EMAIL_PROVIDER` | `api/constants.py` |
| `ENABLE_ARI_STASIS` | `api/constants.py` |
| `ENABLE_AWS_S3` | `api/constants.py` |
| `ENABLE_CALL_RECORDING_UPLOAD` | `api/constants.py` |
| `ENABLE_COTURN` | `api/constants.py` |
| `ENABLE_PROMETHEUS_METRICS` | `api/constants.py` |
| `ENABLE_SIGNUP` | `api/constants.py` |
| `ENABLE_TELEMETRY` | `api/constants.py`, `ui/src/app/api/config/posthog/route.ts`, `ui/src/app/api/config/sentry/route.ts` |
| `ENVIRONMENT` | `api/constants.py` |
| `FORCE_TURN_RELAY` | `api/constants.py` |
| `GENDERAPI_API_KEY` | `api/services/gender/gender_service.py` |
| `GENDER_API_KEY` | `api/services/gender/test_service.py` |
| `GITHUB_OAUTH_CLIENT_ID` | `api/constants.py` |
| `GITHUB_OAUTH_CLIENT_SECRET` | `api/constants.py` |
| `GOOGLE_OAUTH_CLIENT_ID` | `api/constants.py` |
| `GOOGLE_OAUTH_CLIENT_SECRET` | `api/constants.py` |
| `HUBSPOT_API_URL` | `api/services/integrations/crm/clients.py` |
| `KB_CANDIDATES` | `api/services/knowledge_retrieval.py` |
| `KB_DENSE_FLOOR` | `api/services/knowledge_retrieval.py` |
| `KB_DENSE_STRONG` | `api/services/knowledge_retrieval.py` |
| `KB_EMBEDDING_CACHE_ENTRIES` | `api/services/gen_ai/embedding/cache.py` |
| `KB_EMBEDDING_CACHE_TTL_SECONDS` | `api/services/gen_ai/embedding/cache.py` |
| `KB_EXACT_SEARCH_MAX_CHUNKS` | `api/db/knowledge_base_client.py` |
| `KB_KEYWORD_FLOOR` | `api/services/knowledge_retrieval.py` |
| `KB_KEYWORD_STRONG` | `api/services/knowledge_retrieval.py` |
| `KB_MAX_COMPRESSION_RATIO` | `api/services/knowledge_security/ingestion_guard.py` |
| `KB_MAX_EXTRACTED_CHARS` | `api/services/knowledge_security/ingestion_guard.py` |
| `KB_MAX_FILE_BYTES` | `api/services/knowledge_security/ingestion_guard.py` |
| `KB_MAX_UNCOMPRESSED_BYTES` | `api/services/knowledge_security/ingestion_guard.py` |
| `KB_MAX_ZIP_ENTRIES` | `api/services/knowledge_security/ingestion_guard.py` |
| `KB_RELEVANT_DENSE` | `api/services/knowledge_retrieval.py` |
| `KB_RELEVANT_KEYWORD` | `api/services/knowledge_retrieval.py` |
| `KB_RRF_K` | `api/services/knowledge_retrieval.py` |
| `KB_WHOLE_MAX_CHARS` | `api/services/workflow/tools/knowledge_base.py` |
| `KB_WHOLE_MAX_DOCS` | `api/services/workflow/tools/knowledge_base.py` |
| `LANGFUSE_HOST` | `api/constants.py` |
| `LANGFUSE_PROJECT_ID` | `api/constants.py` |
| `LANGFUSE_PUBLIC_KEY` | `api/constants.py` |
| `LANGFUSE_SECRET_KEY` | `api/constants.py` |
| `LOG_COMPRESSION` | `api/constants.py` |
| `LOG_FILE_PATH` | `api/constants.py` |
| `LOG_LEVEL` | `api/conftest.py`, `api/constants.py` |
| `LOG_RETENTION` | `api/constants.py` |
| `LOG_ROTATION_SIZE` | `api/constants.py` |
| `MANAGED_EMBEDDINGS_URL` | `api/services/gen_ai/embedding/openai_service.py`, `api/utils/url_security.py` |
| `MINIO_ACCESS_KEY` | `api/constants.py` |
| `MINIO_BUCKET` | `api/constants.py` |
| `MINIO_ENDPOINT` | `api/constants.py` |
| `MINIO_PUBLIC_ENDPOINT` | `api/constants.py` |
| `MINIO_SECRET_KEY` | `api/constants.py` |
| `MINIO_SECURE` | `api/constants.py` |
| `NEXT_PUBLIC_APP_URL` | `ui/src/lib/marketing/metadata.ts`, `ui/src/lib/utils.ts` |
| `NEXT_PUBLIC_AXIOM_LOG_DATASET` | `ui/src/app/superadmin/runs/page.tsx` |
| `NEXT_PUBLIC_BACKEND_URL` | `ui/src/context/AppConfigContext.tsx`, `ui/src/lib/apiClient.ts`, `ui/src/lib/webhookUrl.ts` |
| `NEXT_PUBLIC_CHATWOOT_TOKEN` | `ui/src/components/ChatwootWidget.tsx` |
| `NEXT_PUBLIC_CHATWOOT_URL` | `ui/src/components/ChatwootWidget.tsx` |
| `NEXT_PUBLIC_DOCS_URL` | `ui/src/lib/brand.ts` |
| `NEXT_PUBLIC_EVENT_BANNER` | `ui/src/app/layout.tsx` |
| `NEXT_PUBLIC_GTM_ID` | `ui/src/app/layout.tsx` |
| `NEXT_PUBLIC_LANGFUSE_ENDPOINT` | `ui/src/app/superadmin/runs/page.tsx` |
| `NEXT_PUBLIC_LANGFUSE_PROJECT_ID` | `ui/src/app/superadmin/runs/page.tsx` |
| `NEXT_PUBLIC_META_PIXEL_ID` | `ui/src/app/layout.tsx` |
| `NEXT_PUBLIC_NODE_ENV` | `ui/src/instrumentation-client.ts`, `ui/src/instrumentation.ts` |
| `NEXT_PUBLIC_POSTHOG_HOST` | `ui/src/instrumentation-client.ts` |
| `NEXT_PUBLIC_POSTHOG_KEY` | `ui/src/instrumentation-client.ts` |
| `NEXT_PUBLIC_POSTHOG_UI_HOST` | `ui/src/instrumentation-client.ts` |
| `NEXT_PUBLIC_REO_CLIENT_ID` | `ui/src/app/layout.tsx` |
| `NEXT_PUBLIC_SENTRY_DSN` | `ui/src/instrumentation-client.ts` |
| `NEXT_PUBLIC_SUPPORT_EMAIL` | `ui/src/lib/brand.ts` |
| `NEXT_RUNTIME` | `ui/src/instrumentation.ts` |
| `NODE_ENV` | `ui/src/app/api/config/sentry/route.ts`, `ui/src/instrumentation.ts`, `ui/src/lib/logger.ts` |
| `OSS_JWT_EXPIRY_HOURS` | `api/constants.py` |
| `OSS_JWT_SECRET` | `api/constants.py` |
| `OTP_SENDER` | `api/services/crm/verification.py` |
| `OTP_SMS_API_BASE` | `api/services/crm/verification.py` |
| `OTP_SMS_TEXT` | `api/services/crm/verification.py` |
| `OUTBOUND_URL_ALLOWED_HOSTS` | `api/constants.py` |
| `POSTHOG_API_KEY` | `api/constants.py` |
| `POSTHOG_HOST` | `api/constants.py`, `ui/src/app/api/config/posthog/route.ts` |
| `POSTHOG_KEY` | `ui/src/app/api/config/posthog/route.ts` |
| `POSTHOG_UI_HOST` | `ui/src/app/api/config/posthog/route.ts` |
| `PUBLIC_BASE_URL` | `api/constants.py` |
| `PUBLIC_HOST` | `api/constants.py` |
| `RATE_LIMITS_ENABLED` | `api/services/security/rate_limit.py` |
| `RAZORPAY_API_BASE` | `api/services/billing/config.py` |
| `RAZORPAY_KEY_ID` | `api/services/billing/config.py` |
| `RAZORPAY_KEY_SECRET` | `api/services/billing/config.py` |
| `RAZORPAY_WEBHOOK_SECRET` | `api/services/billing/config.py` |
| `REDIS_URL` | `api/constants.py` |
| `REQUIRE_EMAIL_VERIFICATION` | `api/constants.py` |
| `REQUIRE_ORGANIZATION_APPROVAL` | `api/constants.py` |
| `RESEND_API_KEY` | `api/constants.py` |
| `RINGENT_API_KEY` | `ui/src/components/marketing/snippets.ts` |
| `RINGENT_DEVOPS_SECRET` | `api/constants.py` |
| `RINGENT_DOCS_PATH` | `api/mcp_server/tools/docs_search.py` |
| `RINGENT_INSTANCE` | `api/services/observability/call_events/events.py` |
| `S3_ADDRESSING_STYLE` | `api/constants.py` |
| `S3_BUCKET` | `api/constants.py` |
| `S3_ENDPOINT_URL` | `api/constants.py` |
| `S3_REGION` | `api/constants.py` |
| `S3_SIGNATURE_VERSION` | `api/constants.py` |
| `SENTRY_DSN` | `api/constants.py`, `ui/src/app/api/config/sentry/route.ts` |
| `SERIALIZE_LOG_OUTPUT` | `api/constants.py` |
| `SERVER_IP` | `api/constants.py` |
| `SMTP_HOST` | `api/constants.py` |
| `SMTP_PASSWORD` | `api/constants.py` |
| `SMTP_PORT` | `api/constants.py` |
| `SMTP_USERNAME` | `api/constants.py` |
| `SMTP_USE_TLS` | `api/constants.py` |
| `STACK_AUTH_API_URL` | `api/services/auth/stack_auth.py` |
| `STACK_AUTH_PROJECT_ID` | `api/constants.py`, `api/services/auth/stack_auth.py` |
| `STACK_PUBLISHABLE_CLIENT_KEY` | `api/constants.py` |
| `STACK_SECRET_SERVER_KEY` | `api/services/auth/stack_auth.py` |
| `SUBSCRIPTION_GRACE_DAYS` | `api/services/platform/plans.py` |
| `SUBSCRIPTION_PROVIDER` | `api/services/platform/plans.py` |
| `TELEPHONY_WS_TOKEN_ENFORCE` | `api/constants.py` |
| `TELEPHONY_WS_TOKEN_SECRET` | `api/constants.py` |
| `TELEPHONY_WS_TOKEN_TTL_SECONDS` | `api/constants.py` |
| `TUNER_BASE_URL` | `api/constants.py` |
| `TURNSTILE_SECRET_KEY` | `api/services/security/captcha.py` |
| `TURNSTILE_SITE_KEY` | `api/services/security/captcha.py` |
| `TURNSTILE_VERIFY_URL` | `api/services/security/captcha.py` |
| `TURN_CREDENTIAL_TTL` | `api/constants.py` |
| `TURN_HOST` | `api/constants.py` |
| `TURN_PASSWORD` | `api/routes/webrtc_signaling.py` |
| `TURN_PORT` | `api/constants.py` |
| `TURN_SECRET` | `api/constants.py` |
| `TURN_TLS_PORT` | `api/constants.py` |
| `TURN_USERNAME` | `api/routes/webrtc_signaling.py` |
| `UI_APP_URL` | `api/constants.py` |
| `WEBHOOK_DELIVERY_BASE_DELAY_SECONDS` | `api/constants.py` |
| `WEBHOOK_DELIVERY_MAX_ATTEMPTS` | `api/constants.py` |
| `WEBHOOK_DELIVERY_MAX_DELAY_SECONDS` | `api/constants.py` |
| `WEBHOOK_DELIVERY_TIMEOUT_SECONDS` | `api/constants.py` |
| `WHATSAPP_GRAPH_URL` | `api/services/integrations/whatsapp/client.py` |
| `ZOHO_ACCOUNTS_SERVER` | `api/services/crm/zoho.py` |
| `ZOHO_CLIENT_ID` | `api/services/crm/zoho.py` |
| `ZOHO_CLIENT_SECRET` | `api/services/crm/zoho.py` |
| `ZOHO_REDIRECT_URI` | `api/services/crm/zoho.py` |

Total: 167 variables.

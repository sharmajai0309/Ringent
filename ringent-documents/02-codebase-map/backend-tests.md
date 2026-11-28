# Backend test map

Generated from `api/tests`. Run: `set -a && . api/.env.test && set +a && python -m pytest api/tests -q -p no:cacheprovider`.

378 test files.

| Test file | What it covers |
|---|---|
| `test_account_flows.py` | Email verification, password reset, team invites and membership. |
| `test_account_type.py` | Account types (business / developer / enterprise): signup, self-service switch, superuser control. |
| `test_active_calls.py` | Unit tests for the per-worker active-call registry (deploy draining). |
| `test_add_call_disposition_code.py` | Test that add_call_disposition_code correctly persists changes. |
| `test_admin_bootstrap.py` | defines `test_skips_when_no_admin_credentials_configured`, `test_skips_when_a_superuser_already_exists`, `test_seeds_superuser_and_a_personal_organization_when_missing`, `test_does_not_create_a_second_organization_for_an_existing_admin` |
| `test_agent_essentials.py` | defines `test_only_the_panels_own_things_change`, `test_removing_takes_away_only_what_the_panel_added`, `test_owner_answers_go_on_the_global_prompt_and_can_be_replaced`, `test_bad_values_are_refused`, `test_a_planned_agent_really_gets_the_language_and_voice` and 3 more |
| `test_agent_handoff_context.py` | Handoff history is one readable user message, never replayed live turns. |
| `test_agent_stream_route.py` | defines `test_agent_stream_uses_provider_path_param_not_query_param`, `test_agent_stream_marks_run_failed_when_quota_exceeded`, `test_agent_stream_rejects_when_concurrency_limit_reached` |
| `test_agent_transfer.py` | In-call agent transfer: one agent hands the live caller to another. |
| `test_aggregation_fix.py` | defines `test_aggregation_fixer`, `test_create_aggregation_correction_callback` |
| `test_ai_model_configuration_v2.py` | defines `test_byok_realtime_validator_does_not_require_stt_or_tts`, `test_resolved_org_v2_uses_last_validated_at_as_validation_cache`, `test_upsert_org_v2_marks_configuration_validated`, `test_org_config_validation_timestamp_update_does_not_touch_updated_at`, `test_pipeline_validator_requires_stt_and_tts_when_not_realtime` and 5 more |
| `test_answer_classification.py` | Synthetic contract examples; these are not the production evaluation corpus. |
| `test_answer_classification_tracing.py` | Private answer inference must export under the call with LLM attributes. |
| `test_answer_handling.py` | Engine contracts: one opening, bounded playback, and silent screening waits. |
| `test_answer_supervisor.py` | Answer startup regressions using real Pipecat queues and turn aggregation. |
| `test_answer_supervisor_config.py` | defines `resolve`, `test_realtime_workflows_do_not_get_a_supervisor`, `test_enabling_is_the_only_switch_regardless_of_call_direction`, `test_disabled_handling_does_not_create_a_supervisor`, `test_existing_enabled_workflows_use_the_replacement_without_resaving` and 6 more |
| `test_answer_supervisor_late_speech.py` | Late answers through the real split pipeline, playback and transcript lifecycle. |
| `test_answer_supervisor_playback.py` | Exercise all engine opening paths with the real aggregator and output sender. |
| `test_answer_supervisor_wiring.py` | defines `test_initial_user_mute_depends_on_realtime_and_answer_handling`, `test_start_node_sets_up_context_without_sleeping`, `EventSource`, `test_readiness_arms_before_fetch_and_opens_only_after_permission`, `test_no_supervisor_activates_monitor_before_the_opening` and 4 more |
| `test_api_key_generation.py` | defines `test_generated_key_uses_ringent_prefix_and_matches_hash` |
| `test_atlascloud_llm_provider.py` | defines `test_atlascloud_llm_configuration_defaults`, `test_atlascloud_llm_discriminator_parses_llm_config`, `test_atlascloud_api_key_validation_uses_atlascloud_base_url`, `test_atlascloud_api_key_validation_uses_atlascloud_error_message`, `test_create_atlascloud_llm_service_from_provider_defaults_base_url` and 1 more |
| `test_auth_depends.py` | defines `test_get_user_bootstraps_new_org`, `test_get_user_bootstraps_org_it_did_not_just_create`, `test_get_user_succeeds_when_bootstrap_cannot_complete`, `test_oss_auth_bootstraps_existing_organization`, `test_oss_auth_does_not_mask_bootstrap_error_as_invalid_token` and 4 more |
| `test_auth_routes.py` | defines `test_stack_mode_hides_email_password_auth_routes`, `test_signup_disabled_returns_403`, `test_stack_mode_keeps_current_user_route_available` |
| `test_autoscale_metric.py` | Unit tests for the /health/autoscale-metric handler. |
| `test_aws_nova_sonic_realtime_wrapper.py` | defines `test_nova_2_sonic_is_registered_as_a_realtime_provider`, `test_nova_credentials_are_validated_without_an_api_key`, `test_nova_iam_credentials_and_session_token_are_masked`, `test_factory_creates_nova_service_with_credentials_and_audio_config`, `test_factory_normalizes_blank_nova_session_token` and 21 more |
| `test_azure_realtime_wrapper.py` | defines `test_tts_greeting_sends_exact_static_greeting_prompt`, `test_tts_greeting_waits_for_session_updated_before_sending_prompt`, `test_non_transition_function_call_runs_while_bot_is_speaking`, `test_node_transition_function_call_waits_until_bot_stops_speaking` |
| `test_azure_speech_service_factory.py` | Tests for Azure Speech TTS/STT service factory dispatch. |
| `test_backfill_org_model_configuration_v2_migration.py` | Tests for the 00b0201ad918 backfill migration's frozen conversion. |
| `test_background_tasks.py` | spawn(): a fire-and-forget task is kept alive until done and its failure is logged. |
| `test_baseline.py` | Every ready-made agent keeps its baseline settings; the owner may tune a few. |
| `test_billing.py` | Tests for the local prepaid wallet billing and Razorpay integration. |
| `test_billing_costs.py` | defines `test_call_101_costs_about_3_rupees_45`, `test_cached_tokens_are_priced_at_the_cached_rate`, `test_an_unknown_model_is_listed_not_counted_as_free`, `test_telephony_is_added_when_known`, `test_env_override_replaces_a_rate` and 7 more |
| `test_billing_pricing.py` | Prices, top-up bonus, payments and included minutes. |
| `test_billing_test_mode_db.py` | Billing test mode: off by default and in production, admin only, limited, marked, and it runs the real money paths. |
| `test_business_resources_db.py` | Agents, phone numbers and knowledge belong to a business: assignment and its conflicts, |
| `test_business_summary.py` | Owner dashboard numbers: calls, bookings, minutes, daily bars, recent calls. |
| `test_business_workspaces_db.py` | Business workspaces on a real database: two businesses in one organization stay apart |
| `test_calendar_tool.py` | Calendar (Cal.com) tool: schemas, availability and booking. |
| `test_call_concurrency.py` | defines `test_acquire_org_slot_logs_post_acquire_count_and_limit`, `test_acquire_org_slot_logs_warning_when_limit_reached`, `test_acquire_org_slot_fires_usage_event_per_org_member_when_limit_reached`, `test_acquire_org_slot_passes_scope_to_rate_limiter`, `test_release_workflow_run_slot_keeps_mapping_on_redis_error` and 8 more |
| `test_call_event_contract.py` | Replay a fixed sequence of facts against the golden contract fixture. |
| `test_call_event_recorder.py` | Unit tests for the diagnostics observer and the refusal-filter drop hook. |
| `test_call_event_runtime.py` | defines `Publisher`, `test_session_drains_callbacks_finishes_once_and_does_not_persist`, `test_finish_waits_for_worker_callbacks_already_issued`, `test_existing_observer_feeds_separate_recorder_before_rtf_filters`, `test_disabled_and_invalid_config_do_not_affect_call` and 2 more |
| `test_call_event_sinks.py` | defines `bigquery_config`, `test_row_contract_and_stable_identity`, `test_bigquery_partial_failure_and_payload`, `test_bigquery_http_failures`, `call_events_schema` and 13 more |
| `test_call_monitor.py` | Conversation timing across real child-worker, TTS and output queues. |
| `test_call_monitor_realtime.py` | Real Gemini frame semantics with local audio and no provider connection. |
| `test_call_plan.py` | AI call planning and the plan/from-plan endpoints of the dynamic agent builder. |
| `test_call_recording_upload_flag.py` | ENABLE_CALL_RECORDING_UPLOAD gates the end-of-call audio upload. |
| `test_camb_tts_integration.py` | Tests for CAMB AI TTS integration into Ringent. |
| `test_campaign_call_dispatcher.py` | Real DB checks for dispatch claims, retry decisions and campaign completion. |
| `test_campaign_capacity_release.py` | ARI hangups finalize unconnected runs while preserving connected outcomes. |
| `test_campaign_completion.py` | Event-driven completion, retry ordering, and periodic recovery. |
| `test_campaign_concurrency_warning.py` | Caller-ID reuse is informational; only organization capacity is a hard cap. |
| `test_campaign_greeting_override.py` | defines `test_campaign_csv_text_override_is_rendered_with_row_context`, `test_campaign_csv_audio_override_uses_recording_id`, `test_campaign_sync_stores_nested_greeting_override` |
| `test_campaign_outbound_capacity.py` | Dial-boundary admission and ownership under concurrent/cancelled setup. |
| `test_campaign_source_validation.py` | Which destinations a campaign upload accepts. |
| `test_campaign_stale_dispatch_recovery.py` | Durable recovery of uncertain calls that never receive a provider callback. |
| `test_campaign_tasks.py` | Capacity backpressure completes a batch without failing its campaign. |
| `test_campaign_traffic_split.py` | defines `request`, `test_hash_stability_distribution_and_seed_independence`, `test_order_only_edit_is_noop_and_weight_edits_can_move_other_variants`, `test_legacy_fallback_and_create_compatibility`, `test_invalid_splits_rejected` and 5 more |
| `test_campaign_traffic_split_db.py` | Real PostgreSQL coverage for attribution, concurrent edits, retries and redials. |
| `test_cartesia_stt_service_factory.py` | defines `test_cartesia_stt_configuration_exposes_ink_2_and_ink_whisper_languages`, `test_cartesia_ink_2_uses_external_turns_and_turns_service`, `test_cartesia_ink_whisper_uses_manual_stt_service_with_model_and_language` |
| `test_cartesia_tts_service_factory.py` | defines `test_cartesia_tts_configuration_defaults_to_sonic_3_6`, `test_create_cartesia_tts_service_passes_selected_model`, `test_cartesia_tts_configuration_accepts_sonic_3_6`, `test_create_cartesia_tts_service_passes_sonic_3_6_model`, `test_cartesia_tts_configuration_default_language_is_english` and 1 more |
| `test_checklist.py` | The new-owner checklist: what is done is worked out from what exists, per company. |
| `test_circuit_breaker.py` | Tests for Campaign Circuit Breaker. |
| `test_compliance.py` | Do-not-call list, calling hours and phone normalization. |
| `test_cost_estimate.py` | scripts/cost_estimate.py: arithmetic is exact, and it refuses to guess a price. |
| `test_credential_encryption_db.py` | Credentials on a real database: what is stored, every way it is read, and the migration. |
| `test_crm_db.py` | Business CRM on a real database, through the real routes and roles: tenant isolation, |
| `test_crm_sync_db.py` | External CRM sync with Zoho's API mocked at the HTTP layer, on a real database: the |
| `test_crm_tool.py` | The CRM tool's shape: opt-in functions, declared arguments only, registration. |
| `test_csv_source_download.py` | Downloading a campaign CSV: bounded by explicit timeouts and never exposes the signed URL. |
| `test_custom_tools.py` | Tests for custom tool integration with PipecatEngine. |
| `test_custom_tools_context_integration.py` | Integration tests for CustomToolManager with LLM context updates. |
| `test_db_layer_boundary.py` | Architecture guard for the runtime database-access boundary. |
| `test_db_pool.py` | The database pool: configuration, the timing hooks, and what they never record. |
| `test_deepgram_endpoint_service_factory.py` | The configured Deepgram endpoint has to reach the service that uses it. |
| `test_deepgram_flux_service_factory.py` | defines `test_deepgram_stt_schema_includes_flux_multilingual_language_options`, `test_create_deepgram_flux_multi_uses_flux_service_with_language_hint`, `test_create_deepgram_flux_multi_omits_auto_detect_language_hint`, `test_deepgram_stt_schema_shows_language_hints_only_for_flux_multi`, `test_create_deepgram_flux_multi_sends_every_language_hint` and 2 more |
| `test_deepgram_tts_service_factory.py` | defines `test_deepgram_speed_survives_saved_configuration_and_reaches_service`, `test_deepgram_rejects_invalid_speed`, `test_deepgram_keeps_provider_default_when_speed_is_absent`, `test_deepgram_speed_is_exposed_as_optional_bounded_number_in_form_schema` |
| `test_deploy_config.py` | The deployment files must carry the settings the application actually reads. |
| `test_display_options_evaluator.py` | Golden-test parity for the display_options evaluator. |
| `test_disposition_codes_route.py` | defines `test_catalog_covers_every_disposition_the_pipeline_can_record`, `test_catalog_exposes_end_task_reason_codes_for_superadmin_filters`, `test_catalog_includes_telephony_statuses_for_calls_that_never_connected`, `test_mapping_catalog_includes_default_business_dispositions`, `test_org_custom_codes_are_appended_without_duplicating_builtins` |
| `test_disposition_extraction.py` | Tests for workflow-configured terminal call-disposition extraction. |
| `test_disposition_mapping.py` | Organization-scoped translation of dispositions into an org's own codes. |
| `test_docs_hub.py` | ringent-documents/ must be current and complete: every document mapped, the hub rebuilt after each change. |
| `test_document_processing.py` | Tests for local Docling-based knowledge-base processing. |
| `test_dto.py` | defines `test_dto`, `test_dto_ignores_legacy_unknown_node_data_fields`, `test_sanitize_strips_ui_runtime_fields`, `test_sanitize_noop_on_empty_and_unknown_types` |
| `test_e2e_journeys_db.py` | Whole journeys through the real routes, roles and database (no mocks), the way a person |
| `test_elevenlabs_stt_service_factory.py` | defines `test_elevenlabs_stt_configuration_exposes_defaults_and_languages`, `test_elevenlabs_stt_uses_realtime_service_with_language_mapping`, `test_elevenlabs_stt_auto_language_passes_none`, `test_elevenlabs_stt_extracts_hostname_from_residency_base_url`, `test_elevenlabs_stt_custom_language_passes_through` and 5 more |
| `test_email_followup.py` | Email follow-up: the booking mail to the business owner. |
| `test_embed_chat_limiter.py` | defines `test_scoped_rate_bucket_does_not_use_org_concurrency_counters`, `test_embed_chat_limiters_use_separate_init_and_session_buckets` |
| `test_embed_context_variables.py` | Tests for widget-supplied context sanitization. |
| `test_embed_token_usage.py` | defines `test_reserve_embed_token_usage_enforces_limit_and_org_scope` |
| `test_end_call_always_terminates.py` | A call must end even when recording its outcome fails. |
| `test_end_node_playback.py` | An end-node tool result must not close a still-producing voice session. |
| `test_engine_gathered_context.py` | The engine owns the call's gathered context; callers write through it. |
| `test_env_naming.py` | Environment variable naming rules and no real secrets in committed example files. |
| `test_estate_crm_db.py` | The real-estate CRM on a real database, through the real routes and roles: buyers and |
| `test_external_operations_db.py` | Writes to outside systems are not repeated by retries, on a real database. |
| `test_failure_classification.py` | defines `test_classify_http_response_status_bands`, `test_failure_resolves_binary_owner`, `test_status_extraction_skips_vendor_code_and_uses_http_status`, `test_network_exceptions_are_provider_errors`, `test_ambiguous_exception_defaults_to_system_error` and 22 more |
| `test_failure_emission_seams.py` | defines `test_custom_tool_http_error_is_classified_and_reported_as_error`, `test_pre_call_fetch_classifies_http_failure_and_still_returns_empty`, `test_integration_completion_failure_remains_isolated`, `test_webhook_failure_logs_only_when_delivery_dead_letters` |
| `test_flag_run.py` | Flagging a call that went wrong: stored on the run, scoped to the company. |
| `test_fleet_concurrent_count.py` | Unit tests for RateLimiter.get_fleet_concurrent_count — the fleet-wide |
| `test_from_number_pool_isolation.py` | Caller-ID rotation and dial-rate buckets stay isolated across accounts/configs. |
| `test_gemini_json_schema_adapter.py` | defines `test_gemini_tools_use_json_schema_parameters_for_external_schemas`, `test_gemini_tools_use_json_schema_parameters_for_no_argument_tools`, `test_google_service_classes_use_ringent_gemini_adapter_class`, `test_google_llm_service_factory_uses_ringent_service_class`, `test_google_vertex_llm_service_factory_uses_ringent_service_class` and 3 more |
| `test_gemini_live_reconnect_tool_results.py` | defines `test_node_transition_flushes_at_playback_stop_before_gemini_turn_complete`, `test_node_transition_waits_for_gemini_idle_across_an_audio_gap`, `test_no_handle_reconnect_represents_pending_result_only_in_history_seed`, `test_transient_reconnect_without_handle_marks_results_before_reseeding`, `test_disconnect_does_not_forget_previously_delivered_tool_results` and 12 more |
| `test_gemini_live_temperature.py` | defines `DummyUserConfig`, `test_google_realtime_config_does_not_expose_temperature`, `test_openai_realtime_config_does_not_expose_temperature`, `test_create_realtime_llm_service_gemini_live_uses_provider_temperature`, `test_create_realtime_llm_service_gemini_vertex_uses_provider_temperature` |
| `test_get_backend_endpoints.py` | Tests for get_backend_endpoints function in api/utils/common.py |
| `test_google_stt_service_factory.py` | defines `test_create_google_stt_service_uses_credentials_location_and_language`, `test_create_google_stt_service_falls_back_to_raw_language_codes` |
| `test_google_tts_service_factory.py` | defines `test_create_google_tts_service_uses_credentials_location_and_settings`, `test_create_google_tts_service_omits_default_speed` |
| `test_google_vertex_llm_service_factory.py` | defines `TestGoogleVertexLLMConfiguration`, `TestGoogleVertexLLMServiceFactory`, `TestGoogleVertexLLMValidation` |
| `test_google_vertex_location.py` | Where Vertex requests are processed is decided by the location we pass. |
| `test_greeting_override.py` | defines `test_text_override_wins_and_renders_hydrated_context`, `test_audio_override_uses_public_recording_id`, `test_invalid_override_falls_back_to_saved_greeting` |
| `test_grok_realtime_wrapper.py` | defines `test_initial_context_triggers_response_when_context_was_prepopulated`, `test_tts_greeting_sends_exact_static_greeting_prompt`, `test_tts_greeting_waits_for_session_updated_before_sending_prompt`, `test_messages_append_frame_sends_conversation_item`, `test_non_transition_function_call_runs_while_bot_is_speaking` and 4 more |
| `test_gym_crm_db.py` | The gym CRM on a real database, through the real routes and roles: members, plans, |
| `test_gym_rules.py` | Gym membership rules: dates, freeze allowance, expiry after a freeze, states, payments. |
| `test_health.py` | The health check: what would stop a caller from reaching the agent. |
| `test_hopper_llm_provider.py` | defines `test_hopper_llm_configuration_defaults_and_registry`, `test_hopper_llm_discriminator_parses_llm_config`, `test_create_hopper_llm_service_uses_openai_service_at_hopper_endpoint`, `test_create_hopper_llm_service_from_provider_ignores_caller_base_url`, `test_hopper_api_key_validation_lists_models_at_hopper_endpoint` and 1 more |
| `test_http_client.py` | Provider HTTP: explicit deadlines, one session per loop, honest timeout outcomes. |
| `test_http_speech_synthesis.py` | Exercise HTTP adapters through the shared synthesis pipeline without provider calls. |
| `test_hub_workflow.py` | The dynamic agent builder: sections -> blueprint -> hub-and-spokes workflow. |
| `test_huggingface_stt_service_factory.py` | defines `test_huggingface_stt_configuration_defaults_and_registry`, `test_huggingface_llm_configuration_defaults_and_registry`, `test_create_huggingface_llm_service_uses_openai_compatible_router`, `test_create_huggingface_stt_service_uses_hosted_defaults`, `test_validator_accepts_huggingface_stt_token_format` and 1 more |
| `test_initial_context.py` | defines `test_external_context_cannot_replace_reserved_run_metadata`, `test_external_context_cannot_introduce_reserved_run_metadata` |
| `test_inworld_tts_service_factory.py` | defines `test_inworld_tts_configuration_defaults`, `test_create_inworld_tts_service_uses_websocket_service_without_http_session` |
| `test_is_private_ip_candidate.py` | defines `TestIsPrivateIpCandidate`, `TestIsLocalOrCgnatIp`, `TestKeepCandidate`, `TestResolveIceFilterPolicies` |
| `test_json_parser.py` | defines `TestParseLlmJson`, `TestTryParseJson`, `TestExtractJsonObject`, `TestExtractJsonArray` |
| `test_knowledge_base_content_edit.py` | Inline editing of .txt/.md knowledge base documents. |
| `test_knowledge_base_processing_embeddings.py` | defines `FakeEmbeddingService`, `test_embed_texts_in_batches_preserves_order` |
| `test_knowledge_base_text.py` | defines `test_text_that_fits_is_returned_untouched_without_a_model_call`, `test_a_long_text_is_shortened_and_lost_numbers_are_reported`, `test_a_second_try_shortens_the_first_result`, `test_still_too_long_goes_back_to_the_owner_with_a_note`, `test_a_model_failure_keeps_the_original_for_the_owner` and 33 more |
| `test_knowledge_lifecycle_db.py` | Document ownership, deletion, recovery and audit, on a real database. |
| `test_knowledge_security_units.py` | Upload validation, malware scan hook, injection scanner, untrusted context and the scoped embedding |
| `test_langfuse_trace_visibility.py` | Trace visibility must follow the span's destination, not one global flag. |
| `test_layout.py` | Tests for position reconciliation after the LLM save round-trip. |
| `test_llm_fallback.py` | defines `keys`, `test_an_empty_balance_moves_the_call_to_groq_without_openrouter`, `test_openrouter_comes_first_as_it_has_no_tight_token_limit`, `test_a_good_or_unknown_balance_changes_nothing`, `test_other_models_do_not_read_the_balance` and 2 more |
| `test_lmnt_tts_service_factory.py` | defines `test_stored_lmnt_configuration_remains_readable_but_is_not_offered`, `test_lmnt_call_reports_retired_provider`, `test_lmnt_key_validation_rejects_retired_provider_without_network` |
| `test_logging_config.py` | defines `test_error_without_classification_gets_operator_fallback`, `test_explicit_error_classification_is_preserved`, `test_partial_error_classification_falls_back_as_a_unit`, `test_warning_only_gets_run_context`, `test_redact_query_secrets_masks_token_and_api_key` and 13 more |
| `test_loop_exception_routing.py` | Escaped-exception routing: only the known aioice teardown race is demoted. |
| `test_loop_lag.py` | Unit tests for the event-loop lag gauge. |
| `test_low_balance_notice.py` | The owner hears once when a call takes the wallet low or empty. |
| `test_managed_models.py` | Ringent-managed models: platform keys run the calls and never leak. |
| `test_masked_key_rejection.py` | defines `TestMaskedKeyRejection` |
| `test_mcp_auth.py` | defines `test_authenticate_mcp_request_accepts_bearer_authorization`, `test_authenticate_mcp_request_accepts_x_api_key`, `test_authenticate_mcp_request_rejects_missing_api_key`, `test_mounted_mcp_endpoint_authenticates_tool_calls`, `test_mounted_mcp_endpoint_rejects_unauthenticated_tool_calls` |
| `test_mcp_create_workflow.py` | defines `test_create_workflow_rejects_duplicate_api_triggers` |
| `test_mcp_custom_tool_manager.py` | defines `test_get_tool_schemas_and_handler_for_mcp`, `test_unavailable_mcp_session_contributes_nothing`, `test_call_timeout_secs_is_read_timeout_plus_buffer`, `test_per_node_mcp_filter_intersection` |
| `test_mcp_docs_search.py` | Unit tests for the MCP docs discovery tools. |
| `test_mcp_get_workflow.py` | defines `authed_user`, `test_get_workflow_returns_draft_sdk_view`, `test_get_workflow_falls_back_to_published_sdk_view` |
| `test_mcp_instructions_drift.py` | Drift guards between the static MCP guide and the live tool surface. |
| `test_mcp_integration.py` | defines `test_engine_opens_and_closes_mcp_sessions`, `test_open_mcp_sessions_swallows_db_error`, `test_open_mcp_sessions_skips_tool_when_credential_fetch_fails` |
| `test_mcp_save_workflow.py` | Integration tests for the `save_workflow` MCP tool. |
| `test_mcp_tool_creation.py` | defines `authed_user`, `test_mcp_create_tool_creates_reusable_tool`, `test_mcp_create_tool_rejects_unknown_credential`, `test_sdk_openapi_exposes_create_tool_schema_and_llm_hints`, `test_mcp_create_tool_schema_includes_validation_and_llm_hints` |
| `test_mcp_tool_definition.py` | defines `test_mcp_category_exists`, `test_mcp_migration_present_and_chained`, `test_route_reuses_shared_mcp_models`, `test_validate_mcp_definition_ok`, `test_validate_mcp_definition_defaults` and 3 more |
| `test_mcp_tool_route.py` | Route-level tests for the MCP tool definition schema. |
| `test_mcp_tool_session.py` | defines `test_mock_server_starts_and_serves`, `test_build_streamable_http_params_with_credential`, `test_build_streamable_http_params_no_credential`, `test_session_start_passes_auth_header_to_real_server`, `test_session_auth_failure_degrades_not_raises` and 9 more |
| `test_md_document_upload.py` | Tests for Markdown (.md) document upload and MIME type detection. |
| `test_message_sanitization.py` | defines `test_strip_thought_from_id`, `test_strip_thought_ids_from_messages_does_not_mutate_input` |
| `test_mfa_sessions_audit.py` | Two-factor sign-in, signing out everywhere, the audit log and CAPTCHA. |
| `test_migrate_gemini_2_5_flash_migration.py` | Tests for the b41f7c9d2e05 gemini-2.5-flash migration's model walker. |
| `test_minimax_service_factory.py` | defines `TestMiniMaxLLMConfiguration`, `TestMiniMaxTTSConfiguration`, `TestMiniMaxLLMServiceFactory`, `TestMiniMaxTTSServiceFactory` |
| `test_minio_filesystem.py` | MinIO objects are tenant data: private bucket, access only by presigned URL. |
| `test_model_listed_validation.py` | Saving a model config rejects models the provider no longer offers. |
| `test_nginx_token_logging.py` | Credentials in URLs must not reach nginx's own error log. |
| `test_node_specs.py` | Spec-quality lint. |
| `test_noveum_integration.py` | Tests for the Noveum integration package (api/services/integrations/noveum). |
| `test_oauth.py` | Continue with Google / GitHub. |
| `test_observability_metrics.py` | Exercise real OTel aggregation, Prometheus exposition, and Pipecat events. |
| `test_onboarding_profile.py` | First-run profile: validation, saving a step, completion and the trial credit. |
| `test_onboarding_route.py` | POST /onboarding/smb-setup: permissions, validation and the response shape. |
| `test_onboarding_state.py` | defines `TestOnboardingStateUpdateMerge`, `TestOnboardingStateRoutes` |
| `test_openai_live_wrapper.py` | defines `make_service`, `sent_events`, `start_session`, `test_model_dropdown_has_one_openai_provider_with_both_model_families`, `test_saved_openai_provider_routes_by_model` and 9 more |
| `test_openai_realtime_initial_context.py` | defines `test_initial_context_triggers_response_when_context_was_prepopulated`, `test_updated_context_uses_tool_result_path_after_initial_context`, `test_tts_greeting_sends_exact_static_greeting_prompt`, `test_tts_greeting_waits_for_session_updated_before_sending_prompt`, `test_function_call_executes_immediately_when_bot_is_not_speaking` and 2 more |
| `test_openai_tts_service_factory.py` | defines `test_create_openai_tts_service_uses_openai_pcm_sample_rate` |
| `test_openrouter_llm_service_factory.py` | defines `test_openrouter_llm_sends_provider_order_in_request_body`, `test_openrouter_llm_without_provider_order_keeps_default_routing` |
| `test_organization_approval.py` | Platform approval of organizations: pending, approved, rejected, suspended. |
| `test_organization_bootstrap.py` | defines `test_bootstrap_is_local_and_always_complete`, `test_bootstrap_has_no_external_platform_dependency` |
| `test_organization_concurrent_calls.py` | Org isolation and failure behavior for the public concurrency snapshot. |
| `test_organization_configuration_lease.py` | Lease semantics for organization configuration keys used as locks. |
| `test_outbound_url_security.py` | Customer-controlled URLs cannot reach anything private, in any deployment mode. |
| `test_ownership_transfer.py` | Handing over ownership must never leave an organization without an owner. |
| `test_paygent_collector.py` | defines `nova_collector`, `test_nova_usage_reaches_paygent_with_text_and_audio_split`, `test_nova_usage_with_single_modality` |
| `test_permissions.py` | Team-role permissions: the role matrix and its enforcement on real routes. |
| `test_phase0_authorization.py` | Who may do what with documents, on the real routes, and what an audit entry holds. |
| `test_phone_number_lookup_classification.py` | Phone-number ownership lookups run against the org's own provider account, |
| `test_pipecat_engine_callbacks.py` | defines `test_max_duration_callback_aborts_immediately` |
| `test_pipecat_engine_context_summarizer.py` | defines `test_restarting_and_cleanup_await_cancelled_summarization_tasks`, `test_start_without_current_node_does_not_create_task` |
| `test_pipecat_engine_context_update.py` | Tests for verifying context is updated before next LLM completion during node transitions. |
| `test_pipecat_engine_end_call.py` | Tests for verifying end_call_with_reason behavior in different scenarios. |
| `test_pipecat_engine_node_switch_with_user_speech.py` | Tests for verifying behavior when node switch and user speech happen simultaneously. |
| `test_pipecat_engine_tool_calls.py` | Tests for tool calls with PipecatEngine and MockLLM. |
| `test_pipecat_engine_transition_mute.py` | Tests verifying user is muted while a transition function is executing. |
| `test_pipecat_engine_variable_extraction.py` | Tests for verifying variable extraction is triggered for the correct node during transitions. |
| `test_pipeline_cancellation.py` | defines `MockTransport`, `BusyWaitProcessor`, `test_interruption_with_blocked_end_frame` |
| `test_pipeline_error_handling.py` | defines `campaign_call`, `test_terminal_errors_count_once_per_campaign_call`, `test_finalization_error_cannot_suppress_campaign_failure`, `test_failure_accounting_error_does_not_abort_finalization`, `test_diagnostics_failure_cannot_abort_call_completion` and 7 more |
| `test_pipeline_metrics_aggregator.py` | defines `aggregator`, `test_gemini_modality_counts_survive_aggregation_and_public_serialization`, `test_nova_audio_counts_survive_aggregation_and_public_serialization`, `test_sums_all_token_counts_across_turns`, `test_distinguishes_unreported_counts_from_zero` and 2 more |
| `test_pipeline_workflow_reuse.py` | The pipeline entry reuses the workflow the call's socket handler just read. |
| `test_post_call_integrations.py` | CRM Sync and WhatsApp Follow-up post-call integrations. |
| `test_posthog_client.py` | defines `FakePostHog`, `test_group_identify_uses_stable_server_distinct_id`, `test_group_identify_preserves_real_distinct_id` |
| `test_pre_call_fetch.py` | defines `TestExtractInitialContext` |
| `test_public_agent_routes.py` | defines `outbound_configuration_is_ready`, `numbers_not_on_do_not_call_list`, `test_public_agent_rejects_incomplete_outbound_setup_before_run_creation`, `test_trigger_route_executes_as_workflow_owner`, `test_trigger_route_uses_requested_configured_caller_id` and 9 more |
| `test_public_embed_chat.py` | Tests for the public embed chat surface. |
| `test_public_embed_cors.py` | defines `test_options_config_returns_acao_for_allowed_origin`, `test_options_config_accepts_allowed_localhost_port`, `test_options_config_rejects_unknown_token`, `test_options_config_rejects_disallowed_origin`, `test_get_config_includes_acao_header` and 16 more |
| `test_public_signaling_origin.py` | Tests for public WebRTC signaling allowed-domain enforcement. |
| `test_qa_analysis_non_dict_response.py` | Regression test for QA analysis when the LLM returns a non-dict JSON value. |
| `test_qa_llm_config.py` | Tests for centralized QA LLM service creation (#527). |
| `test_qa_llm_inference_failures.py` | QA LLM failures retry when transient and report classified when final. |
| `test_qa_usage_context.py` | defines `test_per_node_qa_uses_centralized_qa_llm_service`, `test_node_summary_uses_centralized_qa_llm_service` |
| `test_rag_permissions_db.py` | Direct API requests meet the same permission rules as the screens: a viewer cannot approve, upload or delete |
| `test_rag_security_db.py` | RAG security on a real database: tenant isolation on every retrieval path, agent-to-document |
| `test_realtime_conversation_contract.py` | Exercise shared conversation policy through the real provider adapters. |
| `test_realtime_feedback_events.py` | defines `test_build_function_call_end_event_serializes_results`, `test_stamp_and_sort_realtime_feedback_events`, `test_transcript_can_include_end_timestamps_without_changing_default_format` |
| `test_realtime_feedback_observer.py` | defines `test_observer_streams_upstream_only_transcription_frames`, `test_observer_ignores_upstream_broadcast_transcription_sibling`, `test_agent_speech_is_logged_once_without_persisting_each_tts_word`, `test_observer_waits_for_tts_text_from_output_transport`, `test_observer_classifies_each_distinct_error_frame` and 11 more |
| `test_realtime_message_append.py` | defines `test_openai_realtime_messages_append_frame_sends_conversation_item`, `test_user_idle_handler_uses_realtime_append_path` |
| `test_recording_router_node_config.py` | Recording instructions and routing follow the same formatted node prompt. |
| `test_recording_router_processor.py` | Tests for RecordingRouterProcessor mixed-marker handling. |
| `test_resolve_effective_config.py` | TDD tests for resolve_effective_config(). |
| `test_ringent_sdk.py` | Tests for the Python runtime SDK (`ringent_sdk`). |
| `test_ringent_sdk_typed.py` | Tests for the typed SDK (`ringent_sdk.typed`). |
| `test_run_integrations_webhook.py` | defines `test_build_webhook_payload_injects_disposition_when_absent`, `test_build_webhook_payload_preserves_template_disposition`, `test_build_webhook_payload_renders_requested_transcript_url`, `test_build_webhook_payload_empty_disposition_when_context_missing`, `test_build_render_context_exposes_public_transcript_download_url` and 18 more |
| `test_run_list_pagination_bounds.py` | Pagination bounds for the workflow-run and campaign-run list endpoints. |
| `test_run_pipeline_realtime_turn_config.py` | defines `test_gemini_realtime_uses_local_vad_without_local_interruptions`, `test_gemini_vertex_realtime_uses_same_turn_config_as_gemini_live`, `test_nova_sonic_uses_local_vad_without_local_interruptions`, `test_openai_realtime_uses_provider_turn_frames_without_local_vad`, `test_azure_realtime_uses_provider_turn_frames_without_local_vad` and 17 more |
| `test_run_usage_response.py` | defines `test_format_public_usage_info` |
| `test_s3_signed_url.py` | defines `test_split_recording_keys_are_workflow_run_artifacts_not_org_keys`, `test_legacy_recording_keys_do_not_fall_through_to_org_scoped_auth`, `test_known_org_scoped_keys_extract_org_id`, `test_unknown_numeric_prefix_is_not_treated_as_org_scoped` |
| `test_saas_platform_db.py` | SaaS platform on a real database: plans and limits, subscription lifecycle, usage events, |
| `test_sarvam_service_factory.py` | defines `TestSarvamLLMConfiguration`, `TestSarvamLLMServiceFactory`, `TestSarvamSTTServiceFactory`, `TestSarvamTTSServiceFactory` |
| `test_sdk_sync.py` | Drift guard: committed SDK typed files must match what codegen |
| `test_security.py` | Abuse protection: rate limits, brute-force lockout, password limits and |
| `test_seed_plans.py` | scripts/seed_plans.py: a dry run by default, creates only what is missing, never overwrites an edited plan |
| `test_service_factory_failure_reporting.py` | defines `test_service_factory_classifies_constructor_failure_and_reraises`, `test_service_factory_tags_success_with_authoritative_ownership` |
| `test_session_secret_startup_check.py` | A reachable deployment must not start with a guessable session secret. |
| `test_silero_vad_sharing.py` | The Silero ONNX session is shared per process; each call keeps its own VAD state. |
| `test_smallest_service_factory.py` | defines `test_smallest_tts_configuration_defaults_and_registry`, `test_smallest_stt_configuration_defaults_and_registry`, `test_validator_accepts_smallest_services`, `test_create_smallest_tts_service_normalizes_hyphenated_model_values` |
| `test_smb_adversarial.py` | Trying to break the business module: hostile and odd input, tampered state. |
| `test_smb_agent.py` | Editing the ready-made agent later: settings are saved with it and rebuilt from them. |
| `test_smb_business_flow.py` | The business module end to end over HTTP: Quick setup, edit, calls on the dashboard, flag. |
| `test_smb_call_flow.py` | The path a call takes inside the ready-made agent is the same in every variant. |
| `test_smb_crm_flow.py` | A Quick setup agent that uses Ringent's CRM, and the call note written after a call. |
| `test_smb_dispositions.py` | Quick setup lists the call outcomes the owner mail and WhatsApp confirmation need. |
| `test_smb_languages.py` | Every language the ready-made agent speaks is complete, in the right script, and wired to the voice. |
| `test_smb_setup.py` | The one-shot small-business setup, with the real handlers replaced by fakes. |
| `test_smb_setup_rerun.py` | Quick setup run again: a renamed business keeps its Plivo config, a new |
| `test_smb_template.py` | The ready-made small-business booking agent. |
| `test_soniox_stt_service_factory.py` | defines `test_soniox_stt_configuration_exposes_defaults_and_languages`, `test_soniox_stt_config_parses_from_stt_union`, `test_soniox_stt_uses_local_turns_with_language_hint`, `test_soniox_stt_multi_language_sends_no_hints`, `test_soniox_stt_passes_keyterms_as_context_terms` |
| `test_speaches_service_factory.py` | defines `test_create_speaches_stt_service_uses_http_base_url` |
| `test_speech_playback_pipeline.py` | Playback contracts exercised through real aggregation, TTS and output queues. |
| `test_speech_synthesis.py` | WAV synthesis through normal TTS frame processing and asynchronous receivers. |
| `test_speechify_tts_service_factory.py` | defines `speechify_pipecat_stub`, `test_speechify_tts_configuration_defaults`, `test_speechify_language_options_cover_every_model`, `test_create_speechify_tts_service_uses_transport_sample_rate`, `test_create_speechify_tts_service_converts_language` and 9 more |
| `test_speechmatics_stt_service_factory.py` | defines `test_speechmatics_factory_uses_agent_stt_and_preserves_local_turn_detection`, `test_speechmatics_default_is_current_agent_model` |
| `test_staging_preflight.py` | scripts/staging_preflight.py: the checks run before any real call, and nothing it prints is a secret. |
| `test_storage_key_org_scope.py` | Storage keys come from the client, so each reader must check the org prefix. |
| `test_team_bulk_invite.py` | Bulk invites: each address checked on its own, one failure does not stop the rest. |
| `test_telephony_factory.py` | defines `test_get_telephony_provider_for_run_casts_numeric_string_config_id`, `test_get_telephony_provider_for_run_rejects_non_numeric_string_config_id`, `test_load_credentials_for_transport_casts_numeric_string_config_id`, `test_load_telephony_config_by_id_casts_numeric_string_before_db_lookup`, `test_load_telephony_config_by_id_rejects_inactive_row` and 5 more |
| `test_telephony_helper.py` | Tests for shared telephony webhook request parsing. |
| `test_telephony_routes.py` | defines `test_initiate_call_rejects_incomplete_setup_before_run_creation`, `test_initiate_call_executes_as_workflow_owner_for_shared_org_workflow`, `test_initiate_call_uses_draft_template_context_with_provider_overrides`, `test_initiate_call_uses_organization_preference_phone_number`, `test_initiate_call_rejects_existing_run_for_different_workflow` and 9 more |
| `test_template_renderer.py` | defines `test_initial_context_prefix_resolves_against_flat_context`, `test_initial_context_prefix_prefers_explicit_initial_context`, `test_initial_context_prefix_uses_fallback_when_missing_from_both_contexts`, `test_clock_variables_are_not_asked_of_source_data`, `test_clock_variables_still_render` |
| `test_tenant_isolation_db.py` | Journey E: two organizations on a real database. Every route that takes a record id |
| `test_termination_funnel.py` | A pipeline that wants to stop asks the engine to end the call instead. |
| `test_text_and_audio_playback.py` | Tests for text and audio playback in greetings, transitions, and tool messages. |
| `test_text_chat_inactivity.py` | defines `test_sweep_enqueues_inactive_sessions`, `test_sweep_waits_for_workflow_inactivity_timeout`, `test_sweep_caps_candidate_pages`, `test_sweep_caps_enqueued_completion_jobs`, `test_completion_job_ignores_session_that_became_active` and 4 more |
| `test_text_chat_logs.py` | defines `test_visible_text_chat_turns_trims_to_cursor_branch`, `test_build_text_chat_realtime_feedback_events_uses_visible_branch_and_dedupes_node_transitions` |
| `test_text_chat_session_service.py` | defines `test_build_pending_text_chat_turn_sets_pending_shape`, `test_truncate_text_chat_future_turns_moves_rewound_branch_to_discarded_future`, `test_validate_text_chat_turn_cursor_raises_for_missing_turn`, `test_reload_text_chat_session_uses_run_id_to_resolve_organization`, `test_execute_pending_turn_surfaces_original_exception_message` and 7 more |
| `test_tool_safety.py` | The model chooses declared parameters only; the owner's values and secrets are out of reach. |
| `test_tool_schema.py` | defines `test_transfer_call_destination_accepts_initial_context_template`, `test_transfer_call_destination_accepts_provider_specific_literal`, `test_transfer_call_static_allows_empty_draft_destination`, `test_transfer_call_normalizes_blank_call_disposition`, `test_transfer_call_disposition_has_a_bounded_size` and 11 more |
| `test_transfer_context_mapping.py` | defines `test_unprefixed_path_prefers_gathered_context_over_initial_context`, `test_unprefixed_path_falls_back_to_initial_context`, `test_unprefixed_extracted_variable_still_precedes_initial_context`, `test_explicit_gathered_context_path_does_not_fall_back_to_initial_context`, `test_context_mapping_accepts_provider_destination_formats` and 3 more |
| `test_transfer_introduction.py` | Transfer introductions use inherited context and fail open within a budget. |
| `test_transfer_introduction_handler.py` | Tool settings reach both-leg playback only after successful preparation. |
| `test_transfer_message_playback.py` | Tests for the pre-transfer message playing before the call is handed off. |
| `test_trial_credit.py` | Trial credit for new business accounts, set from the admin panel. |
| `test_trigger_path_validation.py` | defines `test_validate_trigger_paths_rejects_invalid_path_segments`, `test_validate_trigger_paths_rejects_long_and_duplicate_paths`, `test_validate_trigger_paths_detects_duplicate_when_first_node_has_no_id` |
| `test_ts_bridge.py` | End-to-end tests for the Node TS validator bridge. |
| `test_ttfb_kind.py` | defines `test_ttfb_kind`, `test_avg_ttfb_counts_only_llm_measurements`, `test_avg_ttfb_reads_untagged_events_as_llm`, `test_avg_ttfb_is_none_without_llm_measurements` |
| `test_tts_cache.py` | Cache isolation, failure behavior, and MiniMax replay through real pipelines. |
| `test_tts_cache_reservations.py` | Contributor selection and lease ownership against isolated real Redis keys. |
| `test_tts_cache_routes.py` | Exercise authenticated cache management against real, isolated Redis keys. |
| `test_tts_endframe_with_audio_write_failure.py` | Tests for TTS pause_frame_processing with audio write failure scenarios. |
| `test_tuner_sip_correlation.py` | Tuner consumes persisted SIP metadata and only exports correlation headers. |
| `test_tunnel_url_cache.py` | TunnelURLProvider caches the cloudflared lookup so /health doesn't stall on it. |
| `test_ultravox_realtime_wrapper.py` | defines `test_tts_greeting_triggers_initial_connect`, `test_initial_context_connects_without_replay`, `test_system_instruction_update_marks_stage_update_required`, `test_node_transition_updates_native_stage_without_reconnecting`, `test_ordinary_tool_result_uses_standard_tool_response` and 16 more |
| `test_unit_economics.py` | Guards for the financial model in scripts/finance/unit_economics.py (changes no price). |
| `test_unregistered_function_call.py` | Tests for LLM behavior when calling an unregistered function. |
| `test_user_configuration_upsert.py` | defines `test_upsert_user_configuration_value_uses_atomic_conflict_update`, `test_upsert_user_configuration_value_updates_existing_row` |
| `test_user_configuration_validation.py` | defines `test_validate_user_configurations_marks_stale_org_v2_config_validated`, `test_validate_user_configurations_uses_fresh_org_v2_validation_cache` |
| `test_user_configured_service_url_security.py` | defines `test_local_model_url_needs_an_explicit_entry_in_every_mode`, `test_saas_blocks_local_and_internal_service_urls`, `test_saas_rejects_unsupported_service_url_schemes`, `test_saas_checks_resolved_hostname_ips`, `test_saas_allows_public_service_url` and 18 more |
| `test_user_default_configurations.py` | Tests for backend-owned defaults exposed to generated clients. |
| `test_user_email_case_insensitive.py` | defines `test_user_email_writes_lowercase_and_looks_up_case_insensitively` |
| `test_user_idle_handler.py` | Simulates a realistic conversation and tests the user idle handler behavior. |
| `test_user_muting_during_bot_speech.py` | Tests for verifying user muting behavior based on bot speaking state. |
| `test_voice_metrics.py` | Call-lifecycle, interruption, tool and provider-error metrics. |
| `test_voices_catalog.py` | defines `test_static_catalog_without_org_key`, `test_sarvam_catalog_follows_model`, `test_live_catalog_used_when_key_present_and_falls_back_on_error`, `test_filters_apply_to_voices_but_not_facets`, `test_unknown_catalog_returns_empty_list_for_manual_entry` |
| `test_webrtc_offer_completed_run.py` | An offer naming a finished run is refused on the signalling channel. |
| `test_webrtc_pipeline_task_logging.py` | The smallwebrtc pipeline task must never leak an unretrieved exception. |
| `test_webrtc_signaling_concurrency.py` | defines `test_public_embed_offer_rejects_when_org_concurrency_limit_reached`, `test_public_embed_renegotiation_does_not_acquire_another_slot`, `test_signaling_websocket_rejects_run_not_owned_by_workflow`, `test_signaling_websocket_accepts_matching_workflow_and_run` |
| `test_webrtc_signaling_ice_filter_policies.py` | defines `test_force_turn_relay_on_cgnat_server_drops_public_inbound_candidates`, `test_force_turn_relay_on_public_server_drops_private_inbound_candidates`, `test_force_turn_relay_on_plain_private_lan_keeps_prior_unfiltered_behavior`, `test_keep_candidate_public_policy_drops_public_keeps_private`, `test_keep_candidate_relay_always_passes_regardless_of_policy` and 3 more |
| `test_widget_texts_schema.py` | defines `test_defaults_serialize_with_camel_case_settings_keys`, `test_resolve_applies_overrides_and_trims`, `test_resolve_falls_back_for_blank_unknown_and_non_string_entries`, `test_resolve_tolerates_missing_settings` |
| `test_workflow_archive_password.py` | Deleting (archiving) an agent asks for the account password; restoring does not. |
| `test_workflow_completion_external_pbx.py` | The completion job actually reaches the external-PBX write-back. |
| `test_workflow_configuration_policy.py` | defines `test_disabled_external_pbx_policy_preserves_hidden_mappings`, `test_disabled_external_pbx_policy_rejects_mapping_changes`, `test_disabled_external_pbx_policy_preserves_hidden_lead_headers`, `test_disabled_external_pbx_policy_rejects_lead_header_changes`, `test_enabled_external_pbx_policy_does_not_load_workflow` |
| `test_workflow_configurations_schema.py` | defines `test_user_speech_timeout_default_within_bounds`, `test_user_speech_timeout_accepts_cap`, `test_user_speech_timeout_rejects_over_cap`, `test_user_speech_timeout_rejects_non_positive`, `test_max_call_duration_default_within_bounds` and 35 more |
| `test_workflow_create_route.py` | defines `test_create_workflow_rejects_invalid_trigger_path_before_db_write`, `test_create_workflow_rejects_duplicate_api_triggers_before_db_write`, `test_update_workflow_rejects_duplicate_transition_tools_before_db_write`, `test_update_workflow_rejects_transition_custom_tool_collision_before_db_write`, `test_create_workflow_run_uses_draft_and_template_context` and 1 more |
| `test_workflow_draft_concurrency.py` | Concurrent draft saves for one workflow must end with exactly one draft. |
| `test_workflow_embed_script.py` | Tests for the copy-paste embed snippet. |
| `test_workflow_generator.py` | Tests for the local workflow generator (no external platform involved). |
| `test_workflow_graph_constraints.py` | Regression tests for WorkflowGraph edge/graph constraints + the |
| `test_workflow_list_route.py` | defines `test_workflow_fetch_list_includes_workflow_uuid`, `test_a_deleted_agent_lists_when_it_will_be_removed`, `test_workflow_fetch_invalid_status_returns_422_without_db_query`, `test_workflow_fetch_valid_single_status_passes_through`, `test_workflow_fetch_comma_separated_status_queries_each_value` and 3 more |
| `test_workflow_purge_db.py` | Deleted agents are removed for good after the retention period, on a real database. |
| `test_workflow_qa_masking.py` | defines `TestMaskWorkflowDefinition`, `TestMergeWorkflowApiKeys`, `TestMaskAndMergeRoundTrip` |
| `test_workflow_run_call_tags.py` | Call tags survive two writers meeting on the same finishing run. |
| `test_workflow_run_creation.py` | defines `test_prepare_inputs_uses_draft_and_merges_template_context`, `test_prepare_inputs_does_not_check_draft_or_merge_templates_by_default`, `test_prepare_inputs_falls_back_to_published_when_draft_missing`, `test_prepare_inputs_uses_current_definition_when_released_missing`, `test_prepare_inputs_falls_back_to_workflow_template_context_when_definition_context_is_none` and 2 more |
| `test_workflow_run_failure.py` | defines `test_mark_workflow_run_failed_records_error_and_completes_run`, `test_mark_workflow_run_failed_swallows_db_errors`, `test_mark_workflow_run_failed_swallows_enqueue_errors` |
| `test_workflow_run_filters.py` | Tests for the direction / channel filters used by the usage page. |
| `test_workflow_secret_encryption_db.py` | Secrets in call flows and agent settings, and moving every secret between keys. |
| `test_workflow_text_chat.py` | defines `test_text_chat_checkpoint_messages_round_trip_google_thought_signature`, `test_text_chat_session_creation_requires_selected_organization`, `test_user_can_end_text_chat_session`, `test_text_chat_session_creation_executes_initial_assistant_turn`, `test_text_chat_pre_call_fetch_hydrates_initial_context_once` and 17 more |
| `test_workflow_tool_name_validation.py` | defines `test_duplicate_custom_tool_function_names_are_rejected_per_node`, `test_custom_tool_collision_is_scoped_to_its_node` |
| `test_workflow_versioning.py` | TDD tests for workflow versioning lifecycle. |
| `test_xai_tts_service_factory.py` | defines `test_xai_tts_configuration_defaults`, `test_create_xai_tts_service_uses_websocket_streaming`, `test_create_xai_tts_service_converts_language`, `test_create_xai_tts_service_falls_back_to_english_for_unknown_language`, `test_create_xai_tts_service_preserves_auto_language` and 4 more |
| `test_fix_acceptance.py` | Final FitZone acceptance (run id gymsim-fix): one lead becomes a member and goes through a month of the things a |
| `test_fix_cleanup.py` | The simulation cleanup script: dry run changes nothing, delete takes only the named run, a similar-looking |
| `test_fix_clock_more.py` | The business clock beyond the gym: plan periods and the renewal sweep, a campaign's calling window across |
| `test_fix_conversion.py` | Lead to member conversion (post-simulation fix): same contact, one membership, idempotent, no payment implied. |
| `test_fix_hours.py` | Opening hours and holidays: saved through the screen's API, validated, and answered by the agent from the |
| `test_fix_identity.py` | Caller identity for the phone agent: a one-time code to the registered mobile, checked by the backend, |
| `test_fix_sms.py` | The production SMS sender for caller verification, against a fake Plivo (no real SMS is sent): DLT fields, |
| `test_fix_tools.py` | The gym agent's new CRM operations (post-simulation fix): hours and prices, freeze days, own appointments |
| `test_fix_virtual_clock.py` | A month replayed on the virtual business clock (October 2026, entirely in the host's past): attendance, |
| `test_fix_wallet.py` | Wallet protection for calls: running calls hold part of the balance, and a new call may only last as long as |
| `test_w1_crm_month.py` | W1: FitZone Fitness Club, one month of CRM life through the real routes (local test_db only). |
| `test_w2_voice_tools.py` | W2: voice-agent scenarios A-J for FitZone through the real CRM tool (workflow/tools/crm.py) |
| `test_w3_rag.py` | W3 - FitZone knowledge base / RAG through the REAL pipeline (local test database only). |
| `test_w4_security.py` | Worker 4: roles, record scope, money visibility and identifier manipulation for the FitZone |
| `test_w5_billing_telephony_support.py` | W5: FitZone billing test mode, telephony/records wiring, support. Local test DB only; real Plivo/Razorpay NOT TESTED. |
| `test_call_events.py` | Exercise enabled event capture through the real call completion path. |
| `test_run_pipeline.py` | Integration tests for ``api.services.pipecat.run_pipeline._run_pipeline``. |
| `test_run_pipeline_text_greeting.py` | Integration test for the text-greeting flow through ``_run_pipeline``. |
| `test_ari_bridge_cleanup.py` | defines `test_bridge_cleanup_verifies_conflicts` |
| `test_ari_deactivation.py` | Auto-deactivation and log-throttling policy for ARI connections. |
| `test_ari_dial_string.py` | How an ARI configuration turns a destination into a dial string. |
| `test_ari_manager_transfer_teardown.py` | defines `fake_call_concurrency`, `test_completed_transfer_tears_down_destination_when_caller_leaves`, `test_completed_transfer_tears_down_caller_when_destination_leaves`, `test_stasis_end_releases_concurrency_slot_on_normal_teardown`, `test_completed_transfer_destination_destroyed_without_transfer_mapping_is_ignored` |
| `test_ari_origination.py` | Outbound ARI events can arrive before the originate HTTP response. |
| `test_ari_stasis_app_name.py` | Stasis application naming for ARI configurations. |
| `test_call_metrics_routes.py` | Call-lifecycle metrics through the real inbound dispatcher and the media socket. |
| `test_call_transfer_manager.py` | Tests for CallTransferManager Redis-backed transfer-context lookup. |
| `test_default_outbound_adoption.py` | Which configuration an organization treats as its default outbound. |
| `test_external_pbx_configuration.py` | defines `test_nested_external_pbx_secrets_are_masked_without_mutating_source`, `test_nested_masked_external_pbx_secrets_are_restored_on_update` |
| `test_failure_reporting.py` | defines `test_ari_failure_reporting_preserves_repeated_occurrences`, `test_outbound_instrumentation_classifies_and_reraises`, `test_outbound_instrumentation_preserves_success_result`, `test_inbound_validation_mapping_separates_config_and_quota`, `test_signature_failure_is_not_customer_notification_eligible` and 2 more |
| `test_inactive_config_routing.py` | defines `test_runtime_configuration_queries_exclude_inactive_rows`, `test_inbound_route_queries_exclude_inactive_configuration`, `test_find_inbound_route_by_called_number_unique_match`, `test_find_inbound_route_by_called_number_ambiguous_returns_none` |
| `test_inbound_dispatch_business.py` | Which agent answers a call to a business number, and what the caller hears when none can. |
| `test_inbound_idempotency.py` | A redelivered inbound webhook must not start a second call. |
| `test_inbound_idempotency_db.py` | The claim table under real concurrency: separate connections, real commits. |
| `test_inbound_query_budget.py` | How many SQL statements an inbound call costs, and what must not be reused. |
| `test_inbound_routing_guard.py` | The inbound routing key must stay unambiguous across every save path. |
| `test_media_ws_single_claim.py` | A telephony run accepts one media connection, and forged status is refused. |
| `test_phone_number_validation.py` | defines `test_twilio_validation_requires_an_exact_owned_number`, `test_twilio_validation_rejects_unowned_number`, `test_twilio_missing_number_is_an_idempotent_detach`, `test_plivo_validation_uses_account_number_resource`, `test_vonage_validation_exact_matches_owned_number` and 13 more |
| `test_select_from_number.py` | Caller-ID selection for one-off outbound calls. |
| `test_setup_checklists.py` | Outbound readiness across the provider registry. |
| `test_sip_metadata.py` | Provider webhook normalization keeps carrier and SIP identifiers separate. |
| `test_status_processor.py` | defines `test_initialized_no_answer_enqueues_workflow_completion`, `test_running_terminal_status_does_not_enqueue_workflow_completion` |
| `test_transfer_introduction.py` | Provider playback, media capabilities, and signed introduction webhooks. |
| `test_transfer_result_auth.py` | The Twilio transfer status callback must be signed, scoped to its transfer and idempotent. |
| `test_trunks.py` | Trunks as rows, and phone numbers attached to them. |
| `test_ws_auth.py` | Capability-token auth for the telephony media WebSocket (issue #598). |
| `test_ws_auth_hardening.py` | The media WebSocket token: expiring, bound to one run, single use, fail-closed. |
| `test_inbound_verification.py` | Cloudonix inbound webhooks are authenticated by X-CX-APIKey, and a bad key is refused. |
| `test_provider.py` | defines `test_sip_connectivity_details_include_regional_transports_and_origin_ips`, `test_sip_connectivity_details_are_absent_without_a_domain_uuid`, `test_provider_without_sip_capability_is_not_instantiated`, `test_sip_connectivity_details_serialize_on_configuration_detail`, `test_preprocess_fetches_domain_uuid_when_it_is_missing` and 31 more |
| `test_routes.py` | Regression tests for Cloudonix CDR webhook handling. |
| `test_setup.py` | Outbound readiness for a Cloudonix configuration. |
| `test_transfer_result_auth.py` | The Cloudonix transfer callback must carry a transfer-bound token and be idempotent. |
| `test_provider.py` | Unit tests for Exotel telephony provider (Connect Voice AI + inbound). |
| `test_routes.py` | Status callback route tests for Exotel. |
| `test_provider.py` | defines `test_transfer_call_dials_destination_with_answer_and_hangup_urls`, `test_link_number_points_the_number_at_the_application`, `test_link_number_reports_plivos_refusal`, `test_link_number_needs_an_application` |
| `test_routes.py` | defines `test_plivo_xml_route_accepts_valid_signature_with_extra_query_param`, `test_plivo_status_callback_rejects_missing_signature`, `test_destination_answer_is_published_once_for_duplicate_callbacks`, `test_original_leg_xml_does_not_publish_destination_answered`, `test_transfer_result_publishes_terminal_failure` and 5 more |
| `test_strategies.py` | defines `test_transfer_strategy_redirects_original_call_to_conference_xml`, `test_transfer_strategy_cleans_up_when_plivo_rejects_redirect`, `test_hangup_strategy_treats_already_ended_call_as_success` |
| `test_external_pbx.py` | defines `test_vicidial_adapter_captures_identity_and_configured_lead_fields`, `test_vicidial_adapter_reads_only_identity_fields_when_unconfigured`, `test_vicidial_adapter_ignores_duplicate_and_invalid_lead_fields`, `test_vicidial_lead_header_log_separates_empty_from_never_requested`, `test_vicidial_adapter_returns_none_without_callerid` and 36 more |
| `test_events_capability_token.py` | Pre-auth capability-token gate for the Telnyx events route (#780 review). |
| `test_events_route_uniform_404.py` | Uniform-404 behavior of the Telnyx events route (eryon-ai/ringent#780). |
| `test_events_token_lifecycle.py` | The Telnyx call-events token: bounded lifetime, bound to one run, one of two checks. |
| `test_provider.py` | defines `test_verify_inbound_signature_accepts_valid_telnyx_signature`, `test_verify_inbound_signature_rejects_tampered_body`, `test_verify_inbound_signature_rejects_missing_signature_header`, `test_verify_inbound_signature_rejects_missing_timestamp_header`, `test_verify_inbound_signature_rejects_missing_config_public_key` and 21 more |
| `test_transfer_result_auth.py` | The Telnyx transfer-result webhook must be signed, bound to its transfer and at-most-once. |
| `test_routes.py` | defines `test_twiml_route_accepts_valid_signature_with_extra_query_param`, `test_twiml_route_rejects_missing_signature`, `test_twilio_status_callback_rejects_legacy_header_name`, `test_twilio_status_callback_accepts_valid_signature` |
| `test_strategies.py` | defines `test_hangup_missing_credentials_is_user_owned_config_error`, `test_hangup_missing_call_sid_is_operator_owned_system_error` |
| `test_phone_number_sync.py` | defines `test_phone_number_sync_passes_none_to_provider_when_detaching`, `test_clearing_inbound_workflow_detaches_provider_number`, `test_deleting_phone_number_detaches_provider_number`, `test_failed_detach_preserves_local_phone_number` |
| `test_routes.py` | defines `test_vobiz_hangup_callback_accepts_signed_form_body`, `test_vobiz_ring_callback_accepts_signed_form_body`, `test_vobiz_verify_webhook_signature_accepts_v3_and_strips_query`, `test_vobiz_verify_inbound_signature_accepts_v2`, `test_vobiz_configure_inbound_updates_application_and_attaches_number` and 8 more |
| `test_provider.py` | defines `test_verify_inbound_signature_accepts_valid_vonage_signed_webhook`, `test_verify_inbound_signature_rejects_tampered_payload`, `test_verify_inbound_signature_rejects_missing_signature_secret`, `test_verify_inbound_signature_rejects_wrong_api_key_claim`, `test_parse_inbound_webhook_uses_signed_api_key_claim_for_account_id` and 4 more |

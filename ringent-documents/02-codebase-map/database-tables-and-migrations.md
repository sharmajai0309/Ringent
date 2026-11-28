# Database tables and migrations

Generated from `__tablename__` in the model files and from `api/alembic/versions`. Columns and relations are in `01-architecture/03-data-model.md`.

## Tables

| Table | Model class | File |
|---|---|---|
| `crm_pipeline_stages` | CrmPipelineStageModel | `api/db/crm_models.py` |
| `crm_lead_sources` | CrmLeadSourceModel | `api/db/crm_models.py` |
| `crm_contacts` | CrmContactModel | `api/db/crm_models.py` |
| `crm_activities` | CrmActivityModel | `api/db/crm_models.py` |
| `crm_staff` | CrmStaffModel | `api/db/crm_models.py` |
| `crm_staff_shifts` | CrmStaffShiftModel | `api/db/crm_models.py` |
| `crm_staff_time_off` | CrmStaffTimeOffModel | `api/db/crm_models.py` |
| `crm_tasks` | CrmTaskModel | `api/db/crm_models.py` |
| `crm_appointments` | CrmAppointmentModel | `api/db/crm_models.py` |
| `crm_custom_field_definitions` | CrmCustomFieldDefinitionModel | `api/db/crm_models.py` |
| `organization_template_installations` | TemplateInstallationModel | `api/db/crm_models.py` |
| `gym_plans` | GymPlanModel | `api/db/crm_models.py` |
| `gym_memberships` | GymMembershipModel | `api/db/crm_models.py` |
| `gym_attendance` | GymAttendanceModel | `api/db/crm_models.py` |
| `knowledge_collections` | KnowledgeCollectionModel | `api/db/crm_models.py` |
| `knowledge_collection_documents` | KnowledgeCollectionDocumentModel | `api/db/crm_models.py` |
| `crm_connections` | CrmConnectionModel | `api/db/crm_models.py` |
| `crm_external_links` | CrmExternalLinkModel | `api/db/crm_models.py` |
| `crm_field_mappings` | CrmFieldMappingModel | `api/db/crm_models.py` |
| `crm_sync_jobs` | CrmSyncJobModel | `api/db/crm_models.py` |
| `estate_parties` | EstatePartyModel | `api/db/estate_models.py` |
| `estate_properties` | EstatePropertyModel | `api/db/estate_models.py` |
| `estate_listings` | EstateListingModel | `api/db/estate_models.py` |
| `estate_enquiries` | EstateEnquiryModel | `api/db/estate_models.py` |
| `estate_site_visits` | EstateSiteVisitModel | `api/db/estate_models.py` |
| `estate_offers` | EstateOfferModel | `api/db/estate_models.py` |
| `gym_member_profiles` | GymMemberProfileModel | `api/db/gym_models.py` |
| `gym_membership_freezes` | GymMembershipFreezeModel | `api/db/gym_models.py` |
| `gym_membership_events` | GymMembershipEventModel | `api/db/gym_models.py` |
| `gym_payments` | GymPaymentModel | `api/db/gym_models.py` |
| `gym_sessions` | GymSessionModel | `api/db/gym_models.py` |
| `gym_session_bookings` | GymSessionBookingModel | `api/db/gym_models.py` |
| `users` | UserModel | `api/db/models.py` |
| `user_configurations` | UserConfigurationModel | `api/db/models.py` |
| `platform_settings` | PlatformSettingModel | `api/db/models.py` |
| `organizations` | OrganizationModel | `api/db/models.py` |
| `organization_invites` | OrganizationInviteModel | `api/db/models.py` |
| `do_not_call_numbers` | DoNotCallNumberModel | `api/db/models.py` |
| `audit_events` | AuditEventModel | `api/db/models.py` |
| `api_keys` | APIKeyModel | `api/db/models.py` |
| `organization_configurations` | OrganizationConfigurationModel | `api/db/models.py` |
| `telephony_configurations` | TelephonyConfigurationModel | `api/db/models.py` |
| `telephony_trunks` | TelephonyTrunkModel | `api/db/models.py` |
| `inbound_call_claims` | InboundCallClaimModel | `api/db/models.py` |
| `telephony_phone_numbers` | TelephonyPhoneNumberModel | `api/db/models.py` |
| `integrations` | IntegrationModel | `api/db/models.py` |
| `workflow_definitions` | WorkflowDefinitionModel | `api/db/models.py` |
| `folders` | FolderModel | `api/db/models.py` |
| `workflows` | WorkflowModel | `api/db/models.py` |
| `workflow_templates` | WorkflowTemplates | `api/db/models.py` |
| `workflow_runs` | WorkflowRunModel | `api/db/models.py` |
| `workflow_run_text_sessions` | WorkflowRunTextSessionModel | `api/db/models.py` |
| `organization_usage_cycles` | OrganizationUsageCycleModel | `api/db/models.py` |
| `campaigns` | CampaignModel | `api/db/models.py` |
| `queued_runs` | QueuedRunModel | `api/db/models.py` |
| `embed_tokens` | EmbedTokenModel | `api/db/models.py` |
| `embed_sessions` | EmbedSessionModel | `api/db/models.py` |
| `agent_triggers` | AgentTriggerModel | `api/db/models.py` |
| `external_credentials` | ExternalCredentialModel | `api/db/models.py` |
| `external_operations` | ExternalOperationModel | `api/db/models.py` |
| `webhook_deliveries` | WebhookDeliveryModel | `api/db/models.py` |
| `tools` | ToolModel | `api/db/models.py` |
| `knowledge_base_documents` | KnowledgeBaseDocumentModel | `api/db/models.py` |
| `workflow_recordings` | WorkflowRecordingModel | `api/db/models.py` |
| `knowledge_base_chunks` | KnowledgeBaseChunkModel | `api/db/models.py` |
| `billing_wallets` | BillingWalletModel | `api/db/models.py` |
| `billing_ledger_entries` | BillingLedgerEntryModel | `api/db/models.py` |
| `billing_orders` | BillingOrderModel | `api/db/models.py` |
| `billing_plans` | BillingPlanModel | `api/db/platform_models.py` |
| `organization_subscriptions` | OrganizationSubscriptionModel | `api/db/platform_models.py` |
| `subscription_events` | SubscriptionEventModel | `api/db/platform_models.py` |
| `usage_events` | UsageEventModel | `api/db/platform_models.py` |
| `support_tickets` | SupportTicketModel | `api/db/platform_models.py` |
| `support_ticket_notes` | SupportTicketNoteModel | `api/db/platform_models.py` |
| `pilot_organizations` | PilotOrganizationModel | `api/db/platform_models.py` |
| `pilot_items` | PilotItemModel | `api/db/platform_models.py` |
| `crm_member_verifications` | MemberVerificationModel | `api/db/verification_models.py` |
| `business_workspaces` | BusinessWorkspaceModel | `api/db/workspace_models.py` |
| `business_workspace_members` | BusinessWorkspaceMemberModel | `api/db/workspace_models.py` |
| `workspace_reconciliation` | WorkspaceReconciliationModel | `api/db/workspace_models.py` |

## Migrations (Alembic)

| Revision | Follows | Description | File |
|---|---|---|---|
| `00b0201ad918` | `"c52dc3cccfb0"` | backfill org model configuration v2 from legacy user rows | `api/alembic/versions/00b0201ad918_backfill_org_model_configuration_v2.py` |
| `02ffd7f23d1d` | `"d1dac4c93e61"` | add index in workflow run | `api/alembic/versions/02ffd7f23d1d_add_index_in_workflow_run.py` |
| `08bb6e7f1397` | `"0c1223cc266f"` | added campaign table | `api/alembic/versions/08bb6e7f1397_added_campaign_table.py` |
| `0a1b2c3d4e5f` | `"4c1f1e3e8ef2"` | add mcp in ToolCategory | `api/alembic/versions/0a1b2c3d4e5f_add_mcp_in_toolcategory.py` |
| `0c1223cc266f` | `"0fe708f2acb9"` | make json not nullable | `api/alembic/versions/0c1223cc266f_make_json_not_nullable.py` |
| `0c1bbc83fe9e` | `"9f5f2d35f6fb"` | fix unique constraint on workflow definition | `api/alembic/versions/0c1bbc83fe9e_fix_unique_constraint_on_workflow_.py` |
| `0fe708f2acb9` | `"1225ac786848"` | add call disposition codes | `api/alembic/versions/0fe708f2acb9_add_call_disposition_codes.py` |
| `1225ac786848` | `"1da1d650c0e4"` | add organization configurations | `api/alembic/versions/1225ac786848_add_organization_configurations.py` |
| `13ccd6e1f5ad` | `"4735a1f0cdb3"` | add workflow run mode | `api/alembic/versions/13ccd6e1f5ad_add_workflow_run_mode.py` |
| `181475b2a1a1` | `"dc33eef8dabe"` | add public_access_token | `api/alembic/versions/181475b2a1a1_add_public_access_token.py` |
| `19d2a4b6c8ef` | `"0a1b2c3d4e5f"` | rename integrations organisation_id to organization_id | `api/alembic/versions/19d2a4b6c8ef_rename_integrations_organisation_id.py` |
| `1a7d74d54e8f` | `"34c8537dfde5"` | add transfer_call tool category | `api/alembic/versions/1a7d74d54e8f_add_transfer_call_tool_category.py` |
| `1d441e79db94` | `"2d6e2f41caa2"` | Add user model | `api/alembic/versions/1d441e79db94_add_user_model.py` |
| `1da1d650c0e4` | `"ec010596a0b4"` | add total call duration to usage | `api/alembic/versions/1da1d650c0e4_add_total_call_duration_to_usage.py` |
| `20c780c2a218` | `"ac6da37c5034"` | add provider | `api/alembic/versions/20c780c2a218_add_provider.py` |
| `2159d4ac431a` | `"e0d1a9b9f6c4"` | added quota tables | `api/alembic/versions/2159d4ac431a_added_quota_tables.py` |
| `2d6e2f41caa2` | `"bee2a9fcc6a6"` | Add workflow run | `api/alembic/versions/2d6e2f41caa2_add_workflow_run.py` |
| `2dfee251117b` | `"2159d4ac431a"` | fix defaults | `api/alembic/versions/2dfee251117b_fix_defaults.py` |
| `2ed4baa89f15` | `"cdc80a4fd2dd"` | add annotations in workflow run model | `api/alembic/versions/2ed4baa89f15_add_annotations_in_workflow_run_model.py` |
| `2f638891cbb6` | `"19d2a4b6c8ef"` | add workflow_run_text_sessions | `api/alembic/versions/2f638891cbb6_add_workflow_run_text_sessions.py` |
| `34c8537dfde5` | `"02ffd7f23d1d"` | add processing state in queued runs | `api/alembic/versions/34c8537dfde5_add_processing_state_in_queued_runs.py` |
| `36b5dbf670e4` | `"c7c56dd36b21"` | add external credentials model | `api/alembic/versions/36b5dbf670e4_add_external_credentials_model.py` |
| `3717ae6146e2` | `"f952c9c1105a"` | add workflow configurations | `api/alembic/versions/3717ae6146e2_add_workflow_configurations.py` |
| `37d0a90fccba` | `"c425d3445750"` | Add API Keys model | `api/alembic/versions/37d0a90fccba_add_api_keys_model.py` |
| `384be6596b36` | `"6bd9f67ec994"` | make email case insensitive | `api/alembic/versions/384be6596b36_make_email_case_insensitive.py` |
| `3a0384c5ab2e` | `"1d441e79db94"` | add user configuration | `api/alembic/versions/3a0384c5ab2e_add_user_configuration.py` |
| `3a30110d7cd7` | `"93a1ddbb6ffd"` | Added livekit room | `api/alembic/versions/3a30110d7cd7_added_livekit_room.py` |
| `3a7b91c5d402` | `"6d7b40a9c2e1"` | Add saved-agent transfer tool category. | `api/alembic/versions/3a7b91c5d402_add_transfer_agent_tool.py` |
| `3cd3155084a2` | `"e7254d2c6c18"` | dedup recordings to org-scoped unique audio | `api/alembic/versions/3cd3155084a2_dedup_org_scoped_recordings.py` |
| `45fa7fec2993` | `"f6f19156bcb7"` | add selected organisation id field in user model | `api/alembic/versions/45fa7fec2993_add_selected_organisation_id_field_in_.py` |
| `4735a1f0cdb3` | `"08bb6e7f1397"` | add queued runs table | `api/alembic/versions/4735a1f0cdb3_add_queued_runs_table.py` |
| `477b47ce346b` | `"fec0fb9a8db7"` | add organisation_id in workflow | `api/alembic/versions/477b47ce346b_add_organisation_id_in_workflow.py` |
| `488eb58e4e6e` | `"ebc80cea7965"` | add cloudonix mode | `api/alembic/versions/488eb58e4e6e_add_cloudonix_mode.py` |
| `493ca2bb001f` | `"b79f19f68157"` | add end_call tool category | `api/alembic/versions/493ca2bb001f_add_end_call_tool_category.py` |
| `49a8fe6841e6` | `"a188ff90e76f"` | add_state_field_to_workflow_runs | `api/alembic/versions/49a8fe6841e6_add_state_field_to_workflow_runs.py` |
| `4c1f1e3e8ef2` | `"6499c608d0f6"` | drop_looptalk_tables | `api/alembic/versions/4c1f1e3e8ef2_drop_looptalk_tables.py` |
| `4d8e9b2a3c5f` | `(` | Drop workflow_run_mode Postgres enum, store mode as VARCHAR. | `api/alembic/versions/4d8e9b2a3c5f_drop_workflow_run_mode_enum.py` |
| `5253971e3f03` | `"0c1bbc83fe9e"` | add teplate context variables in workflow | `api/alembic/versions/5253971e3f03_add_teplate_context_variables_in_.py` |
| `58f17b468b3c` | `"a2b092ff7282"` | add workflow definition | `api/alembic/versions/58f17b468b3c_add_workflow_definition.py` |
| `594f16adf97c` | `"2dfee251117b"` | add timezone info on tables | `api/alembic/versions/594f16adf97c_add_timezone_info_on_tables.py` |
| `6499c608d0f6` | `"a2355fc6bdc1"` | add campaign logs column | `api/alembic/versions/6499c608d0f6_add_campaign_logs_column.py` |
| `67a5cf3e09d0` | `"3cd3155084a2"` | make recordings org-scoped instead of workflow-scoped | `api/alembic/versions/67a5cf3e09d0_unique_recording_id_per_org.py` |
| `693a865c011f` | `"477b47ce346b"` | add status in workflow | `api/alembic/versions/693a865c011f_add_status_in_workflow.py` |
| `6bd9f67ec994` | `"2f638891cbb6"` | add folders and workflow folder_id | `api/alembic/versions/6bd9f67ec994_add_folders_and_workflow_folder_id.py` |
| `6d2f94baf4b7` | `"1a7d74d54e8f"` | add ari mode | `api/alembic/versions/6d2f94baf4b7_add_ari_mode.py` |
| `6d7b40a9c2e1` | `"c4e21b7f80a9"` | Add campaign claim timestamp. | `api/alembic/versions/6d7b40a9c2e1_add_campaign_claim_timestamp.py` |
| `6fd8fac02883` | `"6d2f94baf4b7"` | add user email and password | `api/alembic/versions/6fd8fac02883_add_user_email_and_password.py` |
| `7e90cc8d025b` | `"9f25ff8f3cbd"` | add workflow template | `api/alembic/versions/7e90cc8d025b_add_workflow_template.py` |
| `7feef09d7cc6` | `"3717ae6146e2"` | add price_per_second_usd | `api/alembic/versions/7feef09d7cc6_add_price_per_second_usd.py` |
| `91cc6ba3e1c7` | `"efe356f488f9"` | add key to user_configurations | `api/alembic/versions/91cc6ba3e1c7_add_key_to_user_configurations.py` |
| `93a1ddbb6ffd` | `None` | Add workflow model | `api/alembic/versions/93a1ddbb6ffd_add_workflow_model.py` |
| `9641b4f306cd` | `"3a0384c5ab2e"` | add is_superuser to user model | `api/alembic/versions/9641b4f306cd_add_is_superuser_to_user_model.py` |
| `982ec8e434be` | `"d0060de90c18"` | add storage backend in workflow | `api/alembic/versions/982ec8e434be_add_storage_backend_in_workflow.py` |
| `9be6240baa00` | `"9641b4f306cd"` | add recording and transcript urls in workflow run | `api/alembic/versions/9be6240baa00_add_recording_and_transcript_urls_in_.py` |
| `9ef49df72862` | `"58f17b468b3c"` | add workflow id in workflow definition | `api/alembic/versions/9ef49df72862_add_workflow_id_in_workflow_definition.py` |
| `9f25ff8f3cbd` | `"d11fbd083a55"` | add actions | `api/alembic/versions/9f25ff8f3cbd_add_actions.py` |
| `9f5f2d35f6fb` | `"9ef49df72862"` | remove workflow definition id from workflow | `api/alembic/versions/9f5f2d35f6fb_remove_workflow_definition_id_from_.py` |
| `a188ff90e76f` | `"e02f387b7538"` | add vobiz mode for workflow | `api/alembic/versions/a188ff90e76f_add_vobiz_mode_for_workflow.py` |
| `a1b2c3d4e5f6` | `"67a5cf3e09d0"` | make tts columns nullable on workflow_recordings | `api/alembic/versions/a1b2c3d4e5f6_make_tts_columns_nullable.py` |
| `a2355fc6bdc1` | `"4d8e9b2a3c5f"` | add multi telephony config tables | `api/alembic/versions/a2355fc6bdc1_add_multi_telephony_config_tables.py` |
| `a29b05f31ddf` | `"9be6240baa00"` | add last validated at | `api/alembic/versions/a29b05f31ddf_add_last_validated_at.py` |
| `a2b092ff7282` | `"a29b05f31ddf"` | add usage info | `api/alembic/versions/a2b092ff7282_add_usage_info.py` |
| `a399b39479fe` | `"c71db647d354"` | add versioning in workflow definitions | `api/alembic/versions/a399b39479fe_add_versioning_in_workflow_definitions.py` |
| `a4d8e2f6b1c3` | `"f3c9a1d7e5b2"` | team roles: owner, admin, member | `api/alembic/versions/a4d8e2f6b1c3_team_roles.py` |
| `a57d25b75117` | `"982ec8e434be"` | add_vonage_and_rename_config | `api/alembic/versions/a57d25b75117_add_vonage_and_rename_config.py` |
| `a6e1f4b8d3c9` | `"f4c8d2e6b1a7"` | onboarding profile | `api/alembic/versions/a6e1f4b8d3c9_onboarding_profile.py` |
| `a75ae71af479` | `"13ccd6e1f5ad"` | add log in workflow run model | `api/alembic/versions/a75ae71af479_add_log_in_workflow_run_model.py` |
| `ac6da37c5034` | `"d666f3244648"` | add created by in integration | `api/alembic/versions/ac6da37c5034_add_created_by_in_integration.py` |
| `b3a1c7e94f12` | `"e54ddb048535"` | add telnyx mode | `api/alembic/versions/b3a1c7e94f12_add_telnyx_mode.py` |
| `b41f7c9d2e05` | `"00b0201ad918"` | migrate gemini-2.5-flash configurations to gemini-3.5-flash | `api/alembic/versions/b41f7c9d2e05_migrate_gemini_2_5_flash_to_3_5_flash.py` |
| `b5d7a2c9e4f1` | `"f3a9d1b7c2e4"` | rag hardening: upload screening state, keyword search column, tenant-integrity key | `api/alembic/versions/b5d7a2c9e4f1_rag_hardening.py` |
| `b5e9f3a7c2d4` | `"a4d8e2f6b1c3"` | granular team roles: developer, supervisor, viewer | `api/alembic/versions/b5e9f3a7c2d4_granular_team_roles.py` |
| `b79f19f68157` | `"488eb58e4e6e"` | add call_type column to workflow_runs | `api/alembic/versions/b79f19f68157_add_call_type_column_to_workflow_runs.py` |
| `b7d3e9f1c2a4` | `"a6e1f4b8d3c9"` | inbound call claims | `api/alembic/versions/b7d3e9f1c2a4_inbound_call_claims.py` |
| `b7e3c9a1d2f4` | `"91cc6ba3e1c7"` | add webhook_deliveries | `api/alembic/versions/b7e3c9a1d2f4_add_webhook_deliveries.py` |
| `b802bf464c5c` | `"3a7b91c5d402"` | billing wallet and byok only model config | `api/alembic/versions/b802bf464c5c_billing_wallet_and_byok_only_model_.py` |
| `bee2a9fcc6a6` | `"3a30110d7cd7"` | fix datetime to be in utc | `api/alembic/versions/bee2a9fcc6a6_fix_datetime_to_be_in_utc.py` |
| `c425d3445750` | `"7feef09d7cc6"` | add columns in usage table | `api/alembic/versions/c425d3445750_add_columns_in_usage_table.py` |
| `c4e1f2a9b7d3` | `"b802bf464c5c"` | rename brand-named usage token columns | `api/alembic/versions/c4e1f2a9b7d3_rename_brand_token_columns.py` |
| `c4e21b7f80a9` | `"f3a1c47b9e02"` | retire the provisional_vad turn start strategy | `api/alembic/versions/c4e21b7f80a9_retire_provisional_vad_turn_start.py` |
| `c52dc3cccfb0` | `"b7e3c9a1d2f4"` | add last_validated_at on org config | `api/alembic/versions/c52dc3cccfb0_add_last_validated_at_on_org_config.py` |
| `c6f1a8b3d9e5` | `"b5e9f3a7c2d4"` | session revocation, two-factor auth and the audit log | `api/alembic/versions/c6f1a8b3d9e5_sessions_mfa_audit.py` |
| `c71db647d354` | `"b3a1c7e94f12"` | add calculator in ToolCategory | `api/alembic/versions/c71db647d354_add_calculator_in_toolcategory.py` |
| `c7a1e4f93b26` | `"b41f7c9d2e05"` | add telephony configuration inactive flag | `api/alembic/versions/c7a1e4f93b26_add_telephony_configuration_inactive.py` |
| `c7c56dd36b21` | `"49a8fe6841e6"` | add agent trigger | `api/alembic/versions/c7c56dd36b21_add_agent_trigger.py` |
| `c7d4e1a9b3f6` | `"b5d7a2c9e4f1"` | business workspaces: several independent businesses inside one organization | `api/alembic/versions/c7d4e1a9b3f6_business_workspaces.py` |
| `c8e4f2a6b1d7` | `"b7d3e9f1c2a4"` | workflow archived_at | `api/alembic/versions/c8e4f2a6b1d7_workflow_archived_at.py` |
| `cdc80a4fd2dd` | `"7e90cc8d025b"` | add template description | `api/alembic/versions/cdc80a4fd2dd_add_template_description.py` |
| `cdcf9f65913b` | `"a1b2c3d4e5f6"` | add workflow_uuid | `api/alembic/versions/cdcf9f65913b_add_workflow_uuid.py` |
| `d0060de90c18` | `"37d0a90fccba"` | Fix Migrations | `api/alembic/versions/d0060de90c18_fix_migrations.py` |
| `d11fbd083a55` | `"20c780c2a218"` | add connection details | `api/alembic/versions/d11fbd083a55_add_connection_details.py` |
| `d1a7c3e9f5b2` | `"c8e4f2a6b1d7"` | external_operations: writes to outside systems, so a retry cannot repeat them | `api/alembic/versions/d1a7c3e9f5b2_external_operations.py` |
| `d1dac4c93e61` | `"181475b2a1a1"` | add partial index on call_id for workflow run | `api/alembic/versions/d1dac4c93e61_add_partial_index_on_call_id_for_.py` |
| `d4b83a1f6c27` | `"c7a1e4f93b26"` | promote outbound SIP trunks to rows and attach phone numbers to them | `api/alembic/versions/d4b83a1f6c27_add_telephony_trunks.py` |
| `d666f3244648` | `"45fa7fec2993"` | add integrations | `api/alembic/versions/d666f3244648_add_integrations.py` |
| `d688d0da1123` | `"a399b39479fe"` | backfill workflow definition versioning | `api/alembic/versions/d688d0da1123_backfill_workflow_definition_versioning.py` |
| `d7a3e5b1c9f2` | `"c4e1f2a9b7d3"` | email verification and organization invites | `api/alembic/versions/d7a3e5b1c9f2_email_verification_and_invites.py` |
| `d8a2c4e6f1b3` | `"c6f1a8b3d9e5"` | organization approval status | `api/alembic/versions/d8a2c4e6f1b3_organization_approval_status.py` |
| `d8e2f5b1c7a3` | `"c7d4e1a9b3f6"` | gym CRM: member profiles, freezes, membership history, payments, sessions | `api/alembic/versions/d8e2f5b1c7a3_gym_crm.py` |
| `dc33eef8dabe` | `"dcb0a27d98c6"` | add document tables | `api/alembic/versions/dc33eef8dabe_add_document_tables.py` |
| `dcb0a27d98c6` | `"493ca2bb001f"` | remove unique tool name constraint | `api/alembic/versions/dcb0a27d98c6_remove_unique_tool_name_constraint.py` |
| `e02f387b7538` | `"a57d25b75117"` | add embed token model | `api/alembic/versions/e02f387b7538_add_embed_token_model.py` |
| `e0d1a9b9f6c4` | `"2ed4baa89f15"` | add_looptalk_testing_tables_without_turns | `api/alembic/versions/e0d1a9b9f6c4_add_looptalk_testing_tables_without_.py` |
| `e3b7c9d1a5f2` | `"d8a2c4e6f1b3"` | organization account type | `api/alembic/versions/e3b7c9d1a5f2_organization_account_type.py` |
| `e54ddb048535` | `"6fd8fac02883"` | add recording table | `api/alembic/versions/e54ddb048535_add_recording_table.py` |
| `e5c2b8f4a1d9` | `"d1a7c3e9f5b2"` | business workspace: CRM, staff and shifts, template modules, knowledge collections, | `api/alembic/versions/e5c2b8f4a1d9_business_workspace_crm.py` |
| `e7254d2c6c18` | `"d688d0da1123"` | add retrieval mode in document | `api/alembic/versions/e7254d2c6c18_add_retrieval_mode_in_document.py` |
| `e8b4f6c2d0a1` | `"d7a3e5b1c9f2"` | do-not-call numbers | `api/alembic/versions/e8b4f6c2d0a1_do_not_call_numbers.py` |
| `e9a3c6d2b8f4` | `"d8e2f5b1c7a3"` | real estate CRM: buyer/seller profiles, properties, listings, enquiries, site visits, offers | `api/alembic/versions/e9a3c6d2b8f4_real_estate_crm.py` |
| `ebc80cea7965` | `"36b5dbf670e4"` | add tools model | `api/alembic/versions/ebc80cea7965_add_tools_model.py` |
| `ec010596a0b4` | `"594f16adf97c"` | change datatype of usage to float | `api/alembic/versions/ec010596a0b4_change_datatype_of_usage_to_float.py` |
| `efe356f488f9` | `"384be6596b36"` | add extra column in workflow runs | `api/alembic/versions/efe356f488f9_add_extra_column_in_workflow_runs.py` |
| `f1a7c3e9d2b4` | `"e9a3c6d2b8f4"` | member verification codes for the phone agent (hash only, bound to a call and a contact) | `api/alembic/versions/f1a7c3e9d2b4_member_verifications.py` |
| `f2e1d0c9b8a7` | `(` | add plivo mode | `api/alembic/versions/f2e1d0c9b8a7_add_plivo_mode.py` |
| `f3a1c47b9e02` | `"d4b83a1f6c27"` | migrate pre_call_fetch_enabled to pre_call_fetch_mode | `api/alembic/versions/f3a1c47b9e02_migrate_pre_call_fetch_enabled_to_mode.py` |
| `f3a9d1b7c2e4` | `"e5c2b8f4a1d9"` | saas platform: plans, subscriptions, usage events, support tickets, pilots | `api/alembic/versions/f3a9d1b7c2e4_saas_platform.py` |
| `f3c9a1d7e5b2` | `"e8b4f6c2d0a1"` | add calendar in ToolCategory | `api/alembic/versions/f3c9a1d7e5b2_add_calendar_tool_category.py` |
| `f4c8d2e6b1a7` | `"e3b7c9d1a5f2"` | platform settings | `api/alembic/versions/f4c8d2e6b1a7_platform_settings.py` |
| `f6f19156bcb7` | `"5253971e3f03"` | add organisation table | `api/alembic/versions/f6f19156bcb7_add_organisation_table.py` |
| `f952c9c1105a` | `"693a865c011f"` | add failed state to queued runs | `api/alembic/versions/f952c9c1105a_add_failed_state_to_queued_runs.py` |
| `fec0fb9a8db7` | `"fefdd1835b7d"` | add index | `api/alembic/versions/fec0fb9a8db7_add_index.py` |
| `fefdd1835b7d` | `"a75ae71af479"` | retry outbound calls for campaigns | `api/alembic/versions/fefdd1835b7d_retry_outbound_calls_for_campaigns.py` |

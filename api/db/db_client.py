from api.db.agent_trigger_client import AgentTriggerClient
from api.db.api_key_client import APIKeyClient
from api.db.billing_client import BillingClient
from api.db.billing_test_client import BillingTestClient
from api.db.verification_client import VerificationClient
from api.db.campaign_client import CampaignClient
from api.db.business_resources_client import BusinessResourcesClient
from api.db.crm_client import CrmClient
from api.db.crm_sync_client import CrmSyncClient
from api.db.do_not_call_client import DoNotCallClient
from api.db.embed_token_client import EmbedTokenClient
from api.db.external_operation_client import ExternalOperationClient
from api.db.estate_client import EstateClient
from api.db.folder_client import FolderClient
from api.db.gym_client import GymClient
from api.db.gym_ops_client import GymOpsClient
from api.db.inbound_call_claim_client import InboundCallClaimClient
from api.db.integration_client import IntegrationClient
from api.db.knowledge_base_client import KnowledgeBaseClient
from api.db.knowledge_collection_client import KnowledgeCollectionClient
from api.db.organization_client import OrganizationClient
from api.db.organization_configuration_client import OrganizationConfigurationClient
from api.db.organization_invite_client import OrganizationInviteClient
from api.db.organization_usage_client import OrganizationUsageClient
from api.db.platform_client import PlatformClient
from api.db.reports_client import ReportsClient
from api.db.security_client import SecurityClient
from api.db.telephony_configuration_client import TelephonyConfigurationClient
from api.db.telephony_phone_number_client import TelephonyPhoneNumberClient
from api.db.telephony_trunk_client import TelephonyTrunkClient
from api.db.tool_client import ToolClient
from api.db.user_client import UserClient
from api.db.webhook_credential_client import WebhookCredentialClient
from api.db.webhook_delivery_client import WebhookDeliveryClient
from api.db.workflow_client import WorkflowClient
from api.db.workflow_recording_client import WorkflowRecordingClient
from api.db.workflow_run_client import WorkflowRunClient
from api.db.workflow_run_text_session_client import WorkflowRunTextSessionClient
from api.db.workflow_template_client import WorkflowTemplateClient
from api.db.workspace_client import WorkspaceClient


class DBClient(
    WorkflowClient,
    WorkflowRunClient,
    WorkflowRunTextSessionClient,
    UserClient,
    OrganizationClient,
    OrganizationConfigurationClient,
    OrganizationInviteClient,
    OrganizationUsageClient,
    IntegrationClient,
    ExternalOperationClient,
    WorkflowTemplateClient,
    CampaignClient,
    ReportsClient,
    APIKeyClient,
    EmbedTokenClient,
    AgentTriggerClient,
    WebhookCredentialClient,
    WebhookDeliveryClient,
    ToolClient,
    KnowledgeBaseClient,
    WorkflowRecordingClient,
    TelephonyConfigurationClient,
    TelephonyPhoneNumberClient,
    TelephonyTrunkClient,
    FolderClient,
    BillingClient,
    DoNotCallClient,
    SecurityClient,
    InboundCallClaimClient,
    CrmClient,
    CrmSyncClient,
    KnowledgeCollectionClient,
    PlatformClient,
    WorkspaceClient,
    GymClient,
    GymOpsClient,
    EstateClient,
    BusinessResourcesClient,
    BillingTestClient,
    VerificationClient,
):
    """
    Unified database client that combines all specialized database operations.

    This client inherits from:
    - WorkflowClient: handles workflow and workflow definition operations
    - WorkflowRunClient: handles workflow run operations
    - UserClient: handles user and user configuration operations
    - OrganizationClient: handles organization operations
    - OrganizationConfigurationClient: handles organization configuration operations
    - OrganizationUsageClient: handles organization usage reporting aggregates
    - IntegrationClient: handles integration operations
    - WorkflowTemplateClient: handles workflow template operations
    - CampaignClient: handles campaign operations
    - ReportsClient: handles reports and analytics operations
    - APIKeyClient: handles API key operations
    - EmbedTokenClient: handles embed token and session operations
    - AgentTriggerClient: handles agent trigger operations for API-based call triggering
    - WebhookCredentialClient: handles webhook credential operations
    - WebhookDeliveryClient: handles durable outbound webhook delivery records
    - ToolClient: handles tool operations for reusable HTTP API tools
    - KnowledgeBaseClient: handles knowledge base document and vector search operations
    - FolderClient: handles folder operations for grouping workflows (agents)
    """

    pass

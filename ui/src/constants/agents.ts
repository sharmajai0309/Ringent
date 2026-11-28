/**
 * Days a deleted agent can be restored before it is removed for good. This is the backend's
 * default (DELETED_AGENT_RETENTION_DAYS); the dates shown in Settings come from the server,
 * so a different deployed value only makes this sentence in the delete dialog approximate.
 */
export const DELETED_AGENT_RETENTION_DAYS = 30;

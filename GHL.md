# HighLevel read-only connection check

Set GHL_API_TOKEN, GHL_LOCATION_ID and GHL_WORKFLOW_ID in the backend environment. Use a sub-account private integration scoped to contacts.readonly, workflows.readonly and emails/stats.readonly. Keep credentials out of Git, frontend bundles, logs and command arguments.

Run `python -m chives_api.ghl` from the project with its virtual environment active. The CLI exits successfully only if all three checks pass. Without a workflow ID it still checks workflow and contact access but reports incomplete statistics verification. The API exposes the same summary at authenticated GET `/api/v1/campaigns/Write_your_book_config/ghl/status`. No dashboard integration is included.

The checker lists workflows, requests one contact via the read-only search operation, and checks aggregate statistics for the configured workflow. It does not return contact data, send messages, enroll contacts, verify affiliate attribution or validate write permissions. A 401 or 403 requires checking the credential, sub-account and scopes. Check DNS or outbound HTTPS if the network fails. Never rotate a token just because a network check failed.

Workflow listing and contact search use version 2021-07-28. Campaign statistics use v3 with emails/stats.readonly. On a workflow-list 404 it tries the trailing-slash form once. If only statistics fails, verify that the email workflow campaign source ID matches the selected workflow ID before relying on any metrics.

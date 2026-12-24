"""Field decisions for normalized synthetic ServiceNow and inventory records."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class RedactionPolicy:  # pylint: disable=too-many-instance-attributes
    """Describe approved normalized field names and site-specific identifier rules."""

    # Each independently configurable field category corresponds to a different redaction decision.
    person_fields: frozenset[str] = frozenset(
        "assigned_to caller_id resolved_by opened_by closed_by promoted_by proposed_by reopened_by "
        "u_customer additional_assignee_list watch_list owner requested_by requested_for".split()
    )
    email_fields: frozenset[str] = frozenset({"owner_email_address", "email"})
    phone_fields: frozenset[str] = frozenset({"phone", "phone_number", "mobile", "telephone"})
    employee_fields: frozenset[str] = frozenset({"employee_id"})
    # Use complete, approved, self-identifying tokens suitable for matching in narrative text.
    employee_pattern: str | None = None
    account_fields: frozenset[str] = frozenset({"sys_created_by", "sys_updated_by"})
    account_placeholder: Literal["[NAME]", "[ID]"] | None = None
    # Normalized column names from the incident sample and the two ownership inventories.
    value_fields: frozenset[str] = frozenset(
        "number short_description priority severity impact urgency incident_state major_incident_state "
        "assignment_group business_service u_service u_supporting_service cmdb_ci_business_app cmdb_ci "
        "u_environment opened_at sys_updated_on sla_due u_sla_status u_breach_time business_impact "
        "u_external_customer_impact company location category subcategory contact_type description overview "
        "parent_incident parent child_incidents u_related_tasks escalation u_incident_escalated reassignment_count "
        "skills business_duration business_stc calendar_stc calendar_duration activity_due due_date expected_start "
        "work_start work_end made_sla cause close_notes u_solution problem_id u_problem_candidate "
        "u_problem_candidate_reviewed lessons_learned knowledge work_notes comments timeline resolved_at closed_at "
        "u_closure_code u_resolution_validated follow_up u_post_mortem rfc u_triggered_bychange caused_by "
        "u_ing_azdo_pl_release u_incident_phase u_phase_display promoted_on proposed_on u_regulatory_reporting "
        "sys_created_on reopened_time reopen_count task_effective_number u_ing_correlation_id_bug correlation_display "
        "correlation_id u_vendor_reference_id u_supplier_reference active approval approval_history contract "
        "delivery_plan delivery_task sys_domain sys_domain_path u_glits_assignment_group group_list "
        "u_vanilla_correlation_id u_major notify u_notify_by order origin_id origin_table route_reason u_security "
        "state u_state_display sys_tags sys_class_name time_worked trigger_rule universal_request sys_mod_count "
        "upon_approval upon_reject user_input u_visible_to_business_user service_offering u_estimated_delivery_date "
        "close_code u_ing_status_bug u_abandoned title machine_name tenant business_group team_squad ip_address "
        "number_of_cpus memory(gb) number_of_disks total_disk_space current_availability_zone "
        "preferred_availability_zone sub_availability_zone disaster_recovery_capable failover_mode_active "
        "operational_state created operating_system os_type catalog_item pattern_type pn_uuid pn_name".split()
    )
    empty_only_fields: frozenset[str] = frozenset({"u_sensitive_data_encrypted", "u_sensitive_information_encrypted"})

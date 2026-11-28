
from django.shortcuts import render, get_object_or_404, redirect
from django.utils import timezone
from django.http import JsonResponse, HttpResponseForbidden
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.db import IntegrityError, transaction
from django.urls import reverse
from urllib.parse import urlencode
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q, OuterRef, Subquery, FloatField, CharField, DateTimeField, Prefetch, Max, Count, F
from datetime import timedelta

from agents.models import (
    Agent,
    AgentDowntime,
    HardwareConfiguration,
    Organization,
    Domain,
    OrganizationalUnit,
    HardwareChangeHistory,
    InstalledSoftware,
    SoftwareHistory,
)
from alerts.models import Alert
from monitoring.models import (
    HardwareMetric,
    LogicalDriveMetric,
    DiskIOMetric,
    ProcessMetric,
)
from network.models import NetworkMetric
from windows_events.models import WindowsEvent
from windows_events.serializers import redact_sensitive_event_text


# =====================================================
# COMMON HELPERS
# =====================================================

def format_duration(seconds):
    if seconds is None:
        return "N/A"

    seconds = int(seconds)
    days, remainder = divmod(seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, seconds = divmod(remainder, 60)

    parts = []

    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if seconds or not parts:
        parts.append(f"{seconds}s")

    return " ".join(parts)


def staff_required(request):
    return request.user.is_authenticated and request.user.is_staff


def get_safe_dashboard_redirect(request):
    params = {}

    for key in ("organization", "domain", "ou", "inactive"):
        value = request.POST.get(key)
        if value:
            params[key] = value

    url = reverse("dashboard-home")

    if params:
        url += "?" + urlencode(params)

    return redirect(url)


def hierarchy_redirect():
    return redirect("dashboard-home")


def hierarchy_permission_denied():
    return HttpResponseForbidden("Staff access required.")


def build_ou_tree(domain):
    """
    Build unlimited nested OU hierarchy.
    Every OU receives:
      - children_tree
      - tree_agents
      - agent_count
    """

    all_ous = list(
        domain.organizational_units
        .select_related("parent")
        .order_by("name")
    )

    agents_by_ou = {}
    domain_agents = Agent.objects.filter(
        organizational_unit__domain=domain,
        is_inactive=False,
    ).order_by("hostname")
    for agent in domain_agents:
        agents_by_ou.setdefault(agent.organizational_unit_id, []).append(agent)

    node_map = {}

    for ou in all_ous:
        ou.children_tree = []
        ou.tree_agents = agents_by_ou.get(ou.id, [])
        ou.agent_count = len(ou.tree_agents)

        node_map[ou.id] = ou

    roots = []

    for ou in all_ous:
        if ou.parent_id and ou.parent_id in node_map:
            node_map[ou.parent_id].children_tree.append(ou)
        else:
            roots.append(ou)

    return roots


def get_ou_descendant_ids(ou):
    """
    Return the selected OU and all descendant OU IDs.
    """

    result = {ou.id}
    pending = [ou.id]

    while pending:
        current_id = pending.pop()

        children = OrganizationalUnit.objects.filter(
            parent_id=current_id
        ).values_list("id", flat=True)

        for child_id in children:
            if child_id not in result:
                result.add(child_id)
                pending.append(child_id)

    return result


# =====================================================
# DASHBOARD HOME
# Organization -> Domain -> Nested OU -> Agents
# =====================================================

@login_required
def dashboard_home(request):

    requested_status = request.GET.get("status", "")
    show_inactive = request.GET.get("inactive") == "1" or requested_status == "inactive"
    inactive_queryset = Agent.objects.filter(
        Q(is_inactive=True) | ~Q(management_status="active")
    )

    if show_inactive or requested_status == "inactive":
        agents = Agent.objects.all()
        agents = agents.filter(Q(is_inactive=True) | ~Q(management_status="active"))
    else:
        agents = Agent.objects.filter(is_inactive=False, management_status="active")

    selected_organization = None
    selected_domain = None
    selected_ou = None

    organization_id = request.GET.get("organization")
    domain_id = request.GET.get("domain")
    ou_id = request.GET.get("ou")

    if organization_id:
        selected_organization = get_object_or_404(
            Organization,
            id=organization_id
        )
        agents = agents.filter(
            organizational_unit__domain__organization=selected_organization
        )

    if domain_id:
        selected_domain = get_object_or_404(
            Domain,
            id=domain_id
        )
        agents = agents.filter(
            organizational_unit__domain=selected_domain
        )

    if ou_id:
        selected_ou = get_object_or_404(
            OrganizationalUnit,
            id=ou_id
        )

        # Include Agents assigned directly to this OU
        # and all its descendant OUs.
        descendant_ids = get_ou_descendant_ids(selected_ou)

        agents = agents.filter(
            organizational_unit_id__in=descendant_ids
        )

    search = request.GET.get("q", "").strip()
    if search:
        agents = agents.filter(
            Q(hostname__icontains=search)
            | Q(username__icontains=search)
            | Q(os_version__icontains=search)
            | Q(ip_address__icontains=search)
            | Q(mac_address__icontains=search)
            | Q(agent_id__icontains=search)
            | Q(organizational_unit__domain__organization__name__icontains=search)
            | Q(organizational_unit__domain__name__icontains=search)
            | Q(organizational_unit__name__icontains=search)
        )

    status_filter = request.GET.get("status", "")
    if status_filter in {"online", "offline"}:
        agents = agents.filter(
            status=status_filter, is_inactive=False, management_status="active"
        )
    elif status_filter == "inactive":
        pass
    else:
        status_filter = ""

    windows_filter = request.GET.get("windows", "")
    if windows_filter == "win10":
        agents = agents.filter(Q(os_version__icontains="Windows-10") | Q(os_version__icontains="Windows 10"))
    elif windows_filter == "win11":
        agents = agents.filter(Q(os_version__icontains="Windows-11") | Q(os_version__icontains="Windows 11"))
    elif windows_filter == "other":
        agents = agents.exclude(
            Q(os_version__icontains="Windows-10") | Q(os_version__icontains="Windows 10")
            | Q(os_version__icontains="Windows-11") | Q(os_version__icontains="Windows 11")
        )
    else:
        windows_filter = ""

    sort = request.GET.get("sort", "last_seen")
    sort_options = {
        "last_seen": "-last_seen",
        "hostname": "hostname",
        "status": "status",
        "username": "username",
        "domain": "organizational_unit__domain__organization__name",
        "ip": "latest_local_ip",
        "cpu": "latest_cpu_usage",
        "ram": "latest_ram_percent",
        "disk": "latest_drive_usage",
        "latency": "latest_latency",
        "alerts": "unresolved_alert_count",
    }
    default_direction = "asc" if sort in {"hostname", "username", "domain", "ip"} else "desc"
    sort_direction = request.GET.get("direction", default_direction)
    if sort_direction not in {"asc", "desc"}:
        sort_direction = "desc"
    if sort not in sort_options:
        sort = "last_seen"

    active_queryset = Agent.objects.filter(is_inactive=False, management_status="active")
    total_agents = active_queryset.count()
    online_agents = active_queryset.filter(status="online").count()
    offline_agents = total_agents - online_agents
    inactive_agent_count = inactive_queryset.count()
    active_alerts = Alert.objects.filter(is_resolved=False).count()

    latest_hardware = HardwareMetric.objects.filter(
        agent_id=OuterRef("pk")
    ).order_by("-recorded_at")
    latest_network = NetworkMetric.objects.filter(
        agent_id=OuterRef("pk")
    ).order_by("-recorded_at")
    latest_drive_for_letter = LogicalDriveMetric.objects.filter(
        agent_id=OuterRef("agent_id"),
        drive_letter=OuterRef("drive_letter"),
    ).order_by("-recorded_at")
    latest_drive = LogicalDriveMetric.objects.filter(
        agent_id=OuterRef("pk")
    ).annotate(
        latest_drive_id=Subquery(latest_drive_for_letter.values("pk")[:1])
    ).filter(pk=F("latest_drive_id")).order_by("-usage_percent", "-recorded_at")
    alert_counts = Alert.objects.filter(
        agent_id=OuterRef("pk"), is_resolved=False
    ).order_by().values("agent_id").annotate(total=Count("pk")).values("total")
    agents = agents.select_related(
        "organizational_unit__domain__organization"
    ).annotate(
        latest_metric_at=Subquery(latest_hardware.values("recorded_at")[:1], output_field=DateTimeField()),
        latest_cpu_usage=Subquery(latest_hardware.values("cpu_usage")[:1], output_field=FloatField()),
        latest_ram_percent=Subquery(latest_hardware.values("ram_percent")[:1], output_field=FloatField()),
        latest_disk_percent=Subquery(latest_hardware.values("disk_percent")[:1], output_field=FloatField()),
        latest_local_ip=Subquery(latest_network.values("local_ip")[:1], output_field=CharField(max_length=39)),
        latest_mac_address=Subquery(latest_network.values("mac_address")[:1], output_field=CharField(max_length=50)),
        latest_latency=Subquery(latest_network.values("server_latency")[:1], output_field=FloatField()),
        latest_network_at=Subquery(latest_network.values("recorded_at")[:1], output_field=DateTimeField()),
        latest_drive_usage=Subquery(latest_drive.values("usage_percent")[:1], output_field=FloatField()),
        latest_drive_letter=Subquery(latest_drive.values("drive_letter")[:1], output_field=CharField(max_length=10)),
        latest_drive_at=Subquery(latest_drive.values("recorded_at")[:1], output_field=DateTimeField()),
        unresolved_alert_count=Subquery(alert_counts, output_field=FloatField()),
    ).prefetch_related(
        Prefetch(
            "downtime_records",
            queryset=AgentDowntime.objects.filter(is_resolved=False).order_by("-offline_since"),
            to_attr="open_downtime_records",
        ),
        Prefetch(
            "downtime_records",
            queryset=AgentDowntime.objects.filter(is_resolved=True).order_by("-online_again_at"),
            to_attr="resolved_downtime_records",
        ),
    )

    ordering = sort_options[sort]
    if sort == "alerts":
        ordering = ("-" if sort_direction == "desc" else "") + "unresolved_alert_count"
    else:
        ordering = ordering.lstrip("-")
        if sort_direction == "desc":
            ordering = "-" + ordering
    agent_page = Paginator(agents.order_by(ordering, "hostname"), 50).get_page(
        request.GET.get("page")
    )
    latest_agents = list(agent_page.object_list)
    page_query = request.GET.copy()
    page_query.pop("page", None)
    page_base = page_query.urlencode()
    page_joiner = "&" if page_base else ""
    agent_page.previous_url = (
        f"?{page_base}{page_joiner}page={agent_page.previous_page_number()}"
        if agent_page.has_previous() else ""
    )
    agent_page.next_url = (
        f"?{page_base}{page_joiner}page={agent_page.next_page_number()}"
        if agent_page.has_next() else ""
    )

    preserved_filters = request.GET.copy()
    for key in ("page", "sort", "direction"):
        preserved_filters.pop(key, None)
    header_defs = {
        "hostname": ("hostname", "Hostname"), "username": ("username", "User"),
        "domain": ("domain", "Domain"), "ip": ("ip", "IP"),
        "cpu": ("cpu", "CPU"), "ram": ("ram", "RAM"), "disk": ("disk", "Disk"),
        "latency": ("latency", "Latency"), "alerts": ("alerts", "Alerts"),
    }
    table_headers = {}
    for name, (sort_key, label) in header_defs.items():
        query = preserved_filters.copy()
        next_direction = "asc" if sort == sort_key and sort_direction == "desc" else "desc"
        query["sort"] = sort_key
        query["direction"] = next_direction
        table_headers[name] = {
            "url": "?" + query.urlencode() + "#all-endpoints",
            "icon": ("↓" if sort == sort_key and sort_direction == "desc" else "↑") if sort == sort_key else "↕",
        }
    preserved_filters.pop("sort", None)
    preserved_filters.pop("direction", None)
    search_filters = request.GET.copy()
    search_filters.pop("page", None)
    search_filters.pop("q", None)

    current_time = timezone.now()

    for agent in latest_agents:

        normalized_os = (agent.os_version or "").casefold()
        if "windows-10" in normalized_os or "windows 10" in normalized_os:
            agent.windows_display = "Windows 10"
        elif "windows-11" in normalized_os or "windows 11" in normalized_os:
            agent.windows_display = "Windows 11"
        else:
            agent.windows_display = "Unknown"

        agent.latest_metric = bool(
            agent.latest_metric_at
            and (current_time - agent.latest_metric_at).total_seconds() <= 30
        )
        agent.latest_network_metric = bool(agent.latest_network_at)
        agent.latest_metrics_stale = bool(
            agent.latest_metric_at
            and (current_time - agent.latest_metric_at).total_seconds() > 30
        )
        agent.latest_drive_stale = bool(
            agent.latest_drive_at
            and (current_time - agent.latest_drive_at).total_seconds() > 180
        )
        if agent.unresolved_alert_count is None:
            agent.unresolved_alert_count = 0
        current_downtime = agent.open_downtime_records[0] if agent.open_downtime_records else None

        if current_downtime:
            duration = (
                current_time - current_downtime.offline_since
            ).total_seconds()

            agent.current_downtime_display = format_duration(duration)
        else:
            agent.current_downtime_display = "—"

        last_downtime = agent.resolved_downtime_records[0] if agent.resolved_downtime_records else None

        if last_downtime:
            agent.last_downtime_display = (
                f"{timezone.localtime(last_downtime.online_again_at).strftime('%d %b %Y %H:%M')}"
                if last_downtime.online_again_at else "—"
            )
        else:
            agent.last_downtime_display = "—"

    # Build unlimited nested OU hierarchy
    organizations = Organization.objects.prefetch_related(
        "domains"
    ).order_by("name")

    assigned_agent_counts = Agent.objects.filter(is_inactive=False).values(
        "organizational_unit__domain__organization_id",
        "organizational_unit__domain_id",
    ).annotate(total=Count("id"))
    organization_counts = {}
    domain_counts = {}
    for row in assigned_agent_counts:
        organization_id = row["organizational_unit__domain__organization_id"]
        domain_id = row["organizational_unit__domain_id"]
        if organization_id:
            organization_counts[organization_id] = (
                organization_counts.get(organization_id, 0) + row["total"]
            )
        if domain_id:
            domain_counts[domain_id] = row["total"]

    for organization in organizations:

        organization.agent_count = organization_counts.get(organization.id, 0)

        for domain in organization.domains.all():

            domain.agent_count = domain_counts.get(domain.id, 0)

            domain.ou_tree = build_ou_tree(domain)
            domain.all_ous = list(
            OrganizationalUnit.objects.filter(domain=domain).order_by("name")
        )

    selected_agent = latest_agents[0] if latest_agents else None

    chart_labels = []
    cpu_data = []
    ram_data = []
    disk_data = []

    if selected_agent:
        metrics = list(
            selected_agent.hardware_metrics.order_by(
                "-recorded_at"
            )[:20]
        )
        metrics.reverse()

        for metric in metrics:
            chart_labels.append(
                metric.recorded_at.strftime("%H:%M:%S")
            )
            cpu_data.append(metric.cpu_usage)
            ram_data.append(metric.ram_percent)
            disk_data.append(metric.disk_percent)

    context = {
        "total_agents": total_agents,
        "online_agents": online_agents,
        "offline_agents": offline_agents,
        "inactive_agents": inactive_agent_count,
        "active_alerts": active_alerts,
        "latest_agents": latest_agents,
        "agent_page": agent_page,
        "search": search,
        "status_filter": status_filter,
        "sort": sort,
        "direction": sort_direction,
        "windows_filter": windows_filter,
        "table_headers": table_headers,
        "preserved_filters": preserved_filters,
        "search_filters": search_filters,

        "organizations": organizations,
        "selected_organization": selected_organization,
        "selected_domain": selected_domain,
        "selected_ou": selected_ou,

        "selected_agent": selected_agent,
        "show_inactive": show_inactive,

        "chart_labels": chart_labels,
        "cpu_data": cpu_data,
        "ram_data": ram_data,
        "disk_data": disk_data,

        "chart_labels_json": chart_labels,
        "cpu_data_json": cpu_data,
        "ram_data_json": ram_data,
        "disk_data_json": disk_data,
    }

    return render(request, "dashboard/home.html", context)


# =====================================================
# ORGANIZATION CRUD
# =====================================================

@login_required
@require_POST
def create_organization(request):

    if not staff_required(request):
        return hierarchy_permission_denied()

    name = request.POST.get("name", "").strip()
    description = request.POST.get("description", "").strip()

    if not name:
        messages.error(request, "Organization name is required.")
        return hierarchy_redirect()

    if Organization.objects.filter(name__iexact=name).exists():
        messages.error(request, "Organization already exists.")
        return hierarchy_redirect()

    try:
        Organization.objects.create(
            name=name,
            description=description
        )
        messages.success(request, f"Organization '{name}' created.")
    except IntegrityError:
        messages.error(request, "Could not create organization.")

    return hierarchy_redirect()


@login_required
@require_POST
def update_organization(request, organization_id):

    if not staff_required(request):
        return hierarchy_permission_denied()

    organization = get_object_or_404(Organization, id=organization_id)

    name = request.POST.get("name", organization.name).strip()
    description = request.POST.get(
        "description", organization.description
    ).strip()

    if not name:
        messages.error(request, "Organization name is required.")
        return hierarchy_redirect()

    if Organization.objects.filter(
        name__iexact=name
    ).exclude(id=organization.id).exists():
        messages.error(request, "Organization name already exists.")
        return hierarchy_redirect()

    organization.name = name
    organization.description = description
    organization.save(update_fields=["name", "description", "updated_at"])

    messages.success(request, "Organization updated.")
    return hierarchy_redirect()


@login_required
@require_POST
def delete_organization(request, organization_id):

    if not staff_required(request):
        return hierarchy_permission_denied()

    organization = get_object_or_404(Organization, id=organization_id)

    if organization.domains.exists():
        messages.error(
            request,
            "Cannot delete this Organization while it contains Domains."
        )
        return hierarchy_redirect()

    organization.delete()
    messages.success(request, "Organization deleted.")
    return hierarchy_redirect()


# =====================================================
# DOMAIN CRUD
# =====================================================

@login_required
@require_POST
def create_domain(request):

    if not staff_required(request):
        return hierarchy_permission_denied()

    organization_id = request.POST.get("organization")
    name = request.POST.get("name", "").strip()
    description = request.POST.get("description", "").strip()

    organization = get_object_or_404(
        Organization,
        id=organization_id
    )

    if not name:
        messages.error(request, "Domain name is required.")
        return hierarchy_redirect()

    if Domain.objects.filter(
        organization=organization,
        name__iexact=name
    ).exists():
        messages.error(request, "This Domain already exists.")
        return hierarchy_redirect()

    try:
        Domain.objects.create(
            organization=organization,
            name=name,
            description=description
        )
        messages.success(request, f"Domain '{name}' created.")
    except IntegrityError:
        messages.error(request, "Could not create Domain.")

    return hierarchy_redirect()


@login_required
@require_POST
def update_domain(request, domain_id):

    if not staff_required(request):
        return hierarchy_permission_denied()

    domain = get_object_or_404(Domain, id=domain_id)

    name = request.POST.get("name", domain.name).strip()
    description = request.POST.get(
        "description", domain.description
    ).strip()

    if not name:
        messages.error(request, "Domain name is required.")
        return hierarchy_redirect()

    if Domain.objects.filter(
        organization=domain.organization,
        name__iexact=name
    ).exclude(id=domain.id).exists():
        messages.error(request, "Domain name already exists.")
        return hierarchy_redirect()

    domain.name = name
    domain.description = description
    domain.save(update_fields=["name", "description", "updated_at"])

    messages.success(request, "Domain updated.")
    return hierarchy_redirect()


@login_required
@require_POST
def delete_domain(request, domain_id):

    if not staff_required(request):
        return hierarchy_permission_denied()

    domain = get_object_or_404(Domain, id=domain_id)

    if domain.organizational_units.exists():
        messages.error(
            request,
            "Cannot delete Domain while it contains Organizational Units."
        )
        return hierarchy_redirect()

    domain.delete()
    messages.success(request, "Domain deleted.")
    return hierarchy_redirect()


# =====================================================
# ORGANIZATIONAL UNIT CRUD
# =====================================================

@login_required
@require_POST
def create_ou(request):

    if not staff_required(request):
        return hierarchy_permission_denied()

    domain_id = request.POST.get("domain")
    parent_id = request.POST.get("parent", "").strip()

    name = request.POST.get("name", "").strip()
    description = request.POST.get("description", "").strip()

    domain = get_object_or_404(
        Domain,
        id=domain_id,
        is_active=True,
        organization__is_active=True
    )

    parent = None

    if parent_id:
        parent = get_object_or_404(
            OrganizationalUnit,
            id=parent_id,
            domain=domain
        )

    if not name:
        messages.error(request, "OU name is required.")
        return hierarchy_redirect()

    if OrganizationalUnit.objects.filter(
        domain=domain,
        name__iexact=name
    ).exists():
        messages.error(
            request,
            "This OU name already exists in the Domain."
        )
        return hierarchy_redirect()

    try:
        OrganizationalUnit.objects.create(
            domain=domain,
            parent=parent,
            name=name,
            description=description
        )

        messages.success(
            request,
            f"OU '{name}' created successfully."
        )

    except (IntegrityError, ValidationError) as error:
        messages.error(request, f"Could not create OU: {error}")

    return hierarchy_redirect()


@login_required
@require_POST
def update_ou(request, ou_id):

    if not staff_required(request):
        return hierarchy_permission_denied()

    ou = get_object_or_404(OrganizationalUnit, id=ou_id)

    name = request.POST.get("name", ou.name).strip()
    description = request.POST.get(
        "description", ou.description
    ).strip()

    if not name:
        messages.error(request, "OU name is required.")
        return hierarchy_redirect()

    if OrganizationalUnit.objects.filter(
        domain=ou.domain,
        name__iexact=name
    ).exclude(id=ou.id).exists():
        messages.error(request, "OU name already exists in this Domain.")
        return hierarchy_redirect()

    parent_id = request.POST.get("parent", "").strip()

    if parent_id:
        parent = get_object_or_404(
            OrganizationalUnit,
            id=parent_id,
            domain=ou.domain
        )

        if parent.id in get_ou_descendant_ids(ou):
            messages.error(
                request,
                "An OU cannot be moved inside itself or its descendants."
            )
            return hierarchy_redirect()

        ou.parent = parent

    elif "parent" in request.POST:
        ou.parent = None

    ou.name = name
    ou.description = description

    try:
        ou.save()
        messages.success(request, "Organizational Unit updated.")
    except Exception as error:
        messages.error(request, f"Could not update OU: {error}")

    return hierarchy_redirect()


@login_required
@require_POST
def delete_ou(request, ou_id):

    if not staff_required(request):
        return hierarchy_permission_denied()

    ou = get_object_or_404(OrganizationalUnit, id=ou_id)

    if ou.agents.exists():
        messages.error(
            request,
            "Cannot delete this OU while Agents are assigned to it. "
            "Move or remove the Agents first."
        )
        return hierarchy_redirect()

    if ou.children.exists():
        messages.error(
            request,
            "Cannot delete this OU while it contains Child OUs. "
            "Move or delete its children first."
        )
        return hierarchy_redirect()

    ou.delete()
    messages.success(request, "Organizational Unit deleted.")
    return hierarchy_redirect()


# =====================================================
# HIERARCHY SETTINGS
# =====================================================

@login_required
@require_POST
def organization_settings(request, organization_id):

    if not staff_required(request):
        return hierarchy_permission_denied()

    organization = get_object_or_404(Organization, id=organization_id)

    organization.description = request.POST.get(
        "description", organization.description
    ).strip()

    organization.is_active = request.POST.get("is_active") == "1"

    organization.save(
        update_fields=["description", "is_active", "updated_at"]
    )

    messages.success(request, "Organization settings saved.")
    return hierarchy_redirect()


@login_required
@require_POST
def domain_settings(request, domain_id):

    if not staff_required(request):
        return hierarchy_permission_denied()

    domain = get_object_or_404(Domain, id=domain_id)

    domain.description = request.POST.get(
        "description", domain.description
    ).strip()

    domain.is_active = request.POST.get("is_active") == "1"

    domain.save(
        update_fields=["description", "is_active", "updated_at"]
    )

    messages.success(request, "Domain settings saved.")
    return hierarchy_redirect()


@login_required
@require_POST
def ou_settings(request, ou_id):

    if not staff_required(request):
        return hierarchy_permission_denied()

    ou = get_object_or_404(OrganizationalUnit, id=ou_id)

    ou.description = request.POST.get(
        "description", ou.description
    ).strip()

    ou.is_active = request.POST.get("is_active") == "1"

    ou.save(
        update_fields=["description", "is_active", "updated_at"]
    )

    messages.success(request, "OU settings saved.")
    return hierarchy_redirect()


# =====================================================
# AGENT ASSIGN / MOVE TO OU
# =====================================================

@login_required
@require_POST
def assign_agent_to_ou(request, agent_id):

    if not staff_required(request):
        return hierarchy_permission_denied()

    agent = get_object_or_404(Agent, agent_id=agent_id)

    ou_id = request.POST.get("organizational_unit", "").strip()

    if not ou_id:
        messages.error(request, "Please select an Organizational Unit.")
        return get_safe_dashboard_redirect(request)

    organizational_unit = get_object_or_404(
        OrganizationalUnit,
        id=ou_id,
        is_active=True,
        domain__is_active=True,
        domain__organization__is_active=True,
    )

    old_ou = agent.organizational_unit

    agent.organizational_unit = organizational_unit
    agent.save(update_fields=["organizational_unit"])

    if old_ou:
        messages.success(
            request,
            f"{agent.hostname} moved from {old_ou.name} "
            f"to {organizational_unit.name}."
        )
    else:
        messages.success(
            request,
            f"{agent.hostname} assigned to {organizational_unit.name}."
        )

    return get_safe_dashboard_redirect(request)


@login_required
@require_POST
def remove_agent_from_ou(request, agent_id):

    if not staff_required(request):
        return hierarchy_permission_denied()

    agent = get_object_or_404(Agent, agent_id=agent_id)

    if agent.organizational_unit is None:
        messages.warning(
            request,
            f"{agent.hostname} is not assigned to any OU."
        )
        return get_safe_dashboard_redirect(request)

    old_ou_name = agent.organizational_unit.name

    agent.organizational_unit = None
    agent.save(update_fields=["organizational_unit"])

    messages.success(
        request,
        f"{agent.hostname} removed from {old_ou_name}. "
        "Agent and monitoring history are preserved."
    )

    return get_safe_dashboard_redirect(request)


@login_required
@require_POST
def bulk_agent_action(request):
    if not staff_required(request):
        return hierarchy_permission_denied()

    agent_ids = list(dict.fromkeys(request.POST.getlist("agent_ids")))
    action = request.POST.get("action", "").strip()
    if not agent_ids:
        messages.error(request, "Select at least one Agent first.")
        return get_safe_dashboard_redirect(request)

    agents = Agent.objects.filter(agent_id__in=agent_ids)
    selected_count = agents.count()
    if selected_count != len(agent_ids):
        messages.error(request, "Some selected Agents could not be found; no changes were made.")
        return get_safe_dashboard_redirect(request)

    if action == "assign":
        ou_id = request.POST.get("organizational_unit", "").strip()
        organizational_unit = get_object_or_404(
            OrganizationalUnit,
            id=ou_id,
            is_active=True,
            domain__is_active=True,
            domain__organization__is_active=True,
        )
        agents.update(organizational_unit=organizational_unit)
        messages.success(request, f"{selected_count} Agent(s) assigned to {organizational_unit}.")
    elif action == "unassign":
        agents.update(organizational_unit=None)
        messages.success(request, f"{selected_count} Agent(s) removed from their OU.")
    elif action == "delete":
        agents.delete()
        messages.success(request, f"{selected_count} Agent(s) and their collected records deleted.")
    else:
        messages.error(request, "Choose a valid bulk action.")

    return get_safe_dashboard_redirect(request)


# =====================================================
# ENDPOINT DETAILS
# =====================================================

@login_required
def endpoint_details(request, agent_id):
    if not staff_required(request):
        return hierarchy_permission_denied()

    agent = get_object_or_404(
        Agent.objects.select_related(
            "organizational_unit__domain__organization"
        ),
        agent_id=agent_id,
    )
    hardware = (
        HardwareConfiguration.objects.filter(agent=agent)
        .prefetch_related("ram_modules", "physical_disks", "gpus", "network_adapters")
        .first()
    )

    latest_metric = HardwareMetric.objects.filter(agent=agent).order_by("-recorded_at").first()
    latest_network_metric = NetworkMetric.objects.filter(agent=agent).order_by("-recorded_at").first()
    drive_latest_times = LogicalDriveMetric.objects.filter(agent=agent).values(
        "drive_letter"
    ).annotate(latest_at=Max("recorded_at"))
    latest_drive_filter = Q()
    for row in drive_latest_times:
        latest_drive_filter |= Q(
            drive_letter=row["drive_letter"], recorded_at=row["latest_at"]
        )
    latest_drive_metrics = list(
        LogicalDriveMetric.objects.filter(agent=agent).filter(latest_drive_filter).order_by("drive_letter")
    ) if drive_latest_times else []
    disk_latest_times = DiskIOMetric.objects.filter(agent=agent).values(
        "disk_name"
    ).annotate(latest_at=Max("recorded_at"))
    latest_disk_filter = Q()
    for row in disk_latest_times:
        latest_disk_filter |= Q(
            disk_name=row["disk_name"], recorded_at=row["latest_at"]
        )
    latest_disk_io_metrics = list(
        DiskIOMetric.objects.filter(agent=agent).filter(latest_disk_filter).order_by("disk_name")
    ) if disk_latest_times else []
    newest_process_sample = ProcessMetric.objects.filter(agent=agent).order_by("-recorded_at").values_list("recorded_at", flat=True).first()
    latest_processes = list(
        ProcessMetric.objects.filter(
            agent=agent,
            recorded_at__gte=newest_process_sample - timedelta(seconds=2),
        ).order_by("-cpu_percent", "-memory_percent")[:20]
    ) if newest_process_sample else []

    range_key = request.GET.get("range", "24h")
    range_hours = {"24h": 24, "7d": 24 * 7, "30d": 24 * 30, "all": None}
    if range_key not in range_hours:
        range_key = "24h"
    range_start = (
        timezone.now() - timedelta(hours=range_hours[range_key])
        if range_hours[range_key] else None
    )

    def paginate(queryset, page_size, parameter):
        page_obj = Paginator(queryset, page_size).get_page(request.GET.get(parameter))
        query = request.GET.copy()
        query.pop(parameter, None)
        base = query.urlencode()
        joiner = "&" if base else ""
        page_obj.previous_url = f"?{base}{joiner}{parameter}={page_obj.previous_page_number()}" if page_obj.has_previous() else ""
        page_obj.next_url = f"?{base}{joiner}{parameter}={page_obj.next_page_number()}" if page_obj.has_next() else ""
        return page_obj

    software_search = request.GET.get("software_q", "").strip()
    software_scope = request.GET.get("software_status", "installed")
    software = InstalledSoftware.objects.filter(agent=agent)
    if software_scope == "installed":
        software = software.filter(is_installed=True)
    elif software_scope == "removed":
        software = software.filter(is_installed=False)
    else:
        software_scope = "all"
    if software_search:
        software = software.filter(
            Q(name__icontains=software_search)
            | Q(publisher__icontains=software_search)
            | Q(version__icontains=software_search)
        )

    metrics = HardwareMetric.objects.filter(agent=agent)
    drive_metrics = LogicalDriveMetric.objects.filter(agent=agent)
    disk_io_metrics = DiskIOMetric.objects.filter(agent=agent)
    process_metrics = ProcessMetric.objects.filter(agent=agent)
    network_metrics = NetworkMetric.objects.filter(agent=agent)
    events = WindowsEvent.objects.filter(agent=agent)
    if range_start:
        metrics = metrics.filter(recorded_at__gte=range_start)
        drive_metrics = drive_metrics.filter(recorded_at__gte=range_start)
        disk_io_metrics = disk_io_metrics.filter(recorded_at__gte=range_start)
        process_metrics = process_metrics.filter(recorded_at__gte=range_start)
        network_metrics = network_metrics.filter(recorded_at__gte=range_start)
        events = events.filter(event_timestamp__gte=range_start)

    event_search = request.GET.get("event_q", "").strip()
    event_channel = request.GET.get("channel", "").strip()
    event_severity = request.GET.get("severity", "").strip()
    if event_search:
        events = events.filter(
            Q(summary__icontains=event_search)
            | Q(message__icontains=event_search)
            | Q(event_id__icontains=event_search)
            | Q(provider__icontains=event_search)
        )
    if event_channel:
        events = events.filter(channel__iexact=event_channel)
    if event_severity:
        events = events.filter(normalized_severity=event_severity)

    current_time = timezone.now()
    metric_is_stale = bool(
        latest_metric and (current_time - latest_metric.recorded_at).total_seconds() > 30
    )
    network_metric_is_stale = bool(
        latest_network_metric and (current_time - latest_network_metric.recorded_at).total_seconds() > 30
    )
    latest_drive_is_stale = any(
        (current_time - item.recorded_at).total_seconds() > 180
        for item in latest_drive_metrics
    )
    latest_disk_io_is_stale = any(
        (current_time - item.recorded_at).total_seconds() > 30
        for item in latest_disk_io_metrics
    )
    latest_process_is_stale = bool(
        latest_processes
        and (current_time - latest_processes[0].recorded_at).total_seconds() > 30
    )

    event_page = paginate(events.order_by("-event_timestamp", "-id"), 25, "event_page")
    for event in event_page:
        event.safe_message = redact_sensitive_event_text(event.message, event.event_data)

    context = {
        "agent": agent,
        "hardware": hardware,
        "latest_metric": latest_metric,
        "latest_network_metric": latest_network_metric,
        "metric_is_stale": metric_is_stale,
        "network_metric_is_stale": network_metric_is_stale,
        "latest_drive_is_stale": latest_drive_is_stale,
        "latest_disk_io_is_stale": latest_disk_io_is_stale,
        "latest_process_is_stale": latest_process_is_stale,
        "latest_drive_metrics": latest_drive_metrics,
        "latest_disk_io_metrics": latest_disk_io_metrics,
        "latest_processes": latest_processes,
        "metrics_range": range_key,
        "hardware_metrics": paginate(metrics.order_by("-recorded_at"), 25, "metric_page"),
        "drive_metrics": paginate(drive_metrics.order_by("-recorded_at"), 25, "drive_page"),
        "disk_io_metrics": paginate(disk_io_metrics.order_by("-recorded_at"), 25, "io_page"),
        "process_metrics": paginate(process_metrics.order_by("-recorded_at"), 25, "process_page"),
        "network_metrics": paginate(network_metrics.order_by("-recorded_at"), 25, "network_page"),
        "software_page": paginate(software.select_related("agent").order_by("name"), 25, "software_page"),
        "software_history": paginate(
            SoftwareHistory.objects.filter(agent=agent).order_by("-detected_at"), 25, "software_history_page"
        ),
        "software_search": software_search,
        "software_status": software_scope,
        "hardware_history": paginate(
            HardwareChangeHistory.objects.filter(agent=agent).order_by("-detected_at"), 25, "hardware_history_page"
        ),
        "events": event_page,
        "event_search": event_search,
        "event_channel": event_channel,
        "event_severity": event_severity,
        "event_channels": WindowsEvent.objects.filter(agent=agent).order_by().values_list("channel", flat=True).distinct(),
    }

    return render(request, "dashboard/endpoint_details.html", context)


# =====================================================
# ENDPOINT LIVE DATA API
# =====================================================

@login_required
def endpoint_live_data(request, agent_id):

    if not staff_required(request):
        return hierarchy_permission_denied()

    agent = get_object_or_404(Agent, agent_id=agent_id)

    latest_metric = (
        agent.hardware_metrics
        .order_by("-recorded_at")
        .first()
    )

    latest_network_metric = (
        agent.network_metrics
        .order_by("-recorded_at")
        .first()
    )

    data = {
        "cpu_usage": None,
        "ram_percent": None,
        "disk_percent": None,
        "disk_total": None,
        "disk_free": None,
        "uptime": None,
        "network_latency": None,
        "last_updated": None,
        "network_recorded_at": None,
        "metrics_stale": False,
        "network_stale": False,
    }

    if latest_metric:
        data.update({
            "cpu_usage": latest_metric.cpu_usage,
            "ram_percent": latest_metric.ram_percent,
            "disk_percent": latest_metric.disk_percent,
            "disk_total": latest_metric.disk_total,
            "disk_free": latest_metric.disk_free,
            "uptime": latest_metric.uptime,
            "last_updated": timezone.localtime(latest_metric.recorded_at).strftime(
                "%Y-%m-%d %H:%M:%S %Z"
            ),
            "metrics_stale": (timezone.now() - latest_metric.recorded_at).total_seconds() > 30,
        })

    if latest_network_metric:
        data["network_latency"] = latest_network_metric.server_latency
        data["network_recorded_at"] = timezone.localtime(
            latest_network_metric.recorded_at
        ).strftime("%Y-%m-%d %H:%M:%S %Z")
        data["network_stale"] = (timezone.now() - latest_network_metric.recorded_at).total_seconds() > 30

    return JsonResponse(data)


@login_required
def endpoints_live_data(request):
    """Return one batched latest-metric response for the current table page."""
    if not staff_required(request):
        return hierarchy_permission_denied()
    ids = [value for value in request.GET.get("ids", "").split(",") if value][:50]
    active = Agent.objects.filter(is_inactive=False, management_status="active")
    counts = {
        "total": active.count(),
        "online": active.filter(status="online").count(),
    }
    counts["offline"] = counts["total"] - counts["online"]
    counts["inactive"] = Agent.objects.filter(
        Q(is_inactive=True) | ~Q(management_status="active")
    ).count()
    hardware = HardwareMetric.objects.filter(agent_id=OuterRef("pk")).order_by("-recorded_at")
    network = NetworkMetric.objects.filter(agent_id=OuterRef("pk")).order_by("-recorded_at")
    drives = LogicalDriveMetric.objects.filter(agent_id=OuterRef("agent_id"), drive_letter=OuterRef("drive_letter")).order_by("-recorded_at")
    latest_drive = LogicalDriveMetric.objects.filter(agent_id=OuterRef("pk")).annotate(
        latest_drive_id=Subquery(drives.values("pk")[:1])
    ).filter(pk=F("latest_drive_id")).order_by("-usage_percent", "-recorded_at")
    rows = Agent.objects.filter(agent_id__in=ids).annotate(
        cpu=Subquery(hardware.values("cpu_usage")[:1], output_field=FloatField()),
        ram=Subquery(hardware.values("ram_percent")[:1], output_field=FloatField()),
        metric_at=Subquery(hardware.values("recorded_at")[:1], output_field=DateTimeField()),
        latency=Subquery(network.values("server_latency")[:1], output_field=FloatField()),
        network_at=Subquery(network.values("recorded_at")[:1], output_field=DateTimeField()),
        disk=Subquery(latest_drive.values("usage_percent")[:1], output_field=FloatField()),
        drive=Subquery(latest_drive.values("drive_letter")[:1], output_field=CharField(max_length=10)),
        drive_at=Subquery(latest_drive.values("recorded_at")[:1], output_field=DateTimeField()),
    )
    now = timezone.now()
    results = {}
    for row in rows:
        results[str(row.agent_id)] = {
            "cpu": row.cpu if row.metric_at and (now-row.metric_at).total_seconds() <= 30 else None,
            "ram": row.ram if row.metric_at and (now-row.metric_at).total_seconds() <= 30 else None,
            "metric_at": timezone.localtime(row.metric_at).isoformat() if row.metric_at else None,
            "metric_stale": bool(row.metric_at and (now-row.metric_at).total_seconds() > 30),
            "disk": row.disk if row.drive_at and (now-row.drive_at).total_seconds() <= 180 else None,
            "drive": row.drive,
            "drive_at": timezone.localtime(row.drive_at).isoformat() if row.drive_at else None,
            "disk_stale": bool(row.drive_at and (now-row.drive_at).total_seconds() > 180),
            "latency": row.latency,
            "network_at": timezone.localtime(row.network_at).isoformat() if row.network_at else None,
            "network_stale": bool(row.network_at and (now-row.network_at).total_seconds() > 30),
        }
    return JsonResponse({"counts": counts, "metrics": results})

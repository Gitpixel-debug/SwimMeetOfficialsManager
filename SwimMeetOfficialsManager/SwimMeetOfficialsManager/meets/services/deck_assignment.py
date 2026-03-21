from collections import defaultdict
import json
from datetime import datetime
from django.db import transaction
from django.db.models import Sum
from ..models import Session, SessionAssignment, DeckAssignment, User, RosterEntry, RosterCertification

# Base required role counts per pool (for a standard session)
BASE_ROLE_COUNTS = {
    'Starter': 1,
    'Deck Referee': 1,
    'Chief Judge': 1,
    'Stroke & Turn': 2,
    'Admin Official': 1,
}

# Primary cert-to-role mapping (for the assignment algorithm)
CERT_ROLE_MAP = {
    'SR-C': 'Starter', 'SR-A': 'Starter',
    'DR-C': 'Deck Referee', 'DR-A': 'Deck Referee',
    'CJ-C': 'Chief Judge', 'CJ-A': 'Chief Judge',
    'ST-C': 'Stroke & Turn', 'ST-A': 'Stroke & Turn',
    'AO-C': 'Admin Official', 'AO-A': 'Admin Official',
}

# All roles each cert code qualifies for (superset; used for display / search)
CERT_QUALIFIED_ROLES = {
    'SR-C': ['Starter'],
    'SR-A': ['Starter'],
    'DR-C': ['Deck Referee'],
    'DR-A': ['Deck Referee'],
    'CJ-C': ['Chief Judge'],
    'CJ-A': ['Chief Judge'],
    # ST officials can also run as Runner (LCM only) and Relay Start Checker (relay sessions)
    'ST-C': ['Stroke & Turn', 'Runner', 'Relay Start Checker'],
    'ST-A': ['Stroke & Turn', 'Runner', 'Relay Start Checker'],
    'AO-C': ['Admin Official'],
    'AO-A': ['Admin Official'],
}


def get_session_role_counts(session):
    """Return role counts for this session, adding LCM / relay-specific roles."""
    counts = dict(BASE_ROLE_COUNTS)
    if getattr(getattr(session, 'meet', None), 'course_type', 'LCM') == 'LCM':
        counts['Runner'] = 1
    if getattr(session, 'has_relays', True):
        counts['Relay Start Checker'] = 1
    return counts


def get_qualified_roles(user, session=None):
    """Return role names this user qualifies for, filtered by session context."""
    codes = _official_cert_codes(user)
    is_lcm = getattr(getattr(session, 'meet', None), 'course_type', 'LCM') == 'LCM' if session else True
    has_relays = getattr(session, 'has_relays', True) if session else True
    roles = []
    for code in codes:
        for role in CERT_QUALIFIED_ROLES.get(code, []):
            if role == 'Runner' and not is_lcm:
                continue
            if role == 'Relay Start Checker' and not has_relays:
                continue
            if role not in roles:
                roles.append(role)
    return roles


def _parse_cert_date(val):
    """Parse a certification expiry date string (dd/mm/yyyy) into a date object."""
    if not val:
        return None
    for fmt in ('%d/%m/%Y', '%m/%d/%Y', '%Y-%m-%d'):
        try:
            return datetime.strptime(val.strip(), fmt).date()
        except (ValueError, AttributeError):
            continue
    return None


def _official_cert_codes(user):
    # return set of certification codes (e.g. 'SR-C', 'AO-A') from the roster
    codes = set()
    
    roster = RosterEntry.objects.filter(member_id__iexact=user.username).first()
    if not roster:
        return codes
    
    for cert in roster.certifications.all():
        nm = (cert.name or '').upper().strip()
        if not nm or nm not in CERT_ROLE_MAP:
            continue
        codes.add(nm)
    
    return codes


def generate_deck_assignments(session):
    """
    Generate assignments for a session, one set per pool.
    Returns dict: {official_id: {'role': role, 'pool': pool_num, 'break_schedule': [...]} }
    """
    num_pools = getattr(session, 'num_pools', 1)
    role_counts = get_session_role_counts(session)
    is_lcm = getattr(getattr(session, 'meet', None), 'course_type', 'LCM') == 'LCM'
    has_relays = getattr(session, 'has_relays', True)

    checked = SessionAssignment.objects.filter(session=session, checked_in=True).select_related('official')
    officials = [sa.official for sa in checked]

    def build_eligibility_pools(candidates):
        cp = defaultdict(list)
        ap = defaultdict(list)
        for o in candidates:
            codes = _official_cert_codes(o)
            for code in codes:
                role = CERT_ROLE_MAP.get(code)
                if role:
                    if code.endswith('-C'):
                        cp[role].append(o)
                    elif code.endswith('-A'):
                        ap[role].append(o)
            # ST officials also qualify for Runner / Relay Start Checker
            if 'ST-C' in codes:
                if is_lcm:
                    cp['Runner'].append(o)
                if has_relays:
                    cp['Relay Start Checker'].append(o)
            elif 'ST-A' in codes:
                if is_lcm:
                    ap['Runner'].append(o)
                if has_relays:
                    ap['Relay Start Checker'].append(o)
        # deduplicate per role
        for r in list(cp.keys()):
            seen = set()
            cp[r] = [o for o in cp[r] if o.id not in seen and not seen.add(o.id)]
        for r in list(ap.keys()):
            seen = set()
            ap[r] = [o for o in ap[r] if o.id not in seen and not seen.add(o.id)]
        return cp, ap

    def sort_by_hours(lst):
        return sorted(lst, key=lambda u: float(getattr(u, 'total_volunteer_hours', 0) or 0))

    assignments = {}
    assigned_officials = set()  # globally assigned across all pools

    for pool in range(1, num_pools + 1):
        pool_candidates = [o for o in officials if o.id not in assigned_officials]
        certified_pool, apprentice_pool = build_eligibility_pools(pool_candidates)
        for r in certified_pool:
            certified_pool[r] = sort_by_hours(certified_pool[r])
        for r in apprentice_pool:
            apprentice_pool[r] = sort_by_hours(apprentice_pool[r])

        pool_assigned = set()

        for role, count in role_counts.items():
            need = count
            assigned_this_role = []
            certs = [o for o in certified_pool.get(role, []) if o.id not in pool_assigned]
            while need > 0 and certs:
                o = certs.pop(0)
                assignments[o.id] = {'role': role, 'pool': pool, 'break_schedule': []}
                assigned_officials.add(o.id)
                pool_assigned.add(o.id)
                assigned_this_role.append(o)
                need -= 1

            if need > 0:
                apps = [o for o in apprentice_pool.get(role, []) if o.id not in pool_assigned]
                if assigned_this_role or (count > 1 and any(
                    v.get('role') == role and v.get('pool') == pool for v in assignments.values()
                )):
                    while need > 0 and apps:
                        o = apps.pop(0)
                        assignments[o.id] = {'role': role, 'pool': pool, 'break_schedule': []}
                        assigned_officials.add(o.id)
                        pool_assigned.add(o.id)
                        need -= 1

        # fill unassigned candidates into any unfilled roles for this pool
        remaining = sort_by_hours([o for o in pool_candidates if o.id not in pool_assigned])
        for role, count in role_counts.items():
            current = sum(1 for v in assignments.values() if v['role'] == role and v.get('pool') == pool)
            need = count - current
            while need > 0 and remaining:
                o = remaining.pop(0)
                if o.id in pool_assigned:
                    continue
                assignments[o.id] = {'role': role, 'pool': pool, 'break_schedule': []}
                assigned_officials.add(o.id)
                pool_assigned.add(o.id)
                need -= 1

    for idx, (oid, info) in enumerate(assignments.items()):
        info['break_schedule'] = [idx % 2]

    return assignments


@transaction.atomic
def finalize_and_save_assignments(session, assignments):
    """
    Persist assignments (replace existing DeckAssignment rows for this session)
    `assignments` is a dict {official_id: {'role': ..., 'break_schedule': [...]}}
    Also update session assignment hours proportionally.
    """
    # clear previous
    DeckAssignment.objects.filter(session=session).delete()

    # create new
    for oid, info in assignments.items():
        try:
            user = User.objects.get(pk=oid)
        except User.DoesNotExist:
            continue
        DeckAssignment.objects.create(
            session=session,
            official=user,
            role=info.get('role') or '',
            pool_number=int(info.get('pool', 1) or 1),
            break_schedule=json.dumps(info.get('break_schedule', []))
        )

    # update hours: estimate session hours
    st = datetime.combine(session.date, session.start_time)
    et = datetime.combine(session.date, session.end_time)
    duration_hours = max((et - st).total_seconds() / 3600.0, 0)

    # per-official workload = duration_hours (can be adjusted by role multipliers if desired)
    role_multiplier = 1.0

    for da in DeckAssignment.objects.filter(session=session).select_related('official'):
        # find or create sessionassignment linking official to session
        sa, created = SessionAssignment.objects.get_or_create(session=session, official=da.official, defaults={'hours_worked': 0})
        # assign hours if not already set or overwrite to match role
        sa.hours_worked = round(duration_hours * role_multiplier, 2)
        sa.save()

        # update user's total_volunteer_hours (recompute from assignments to avoid double-count)
    # recompute totals for involved users
    user_ids = DeckAssignment.objects.filter(session=session).values_list('official_id', flat=True).distinct()
    for uid in user_ids:
        total = SessionAssignment.objects.filter(official_id=uid).aggregate(models_sum=Sum('hours_worked'))['models_sum'] or 0
        u = User.objects.get(pk=uid)
        u.total_volunteer_hours = total
        u.save()
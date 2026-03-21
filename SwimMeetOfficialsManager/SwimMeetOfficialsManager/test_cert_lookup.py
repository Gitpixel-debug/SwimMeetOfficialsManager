import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'SwimMeetOfficialsManager.settings')
django.setup()

from meets.models import RosterEntry, RosterCertification, User

# Find any entry with 'jonbolat' in it
entries = RosterEntry.objects.filter(first_name__icontains='jon')
print(f"Entries found with 'jon': {entries.count()}")
for e in entries:
    print(f"\n  ID: {e.member_id}, Name: {e.first_name} {e.last_name}")
    certs = e.certifications.all()
    print(f"  Certs: {[c.name for c in certs]}")

entries = RosterEntry.objects.filter(member_id__icontains='jonbolat')
print(f"\n\nEntries found with 'jonbolat' member_id: {entries.count()}")

# Check if user exists
users = User.objects.filter(username__icontains='jon')
print(f"\n\nUsers with 'jon': {users.count()}")
for u in users:
    print(f"  {u.username}")
    ro = RosterEntry.objects.filter(member_id__iexact=u.username).first()
    if ro:
        certs = ro.certifications.all()
        print(f"    Certs: {[c.name for c in certs]}")
    else:
        print(f"    No roster entry")

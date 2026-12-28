from django.db import migrations

FORWARD = """
CREATE OR REPLACE FUNCTION moderation_audit_readonly() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'denetim kaydi degistirilemez';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER moderation_audit_no_change
    BEFORE UPDATE OR DELETE ON moderation_audit
    FOR EACH ROW EXECUTE FUNCTION moderation_audit_readonly();
"""
BACKWARD = """
DROP TRIGGER IF EXISTS moderation_audit_no_change ON moderation_audit;
DROP FUNCTION IF EXISTS moderation_audit_readonly();
"""


class Migration(migrations.Migration):
    dependencies = [("moderation", "0001_initial")]
    operations = [migrations.RunSQL(FORWARD, BACKWARD)]

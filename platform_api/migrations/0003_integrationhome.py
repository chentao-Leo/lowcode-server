import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("platform_api", "0002_librarycomponent_librarycomponentversion_and_more")]

    operations = [
        migrations.CreateModel(
            name="IntegrationHome",
            fields=[
                ("integration", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, primary_key=True, serialize=False, to="platform_api.integration")),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("screen", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="platform_api.screen")),
            ],
        ),
    ]

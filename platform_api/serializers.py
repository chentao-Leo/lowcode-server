"""输入白名单防止客户端覆盖归属、发布状态或服务端时间。"""
from rest_framework import serializers

from .authentication import READ, SCOPES
from .schema import PROTOCOL_VERSION


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = set(data) - set(self.fields)
            if unknown:
                raise serializers.ValidationError({key: "不支持的字段" for key in sorted(unknown)})
        return super().to_internal_value(data)


class TokenInput(StrictSerializer):
    externalUserId = serializers.RegexField(r"^[^\x00-\x1f\x7f]+$", max_length=128)
    scopes = serializers.ListField(child=serializers.ChoiceField(choices=SCOPES), default=lambda: [READ],
                                   allow_empty=False, max_length=4)


class ScreenInput(StrictSerializer):
    name = serializers.CharField(max_length=120)
    description = serializers.CharField(max_length=1000, allow_blank=True, default="")
    schemaVersion = serializers.ChoiceField(choices=[PROTOCOL_VERSION], default=PROTOCOL_VERSION)
    tree = serializers.JSONField()


class HomeInput(StrictSerializer):
    screenId = serializers.UUIDField()


class ScreenMetadataInput(StrictSerializer):
    name = serializers.CharField(max_length=120, required=False)
    description = serializers.CharField(max_length=1000, allow_blank=True, required=False)
    expectedRevision = serializers.IntegerField(min_value=1)


class DraftInput(StrictSerializer):
    tree = serializers.JSONField()
    schemaVersion = serializers.ChoiceField(choices=[PROTOCOL_VERSION], default=PROTOCOL_VERSION)
    expectedRevision = serializers.IntegerField(min_value=1)


class VersionInput(StrictSerializer):
    expectedRevision = serializers.IntegerField(min_value=1)
    note = serializers.CharField(max_length=500, allow_blank=True, default="")


class RestoreInput(StrictSerializer):
    expectedRevision = serializers.IntegerField(min_value=1)


class ReleaseInput(StrictSerializer):
    versionId = serializers.UUIDField()
    rendererVersion = serializers.RegexField(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$", max_length=120)
    access = serializers.ChoiceField(choices=["private", "public"], default="private")


class MemberInput(StrictSerializer):
    externalUserId = serializers.RegexField(r"^[^\x00-\x1f\x7f]+$", max_length=128)
    role = serializers.ChoiceField(choices=["viewer", "editor", "publisher"])


class MembersInput(StrictSerializer):
    expectedRevision = serializers.IntegerField(min_value=1)
    members = MemberInput(many=True, max_length=200)


class ArchiveInput(StrictSerializer):
    archive = serializers.JSONField()

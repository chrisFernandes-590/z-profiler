from contextlib import closing
from typing import TypedDict

from botocore.exceptions import ClientError


class PresignedPost(TypedDict):
    url: str
    fields: dict[str, str]


class S3ObjectStorage:
    def __init__(self, s3, bucket_name: str):
        self.s3 = s3
        self.bucket_name = bucket_name

    def put_bytes(self, key: str, data: bytes, *, content_type: str) -> None:
        self.s3.put_object(
            Bucket=self.bucket_name, Key=key, Body=data, ContentType=content_type
        )

    def get_bytes(self, key: str, *, max_bytes: int) -> bytes:
        response = self.s3.get_object(Bucket=self.bucket_name, Key=key)
        with closing(response["Body"]) as body:
            data = body.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError("Stored object exceeds size limit")
        return data

    def delete_bytes(self, key: str) -> None:
        try:
            self.s3.delete_object(Bucket=self.bucket_name, Key=key)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") != "NoSuchKey":
                raise

    def presign_upload(
        self,
        key: str,
        *,
        content_type: str,
        max_bytes: int,
        expires_in: int = 300,
    ) -> PresignedPost:
        """Sign a browser form upload for a server-selected object key."""
        return self.s3.generate_presigned_post(
            Bucket=self.bucket_name,
            Key=key,
            Fields={"Content-Type": content_type},
            Conditions=[
                {"Content-Type": content_type},
                ["content-length-range", 1, max_bytes],
            ],
            ExpiresIn=expires_in,
        )

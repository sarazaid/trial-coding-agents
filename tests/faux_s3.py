"""Faux client S3 en mémoire, pour les tests : sans réseau, même surface que le client boto3 dont
`voilaclip/objets.py` se sert (upload_file, download_file, head_object, get_object avec plage, list_objects_v2
paginé, delete_object(s), copy, generate_presigned_url).

    faux = FauxS3()
    storage.installer_client(faux, "faux-bucket")
    faux.panne = True            # toute requête lève une erreur réseau (stockage injoignable)
    faux.refus = "InvalidAccessKeyId"   # toute requête est refusée (clé fausse) avec ce code
    faux.sans_bucket = True      # bucket mal nommé : 404 sans corps sur une lecture d'objet, NoSuchBucket ailleurs
    faux.objets["comptes/…"]     # {"corps": bytes, "meta": {...}, "type": "...", "cache": "..."}
"""
from __future__ import annotations

import time
from datetime import UTC, datetime
from urllib.parse import parse_qs, quote, urlsplit

from botocore.exceptions import ClientError, EndpointConnectionError

HOTE = "https://faux-bucket.stockage.test"


class FauxS3:
    def __init__(self, page: int = 1000):
        self.objets: dict[str, dict] = {}
        self.panne = False
        self.refus = ""
        self.sans_bucket = False
        self.page = page            # taille des pages de list_objects_v2 (petite : pagination éprouvée)
        self.appels: list[str] = []
        self.envois_en_parties = 0
        self.envois_inacheves: list[dict] = []      # {"Key", "UploadId", "Initiated"} (processus tué)

    # ------------------------------------------------------------ outils

    def _appel(self, nom: str) -> None:
        self.appels.append(nom)
        if self.panne:
            raise EndpointConnectionError(endpoint_url=HOTE)
        if self.refus:
            raise ClientError({"Error": {"Code": self.refus, "Message": "refus"},
                               "ResponseMetadata": {"HTTPStatusCode": 403}}, nom)
        if self.sans_bucket:
            if nom == "head_object":
                raise self._absent("HeadObject")
            raise ClientError({"Error": {"Code": "NoSuchBucket", "Message": "absent"},
                               "ResponseMetadata": {"HTTPStatusCode": 404}}, nom)

    @staticmethod
    def _absent(operation: str) -> ClientError:
        return ClientError({"Error": {"Code": "404", "Message": "Not Found"},
                            "ResponseMetadata": {"HTTPStatusCode": 404}}, operation)

    def cles(self, prefixe: str = "") -> list[str]:
        return sorted(k for k in self.objets if k.startswith(prefixe))

    # ------------------------------------------------------------ surface boto3

    def upload_file(self, Filename, Bucket, Key, ExtraArgs=None, Config=None, Callback=None):
        self._appel("upload_file")
        with open(Filename, "rb") as fh:
            corps = fh.read()
        seuil = getattr(Config, "multipart_threshold", None)
        if seuil and len(corps) >= seuil:
            self.envois_en_parties += 1
        extra = ExtraArgs or {}
        self.objets[Key] = {"corps": corps, "meta": dict(extra.get("Metadata") or {}),
                            "type": extra.get("ContentType", "application/octet-stream"),
                            "cache": extra.get("CacheControl", ""), "le": datetime.now(UTC)}

    def download_file(self, Bucket, Key, Filename, Config=None, ExtraArgs=None, Callback=None):
        self._appel("download_file")
        if Key not in self.objets:
            raise self._absent("HeadObject")
        with open(Filename, "wb") as fh:
            fh.write(self.objets[Key]["corps"])

    def head_object(self, Bucket, Key):
        self._appel("head_object")
        obj = self.objets.get(Key)
        if obj is None:
            raise self._absent("HeadObject")
        return {"ContentLength": len(obj["corps"]), "Metadata": dict(obj["meta"]), "LastModified": obj["le"],
                "ContentType": obj["type"], "ETag": f'"{hash(obj["corps"]) & 0xffffffff:x}"'}

    def get_object(self, Bucket, Key, Range=None):
        self._appel("get_object")
        obj = self.objets.get(Key)
        if obj is None:
            raise ClientError({"Error": {"Code": "NoSuchKey"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
                              "GetObject")
        corps = obj["corps"]
        if Range:
            debut, fin = Range.removeprefix("bytes=").split("-")
            corps = corps[int(debut):int(fin) + 1]

        class Corps:
            def read(self_inner):
                return corps
        return {"Body": Corps(), "ContentLength": len(corps)}

    def list_objects_v2(self, Bucket, Prefix="", MaxKeys=1000, ContinuationToken=None):
        self._appel("list_objects_v2")
        cles = self.cles(Prefix)
        debut = int(ContinuationToken or 0)
        taille = min(MaxKeys, self.page)
        morceau = cles[debut:debut + taille]
        suite = debut + taille < len(cles)
        r = {"Contents": [{"Key": k, "Size": len(self.objets[k]["corps"])} for k in morceau], "IsTruncated": suite,
             "KeyCount": len(morceau)}
        if suite:
            r["NextContinuationToken"] = str(debut + taille)
        return r

    def list_multipart_uploads(self, Bucket, Prefix="", KeyMarker=None, UploadIdMarker=None):
        self._appel("list_multipart_uploads")
        envois = sorted((e for e in self.envois_inacheves if e["Key"].startswith(Prefix)),
                        key=lambda e: (e["Key"], e["UploadId"]))
        if KeyMarker:       # comme le vrai stockage : la suite après (clé, envoi) du marqueur
            envois = [e for e in envois if (e["Key"], e["UploadId"]) > (KeyMarker, UploadIdMarker or "")]
        morceau = envois[:self.page]
        suite = len(envois) > self.page
        r = {"Uploads": [dict(e) for e in morceau], "IsTruncated": suite}
        if suite:
            r["NextKeyMarker"], r["NextUploadIdMarker"] = morceau[-1]["Key"], morceau[-1]["UploadId"]
        return r

    def abort_multipart_upload(self, Bucket, Key, UploadId):
        self._appel("abort_multipart_upload")
        self.envois_inacheves = [e for e in self.envois_inacheves if e["UploadId"] != UploadId]
        return {}

    def delete_object(self, Bucket, Key):
        self._appel("delete_object")
        self.objets.pop(Key, None)
        return {}

    def delete_objects(self, Bucket, Delete):
        self._appel("delete_objects")
        for obj in Delete.get("Objects") or []:
            self.objets.pop(obj["Key"], None)
        return {}

    def copy(self, CopySource, Bucket, Key, Config=None, ExtraArgs=None):
        self._appel("copy")
        src = self.objets.get(CopySource["Key"])
        if src is None:
            raise self._absent("CopyObject")
        self.objets[Key] = {**src, "meta": dict(src["meta"]), "le": datetime.now(UTC)}

    def generate_presigned_url(self, ClientMethod, Params=None, ExpiresIn=3600):
        params = dict(Params or {})
        cle = params.pop("Key")
        params.pop("Bucket", None)
        requete = "&".join([f"X-Amz-Expires={int(ExpiresIn)}", f"X-Amz-Date={int(time.time())}",
                            "X-Amz-Signature=faux"]
                           + [f"{quote(k)}={quote(str(v), safe='')}" for k, v in sorted(params.items())])
        return f"{HOTE}/{quote(cle)}?{requete}"

    # ------------------------------------------------------------ lecture d'une adresse signée (comme un navigateur)

    def lire_adresse(self, url: str, plage: tuple[int, int] | None = None) -> tuple[int, bytes, dict]:
        """(statut, corps, en-têtes) que le stockage rendrait pour cette adresse signée, plage d'octets comprise."""
        parts = urlsplit(url)
        if f"{parts.scheme}://{parts.netloc}" != HOTE:
            return 400, b"", {}
        from urllib.parse import unquote
        cle = unquote(parts.path.lstrip("/"))
        q = {k: v[0] for k, v in parse_qs(parts.query).items()}
        obj = self.objets.get(cle)
        if obj is None:
            return 404, b"", {}
        entetes = {"Content-Type": q.get("ResponseContentType", obj["type"])}
        if q.get("ResponseContentDisposition"):
            entetes["Content-Disposition"] = q["ResponseContentDisposition"]
        corps = obj["corps"]
        if plage is None:
            return 200, corps, entetes
        a, b = plage
        entetes["Content-Range"] = f"bytes {a}-{min(b, len(corps) - 1)}/{len(corps)}"
        return 206, corps[a:b + 1], entetes

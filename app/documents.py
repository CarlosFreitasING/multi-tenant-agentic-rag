from app.vector_store import VectorStoreError, vector_store


class DocumentServiceError(Exception):
    pass


def list_documents(tenant_id: str) -> list[dict]:
    try:
        with vector_store() as store:
            chunks = store.list_chunks(tenant_id)
        documents: dict[str, list[dict]] = {}
        for chunk in chunks:
            if chunk.tenant_id != tenant_id:
                raise DocumentServiceError("La base vectorial devolvió un documento de otra empresa.")
            if (
                not isinstance(chunk.filename, str)
                or not chunk.filename
                or not isinstance(chunk.text, str)
                or not chunk.text
                or not isinstance(chunk.vector_size, int)
            ):
                raise DocumentServiceError("La base vectorial devolvió un documento incompleto.")
            documents.setdefault(chunk.filename, []).append({
                "id": chunk.id,
                "text": chunk.text,
                "tenant_id": tenant_id,
                "filename": chunk.filename,
                "vector_size": chunk.vector_size,
            })

        return [
            {"filename": filename, "chunks": items}
            for filename, items in sorted(documents.items())
        ]
    except VectorStoreError as exc:
        raise DocumentServiceError(str(exc)) from exc


def delete_documents(tenant_id: str, filename: str | None = None) -> None:
    if filename is not None and not filename.strip():
        raise DocumentServiceError("El nombre del documento no puede estar vacío.")

    try:
        with vector_store() as store:
            store.delete_chunks(tenant_id, filename)
    except VectorStoreError as exc:
        raise DocumentServiceError(str(exc)) from exc

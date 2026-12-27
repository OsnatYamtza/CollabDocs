"""Response DTO -> JSON dict, with the API's field names (camelCase).

Pure functions, no Flask. Used by the route handlers, the error middleware,
and the real-time adapters, so every boundary sends the same shape.
"""
from datetime import timezone


# Every time in the API is UTC in one format, whatever time zone the server runs in
def utc(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# Full document, as returned by get, create, edit and restore
def document_json(d):
    body = {
        "id": d.id,
        "title": d.title,
        "content": d.content,
        "version": d.version,
        "createdAt": utc(d.created_at),
        "updatedAt": utc(d.updated_at),
    }
    # access is per user, so it is left out of broadcasts and conflict bodies
    if d.access is not None:
        body["access"] = d.access
    return body


# One row in the user's document list
def summary_json(s):
    return {"id": s.id, "title": s.title, "updatedAt": utc(s.updated_at), "access": s.access}


# A user shown by id and email
def person_json(p):
    return {"userId": p.user_id, "email": p.email}


# The owner plus each collaborator with their access level
def collaborators_json(c):
    return {
        "owner": person_json(c.owner),
        "collaborators": [{"userId": e.user_id, "email": e.email, "access": e.access} for e in c.collaborators],
    }


# One entry in the version history list
def version_summary_json(v):
    return {"number": v.number, "savedBy": person_json(v.saved_by), "savedAt": utc(v.saved_at),
            "restoredFrom": v.restored_from}


# One version, with its title and content
def version_details_json(v):
    body = version_summary_json(v)
    body["title"] = v.title
    body["content"] = v.content
    return body


# Public view of a user row
def user_json(user):
    # Only id and email: the password hash never leaves the server
    return {"id": str(user["id"]), "email": user["email"]}


# Register/login response: the token and the user
def auth_json(user, token):
    return {"token": token, "user": user_json(user)}

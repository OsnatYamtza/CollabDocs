"""Socket.IO implementation of the real-time service.

The only file that imports flask_socketio. Broadcasts go through Redis,
so viewers connected to the other instance get them too.
"""
import threading

from flask import request
from flask_socketio import ConnectionRefusedError, SocketIO, join_room

from . import metrics


class SocketIORealtime:
    def __init__(self, redis_url):
        self.socketio = SocketIO(async_mode="threading", message_queue=redis_url)
        # Which user each open connection belongs to (socket id -> user id)
        self._socket_users = {}
        self._lock = threading.Lock()

    def attach(self, app, verify_token, can_join):
        self.socketio.init_app(app)

        @self.socketio.on("connect")
        def on_connect(auth):
            user_id = verify_token((auth or {}).get("token", ""))
            if user_id is None:
                raise ConnectionRefusedError("unauthorized")
            with self._lock:
                self._socket_users[request.sid] = user_id
            metrics.connection_opened()

        @self.socketio.on("disconnect")
        def on_disconnect():
            with self._lock:
                removed = self._socket_users.pop(request.sid, None)
            if removed is not None:
                metrics.connection_closed()

        @self.socketio.on("join")
        def on_join(data):
            doc_id = (data or {}).get("documentId")
            with self._lock:
                user_id = self._socket_users.get(request.sid)
            if user_id is None or not can_join(user_id, doc_id):
                return {"ok": False, "error": "document not found"}
            # Each document has its own room, so broadcasts reach only its viewers
            join_room(f"doc:{doc_id}")
            return {"ok": True}

    def broadcast_document(self, doc):
        self.socketio.emit("document_updated", doc, to=f"doc:{doc['id']}")

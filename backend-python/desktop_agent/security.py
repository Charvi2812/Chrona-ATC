from __future__ import annotations

import json
import os
import secrets
import threading
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

RISK_BY_ACTION = {
    'open_app': 'low', 'browser_search': 'low', 'calculator_calculate': 'low', 'screenshot': 'moderate',
    'create_file': 'moderate', 'move_file': 'moderate', 'set_volume': 'moderate', 'write_notepad': 'moderate',
    'delete_file': 'high', 'send_email': 'high', 'shutdown': 'critical',
    'restart': 'critical', 'lock_screen': 'moderate',
}
CONFIRMATION_RISKS = {'high', 'critical'}

class PermissionStore:
    """Short-lived, user-bound approval tickets. Never trust a client plan."""
    def __init__(self) -> None:
        self._pending: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        if os.getenv('CHRONA_ENV')=='production':
            return
        root = Path(os.getenv('LOCALAPPDATA', Path.home())) / 'Chrona' / 'logs'
        try:
            root.mkdir(parents=True, exist_ok=True)
        except OSError:
            # Sandboxed/restricted accounts may not expose LocalAppData. Auditing
            # remains available without preventing a safe, user-authorized task.
            root = Path(tempfile.gettempdir()) / 'Chrona' / 'logs'
            root.mkdir(parents=True, exist_ok=True)
        self.log_path = root / 'desktop-agent.jsonl'

    def issue(self, user_id: str, plan: list[dict[str, Any]], *, force_confirmation=False) -> dict[str, Any]:
        ticket = secrets.token_urlsafe(24)
        entry = {'ticket': ticket, 'confirmed_only':force_confirmation, 'user_id': user_id, 'plan': plan,
                 'expires': datetime.now(timezone.utc) + timedelta(minutes=5)}
        with self._lock:
            self._pending[ticket] = entry
        return {'taskId': ticket, 'expiresAt': entry['expires'].isoformat(),
                'requiresConfirmation': any(step['risk'] in CONFIRMATION_RISKS for step in plan)}

    def take(self, user_id: str, ticket: str, confirmed: bool) -> list[dict[str, Any]]:
        with self._lock:
            entry = self._pending.pop(ticket, None)
        if not entry or entry['user_id'] != user_id or entry['expires'] < datetime.now(timezone.utc):
            raise ValueError('This task approval has expired. Please plan the task again.')
        needs_confirmation = entry.get('confirmed_only') or any(step['risk'] in CONFIRMATION_RISKS for step in entry['plan'])
        if needs_confirmation and not confirmed:
            raise PermissionError('This action needs explicit confirmation immediately before it runs.')
        return entry['plan']

    def audit(self, user_id: str, action: str, outcome: str, detail: str = '') -> None:
        if os.getenv('CHRONA_ENV')=='production':
            return
        # Deliberately omit screenshots, commands, email bodies, and tokens.
        record = {'time': datetime.now(timezone.utc).isoformat(), 'userId': user_id,
                  'action': action, 'outcome': outcome, 'detail': detail[:500]}
        with self._lock, self.log_path.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(record) + '\n')

permissions = PermissionStore()
